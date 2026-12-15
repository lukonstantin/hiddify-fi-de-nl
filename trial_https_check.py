"""One-off verification of already published configurations; no live writes."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import happ_health as health
import mobile_trial as trial

nodes = {}
for path in trial.INPUTS:
    for line in health.read_nodes(Path(path)):
        if node := trial.classify(line):
            nodes.setdefault(node.id, node)
eligible = []
for node in nodes.values():
    try:
        health.outbound(node.original, resolve=lambda host, port: host)
        eligible.append(node)
    except ValueError:
        pass

eligible.sort(key=lambda n: trial.rank(n, "https-trial-2026-12-15"))
ordered = []
networks, families = Counter(), Counter()
while len(ordered) < 144:
    options = (n for n in eligible if networks[n.network] < 3)
    node = min(options, key=lambda n: (networks[n.network], families[n.family]), default=None)
    if node is None:
        break
    ordered.append(node)
    eligible.remove(node)
    networks[node.network] += 1
    families[node.family] += 1

def check(node):
    if health.probe(node.original) is None:
        return None
    if health.probe(node.original, url="https://connectivitycheck.gstatic.com/generate_204") is None:
        return None
    return node

with ThreadPoolExecutor(max_workers=24) as pool:
    passed = {n.id:n for n in pool.map(check,ordered) if n is not None}
print(f"Verified over HTTPS twice: {len(passed)}/{len(ordered)}, at {datetime.now(timezone.utc).isoformat()}")
picked = trial.choose(passed, [], "verified")
print("VERIFIED_IDS=" + ",".join(n.id for n in picked))
