#!/usr/bin/env python3
"""Rank public subscription candidates by a real HTTPS request through Xray."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import UUID

import europe_filter
import filter as regional_filter
import mobile_filter
import mobile_xhttp_filter
import subscription_builder as builder

PROFILES = {
    "filtered.txt": ("🇫🇮🇩🇪🇳🇱 FI-DE-NL AUTO", 20),
    "europe.txt": ("🇪🇺 EUROPE AUTO", 30),
    "mobile.txt": ("MOBILE AUTO", 20),
    "mobile-xhttp.txt": ("MOBILE XHTTP", 20),
}
MINIMUM = 5
PROBE = "https://www.gstatic.com/generate_204"


def public_address(host, port):
    if not 1 <= port <= 65535:
        raise ValueError("invalid port")
    addresses = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not addresses or any(
        not ipaddress.ip_address(a).is_global
        or ipaddress.ip_address(a).is_multicast
        or ipaddress.ip_address(a).is_reserved
        for a in addresses
    ):
        raise ValueError("nonpublic address")
    return min(addresses, key=lambda a: (":" in a, a))


def outbound(line, resolve=public_address):
    uri = urlsplit(line)
    qs = parse_qs(uri.query, keep_blank_values=True, max_num_fields=50)
    def opt(key, default=""):
        values = qs.get(key, [default])
        if len(values) != 1:
            raise ValueError("ambiguous option")
        return values[0]

    protocol = uri.scheme.lower()
    if protocol not in {"vless", "trojan"} or not uri.hostname or not uri.port or not uri.username:
        raise ValueError("unsupported")
    net = opt("type", "tcp").lower()
    net = {"raw": "tcp", "splithttp": "xhttp"}.get(net, net)
    security = opt("security", "tls" if protocol == "trojan" else "none")
    if net not in {"tcp", "ws", "grpc", "xhttp", "httpupgrade"} or security not in {"none", "tls", "reality"}:
        raise ValueError("unsupported transport")
    if any(opt(k) not in {"", "none", "0"} for k in ("extra", "fm", "ech", "vcn", "pqv", "headerType", "allowInsecure")):
        raise ValueError("unsupported extended option")
    address = resolve(uri.hostname, uri.port)
    stream = {"network": net, "security": security}
    if security == "tls":
        stream["tlsSettings"] = {
            "serverName": opt("sni") or uri.hostname,
            "allowInsecure": False,
        }
        if opt("alpn"):
            stream["tlsSettings"]["alpn"] = opt("alpn").split(",")
        if opt("fp"):
            stream["tlsSettings"]["fingerprint"] = opt("fp")
    elif security == "reality":
        if not opt("pbk") or not opt("sni"):
            raise ValueError("missing REALITY credentials")
        stream["realitySettings"] = {
            "serverName": opt("sni"),
            "fingerprint": opt("fp") or "chrome",
            "publicKey": opt("pbk"),
            "shortId": opt("sid"),
            "spiderX": opt("spx") or "/",
        }
    if net in {"ws", "xhttp", "httpupgrade"}:
        stream[net + "Settings"] = {"path": opt("path") or "/", "host": opt("host")}
    if net == "xhttp":
        stream["xhttpSettings"]["mode"] = opt("mode") or "auto"
    if net == "grpc":
        stream["grpcSettings"] = {"serviceName": opt("serviceName") or opt("path"), "authority": opt("authority"),
                                  "multiMode": opt("mode") == "multi"}
    if protocol == "vless":
        encryption = opt("encryption") or "none"
        if encryption != "none":
            raise ValueError("unsupported VLESS encryption")
        user = {"id": str(UUID(unquote(uri.username))), "encryption": encryption}
        if opt("flow"):
            user["flow"] = opt("flow")
        settings = {"vnext": [{"address": address, "port": uri.port, "users": [user]}]}
    else:
        settings = {"servers": [{"address": address, "port": uri.port, "password": unquote(uri.username)}]}
    return {"protocol": protocol, "settings": settings, "streamSettings": stream}


@contextmanager
def local_proxy(config, xray):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "client.json")
        path.write_text(json.dumps({
            "log": {"loglevel": "none"},
            "inbounds": [{"listen": "127.0.0.1", "port": port, "protocol": "socks",
                          "settings": {"auth": "noauth", "udp": False}}],
            "outbounds": [config],
        }), encoding="utf-8")
        with subprocess.Popen([xray, "run", "-config", str(path)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
            try:
                for _ in range(40):
                    if proc.poll() is not None:
                        raise ValueError("core rejected configuration")
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=.15):
                            break
                    except OSError:
                        time.sleep(.025)
                else:
                    raise TimeoutError("proxy failed to start")
                if proc.poll() is not None:
                    raise ValueError("core exited")
                yield port
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def probe(line, xray=None, url=PROBE, resolve=public_address):
    try:
        config = outbound(line, resolve)
        xray = xray or os.getenv("XRAY", "xray")
        with local_proxy(config, xray) as port:
            run = subprocess.run(
                ["curl", "-q", "--silent", "--output", os.devnull, "--noproxy", "",
                 "--proxy", f"socks5h://127.0.0.1:{port}", "--proto", "=https",
                 "--connect-timeout", "6", "--max-time", "9", "--write-out", "%{http_code} %{time_total}", url],
                check=False, capture_output=True, text=True, timeout=11,
            )
        code, elapsed = run.stdout.split()
        if run.returncode == 0 and code == "204":
            return round(float(elapsed) * 1000)
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return None


def read_nodes(path):
    if not path.is_file():
        return []
    return [l for l in path.read_text(encoding="utf-8").splitlines() if not l.startswith("#") and builder.valid_node(l)]


def write_if_changed(path, content):
    if path.is_file() and path.read_text(encoding="utf-8") == content:
        return
    temp = path.with_suffix(".tmp")
    temp.write_text(content, encoding="utf-8")
    temp.replace(path)


def refresh(pool):
    """Reuse the existing source and country policy without writing live files."""
    pool.mkdir(parents=True, exist_ok=True)
    old_fetch = builder.fetch
    memo = {}
    def fetch_once(source):
        if source not in memo:
            try:
                data = old_fetch(source)
                if len(data) > 5_000_000:
                    raise ValueError("source exceeds limit")
                memo[source] = data
            except Exception:
                memo[source] = ValueError("source unavailable")
        result = memo[source]
        if isinstance(result, Exception):
            raise result
        return result

    cwd = Path.cwd()
    try:
        os.chdir(pool)
        builder.fetch = mobile_filter.fetch = mobile_xhttp_filter.fetch = fetch_once
        builder.build("filtered.txt", PROFILES["filtered.txt"][0], {"finland", "germany", "netherlands"})
        builder.build("europe.txt", PROFILES["europe.txt"][0], set(europe_filter.COUNTRIES))
        mobile_filter.main()
        if Path("mobile.txt").exists():
            mobile_xhttp_filter.main()
    finally:
        os.chdir(cwd)
        builder.fetch = mobile_filter.fetch = mobile_xhttp_filter.fetch = old_fetch


def update_history(path, scores, now):
    try:
        prior = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prior = {}
    recent = {}
    if isinstance(prior, dict):
        for key, records in prior.items():
            if isinstance(records, list):
                retained = [r for r in records if isinstance(r, list) and len(r) == 2
                            and isinstance(r[0], int) and now - 86400 < r[0] <= now
                            and (r[1] is None or isinstance(r[1], int))]
                if retained:
                    recent[key] = retained[-4:]
    ranks = {}
    for identity, current in scores.items():
        key = hashlib.sha256(identity.encode()).hexdigest()
        records = recent.setdefault(key, [])
        # A failed current check never passes. Among passing checks, penalize intermittent failures.
        old = [v for _, v in records]
        if current is not None:
            measured = [v for v in old if v is not None] + [current]
            penalty = round(1000 * old.count(None) / (len(old) + 1))
            ranks[identity] = round((current + statistics.median(measured)) / 2) + penalty
        records.append([now, current])
    path.parent.mkdir(parents=True, exist_ok=True)
    write_if_changed(path, json.dumps(recent, separators=(",", ":"), sort_keys=True) + "\n")
    return ranks


def rank(mode, pool, live, check=probe, workers=12):
    nodes_by_file = {}
    unique = {}
    for filename in PROFILES:
        current = read_nodes(live / filename)
        nodes = (read_nodes(pool / filename) + current) if mode == "full" else current
        nodes_by_file[filename] = nodes
        for node in nodes:
            unique.setdefault(builder.identity(node), node)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        scores = dict(zip(unique, executor.map(check, unique.values())))
    ranks = update_history(pool / "checks.json", scores, int(time.time()))
    safe_to_write = {}
    for filename, (title, limit) in PROFILES.items():
        by_identity = {builder.identity(n): n for n in nodes_by_file[filename]}
        passing = sorted(((ranks[k], k, n) for k, n in by_identity.items() if k in ranks))
        selected, host_counts = [], {}
        for _, _, node in passing:
            host = urlsplit(node).hostname
            if host_counts.get(host, 0) >= 2:
                continue
            host_counts[host] = host_counts.get(host, 0) + 1
            selected.append(node)
            if len(selected) == limit:
                break
        safe_to_write[filename] = len(selected) >= MINIMUM
        print(f"{filename}: {len(by_identity)} candidates, {len(passing)} passed, {len(selected)} selected"
              + ("" if safe_to_write[filename] else "; previous subscription retained"))
        if safe_to_write[filename]:
            header = [f"# profile-title: {title}", "# profile-update-interval: 1",
                      "# HTTPS checked from GitHub Actions; mobile operator reachability not verified",
                      f"# Count: {len(selected)}", ""]
            write_if_changed(live / filename, "\n".join(header + selected) + "\n")
    return safe_to_write


def main():
    mode, pool, live = sys.argv[1:]
    pool, live = map(Path, (pool, live))
    if mode == "refresh":
        refresh(pool)
    elif mode in {"full", "selected"}:
        if mode == "full" and not all((pool / f).is_file() for f in PROFILES):
            refresh(pool)
        outcomes = rank(mode, pool, live)
        if os.getenv("HAPP_STAGING") == "true" and not all(outcomes.values()):
            print("Staging requires all four subscriptions to meet the minimum.")
            return 1
        if not any(outcomes.values()):
            print("No subscription met the minimum; existing files untouched.")
            return 1
    else:
        raise ValueError("unknown mode")
    return 0


if __name__ == "__main__":
    sys.exit(main())
