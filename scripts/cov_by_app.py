"""Print pytest-cov totals aggregated per Django app. Run inside the backend container."""
from __future__ import annotations

import collections
import re
import subprocess
import sys

out = subprocess.check_output(
    [
        "pytest",
        "-q",
        "--cov=apps",
        "--cov-report=term",
        "-p",
        "no:cacheprovider",
    ],
    text=True,
    stderr=subprocess.STDOUT,
)
apps: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
for line in out.splitlines():
    m = re.match(r"apps/([^/]+)/\S+\s+(\d+)\s+(\d+)\s+(\d+)%", line)
    if m:
        name, stmts, miss = m.group(1), int(m.group(2)), int(m.group(3))
        apps[name][0] += stmts
        apps[name][1] += miss

print("=== PER-APP COVERAGE ===")
for name, (stmts, miss) in sorted(apps.items()):
    covered = stmts - miss
    pct = 0 if stmts == 0 else round(100 * covered / stmts)
    print(f"{name}: {pct}% ({covered}/{stmts} stmts)")
for line in out.splitlines():
    if line.startswith("TOTAL") or "passed" in line:
        print(line)
sys.exit(0 if "passed" in out else 1)
