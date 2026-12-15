import base64
from collections import Counter
import json
import unittest

from mobile_trial import BASE, TOTAL, choose, classify, export
from subscription_builder import identity


def configs():
    lines = [f"vless://test@192.0.{i}.1:443?type={t}&security=tls#old"
             for i in range(1, 61) for t in ("tcp", "ws", "xhttp")]
    return {n.id: n for n in map(classify, lines)}


class TestMobileTrial(unittest.TestCase):
    def test_base_stays_rotation_changes_and_network_cap(self):
        nodes = configs()
        a = choose(nodes, [], "2026-12-15")
        b = choose(nodes, [], "2026-12-16")
        self.assertEqual(len(a), TOTAL)
        self.assertEqual(a[:BASE], b[:BASE])
        self.assertNotEqual({n.id for n in a[BASE:]}, {n.id for n in b[BASE:]})
        self.assertEqual(len(choose(dict(reversed(list(nodes.items()))), [], "2026-12-15")), TOTAL)
        self.assertEqual(a, choose(dict(reversed(list(nodes.items()))), [], "2026-12-15"))
        self.assertLessEqual(max(Counter(n.network for n in a).values()), 2)
        self.assertEqual(len({n.family for n in a}), 3)

    def test_pins_win_and_missing_pin_does_not_break_selection(self):
        nodes = configs()
        pin = next(reversed(nodes))
        output = choose(nodes, [pin, pin, "missing"], "2026-12-16")
        self.assertEqual(output[0].id, pin)
        self.assertEqual(sum(n.id == pin for n in output), 1)
        self.assertEqual(len(output), TOTAL)

    def test_new_labels_leave_connection_unchanged(self):
        uri = "vless://test@example.net:443?type=xhttp#before"
        data = {"add":"example.net", "id":"test", "port":"443", "net":"ws", "ps":"before"}
        vmess = "vmess://" + base64.b64encode(json.dumps(data).encode()).decode()
        for line in (uri, vmess):
            n = classify(line)
            self.assertEqual(identity(export(n)), identity(line))
            self.assertEqual(classify(export(n)).id, n.id)
        self.assertIsNone(classify("# profile-title: Trial"))


if __name__ == "__main__":
    unittest.main()
