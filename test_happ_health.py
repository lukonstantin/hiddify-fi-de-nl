import os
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

    def test_bad_endpoint_never_passes_real_probe(self):
        xray = os.getenv("XRAY")
        if not xray:
            self.skipTest("XRAY not configured")
        self.assertIsNone(health.probe(f"vless://{ID}@127.0.0.1:1", xray=xray,
                                       resolve=lambda *_: "127.0.0.1"))


if __name__ == "__main__":
    unittest.main()
