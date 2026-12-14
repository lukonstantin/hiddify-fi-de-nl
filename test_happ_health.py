import http.server
import json
import os
import socket
import ssl
import subprocess
import threading
import time
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import happ_health as health

ID = "58a20400-382a-4803-9bac-952139ca1037"


def node(i, extra=""):
    return f"vless://{ID}@host{i}.test:443?{extra}#Test"


class HealthTests(unittest.TestCase):
    def test_xhttp_reality_mapping_and_pinned_destination(self):
        obj = health.outbound(node(1, "type=xhttp&security=reality&sni=site.test&pbk=key&sid=1234"
                                     "&host=front.test&path=%2Fa&mode=stream-up"), lambda *_: "8.8.8.8")
        self.assertEqual(obj["settings"]["vnext"][0]["address"], "8.8.8.8")
        stream = obj["streamSettings"]
        self.assertEqual(stream["realitySettings"]["serverName"], "site.test")
        self.assertEqual(stream["xhttpSettings"], {"host": "front.test", "path": "/a", "mode": "stream-up"})

    def test_rejects_mixed_private_and_public_dns(self):
        with patch("happ_health.socket.getaddrinfo",
                   return_value=[(0, 0, 0, "", ("8.8.8.8", 443)), (0, 0, 0, "", ("127.0.0.1", 443))]):
            with self.assertRaises(ValueError):
                health.public_address("mixed.test", 443)

    def test_rejects_duplicates_and_insecure(self):
        for opts in ["type=ws&type=xhttp", "security=tls&allowInsecure=1", "extra=%7B%7D"]:
            with self.assertRaises(ValueError):
                health.outbound(node(1, opts), lambda *_: "8.8.8.8")

    def test_ranking_caps_deduplicates_and_preserves_when_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            pool, live = Path(tmp, "pool"), Path(tmp, "live")
            pool.mkdir()
            live.mkdir()
            name = "filtered.txt"
            fixture = [node(i, "type=ws") for i in range(25)]
            for profile in health.PROFILES:
                (pool / profile).write_text("\n".join(fixture), encoding="utf-8")
                (live / profile).write_text("previous\n", encoding="utf-8")
            calls = []
            def fake(line):
                calls.append(line)
                return 99 - int(line.split("host")[1].split(".")[0])

            health.rank("full", pool, live, fake, workers=1)
            self.assertEqual(len(calls), 25)
            selected = health.read_nodes(live / name)
            self.assertEqual(selected, fixture[::-1][:20])
            before = {p: p.read_bytes() for p in live.glob("*.txt")}
            health.rank("selected", pool, live, lambda _: None, workers=1)
            self.assertEqual(before, {p: p.read_bytes() for p in live.glob("*.txt")})

    def test_history_penalizes_previous_failures_and_expires(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "checks.json")
            health.update_history(path, {"stable": 120, "flaky": None}, 100)
            ranks = health.update_history(path, {"stable": 140, "flaky": 100}, 200)
            self.assertLess(ranks["stable"], ranks["flaky"])
            ranks = health.update_history(path, {"stable": 140, "flaky": 100, "dead": None}, 90000)
            self.assertLess(ranks["flaky"], ranks["stable"])
            self.assertNotIn("dead", ranks)

    def test_real_https_through_local_vless(self):
        for transport in ("tcp", "xhttp"):
            with self.subTest(transport=transport):
                self.check_local_vless(transport)

    def check_local_vless(self, transport):
        xray = os.getenv("XRAY")
        if not xray:
            self.skipTest("XRAY not configured")

        class Check(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            cert, key = directory / "cert.pem", directory / "key.pem"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-keyout", str(key), "-out", str(cert), "-days", "1",
                            "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with http.server.HTTPServer(("127.0.0.1", 0), Check) as https:
                tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                tls.load_cert_chain(cert, key)
                https.socket = tls.wrap_socket(https.socket, server_side=True)
                worker = threading.Thread(target=https.serve_forever)
                worker.start()
                try:
                    with socket.socket() as sock:
                        sock.bind(("127.0.0.1", 0))
                        port = sock.getsockname()[1]
                    config = directory / "server.json"
                    config.write_text(json.dumps({
                        "log": {"loglevel": "none"},
                        "inbounds": [{"listen": "127.0.0.1", "port": port, "protocol": "vless",
                                      "settings": {"decryption": "none", "clients": [{"id": ID}]},
                                      "streamSettings": {"network": transport,
                                                         "xhttpSettings": {"path": "/test", "mode": "packet-up"}}}],
                        "outbounds": [{"protocol": "freedom", "settings": {"finalRules": [
                            {"action": "allow", "network": "tcp", "ip": ["127.0.0.1/32"],
                             "port": str(https.server_port)}
                        ]}}],
                    }), encoding="utf-8")
                    proc = subprocess.Popen([xray, "run", "-config", str(config)],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    try:
                        for _ in range(40):
                            try:
                                with socket.create_connection(("127.0.0.1", port), timeout=.15):
                                    break
                            except OSError:
                                time.sleep(.025)
                        else:
                            self.fail("Synthetic VLESS server did not start")
                        with patch.dict(os.environ, {"CURL_CA_BUNDLE": str(cert)}):
                            self.assertIsNotNone(health.probe(
                                f"vless://{ID}@127.0.0.1:{port}?type={transport}&path=%2Ftest&mode=packet-up", xray=xray,
                                url=f"https://127.0.0.1:{https.server_port}/",
                                resolve=lambda *_: "127.0.0.1"))
                    finally:
                        proc.terminate()
                        proc.wait(timeout=5)
                finally:
                    https.shutdown()
                    worker.join(timeout=5)

    def test_bad_endpoint_never_passes_real_probe(self):
        xray = os.getenv("XRAY")
        if not xray:
            self.skipTest("XRAY not configured")
        self.assertIsNone(health.probe(f"vless://{ID}@127.0.0.1:1", xray=xray,
                                       resolve=lambda *_: "127.0.0.1"))


if __name__ == "__main__":
    unittest.main()
