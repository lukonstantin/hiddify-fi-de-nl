#!/usr/bin/env python3
"""Build a diverse trial from the four existing, public subscription outputs."""
import argparse
import base64
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from ipaddress import ip_address, ip_network
import json
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from subscription_builder import decode_vmess, identity, valid_node

INPUTS = ("mobile.txt", "mobile-xhttp.txt", "europe.txt", "filtered.txt")
OUTPUT = Path("mobile-trial.txt")
PINS = Path("mobile-trial-pins.txt")
TOTAL, BASE, MINIMUM = 26, 18, 20


@dataclass(frozen=True)
class Node:
    id: str
    original: str
    family: tuple
    network: str


def classify(line):
    if not valid_node(line):
        return None
    scheme = line.split(":", 1)[0].lower()
    if scheme == "vmess":
        data = decode_vmess(line)
        host = str(data["add"])
        transport, security = data.get("net", "tcp"), data.get("tls", "")
    else:
        uri = urlsplit(line)
        q = parse_qs(uri.query)
        host = uri.hostname
        transport = q.get("type", ["tcp"])[0]
        security = q.get("security", ["tls" if scheme in {"trojan", "hysteria2", "hy2", "tuic"} else ""])[0]
    host = host.casefold().rstrip(".")
    try:
        addr = ip_address(host)
        network = str(ip_network((addr, 24 if addr.version == 4 else 48), strict=False))
    except ValueError:
        parts = host.split(".")
        suffix = 3 if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in {"co", "com", "net", "org", "ac"} else 2
        network = ".".join(parts[-suffix:])
    return Node(sha256(identity(line).encode()).hexdigest()[:10], line,
                ("hysteria2" if scheme == "hy2" else scheme, str(transport).lower(),
                 str(security or "none").lower()), network)


def rank(node, salt):
    return sha256(f"mobile-trial:{salt}:{node.id}".encode()).digest()


def choose(by_id, pins, day):
    selected, used, networks, families = [], set(), Counter(), Counter()

    def add(node):
        selected.append(node)
        used.add(node.id)
        networks[node.network] += 1
        families[node.family] += 1

    for id_ in dict.fromkeys(pins):
        if id_ in by_id and len(selected) < TOTAL:
            add(by_id[id_])
    for capacity, salt in ((BASE, "base"), (TOTAL, day)):
        ordered = sorted(by_id.values(), key=lambda n: rank(n, salt))
        while len(selected) < capacity:
            allowed = (n for n in ordered if n.id not in used and networks[n.network] < 2)
            node = min(allowed, key=lambda n: (families[n.family], networks[n.network]), default=None)
            if node is None:
                break
            add(node)
    return selected


def export(node):
    name = f"Trial {node.id} · {'/'.join(node.family)}"
    if node.family[0] == "vmess":
        data = decode_vmess(node.original)
        data["ps"] = name
        return "vmess://" + base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode("ascii")
    return node.original.split("#", 1)[0] + "#" + quote(name, safe="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", default=datetime.now(timezone(timedelta(hours=3))).date().isoformat())
    args = parser.parse_args()
    nodes = {}
    for filename in INPUTS:
        for line in Path(filename).read_text(encoding="utf-8").splitlines():
            if node := classify(line.strip()):
                nodes.setdefault(node.id, node)
    pins = [line.strip() for line in PINS.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")]
    selected = choose(nodes, pins, args.day)
    if len(selected) < MINIMUM:
        print(f"Only {len(selected)} diverse candidates; keeping previous trial.")
        return
    content = "\n".join(["# profile-title: Hiddify Mobile Trial", "# profile-update-interval: 1",
                         "# Candidate configurations; mobile reachability is not verified.",
                         f"# Count: {len(selected)}", "", *map(export, selected)]) + "\n"
    if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != content:
        tmp = OUTPUT.with_suffix(".tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(OUTPUT)
    print(f"{len(selected)} candidates; {len({n.family for n in selected})} connection types; "
          f"{len({n.network for n in selected})} network/address groups; "
          f"{sum(n.id in pins for n in selected)} pinned; {len(set(pins) - nodes.keys())} pins absent from current sources.")


if __name__ == "__main__":
    main()
