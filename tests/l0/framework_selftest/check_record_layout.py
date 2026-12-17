#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## @file check_record_layout.py
## @brief L0-FWK-13: checks the layout of a campaign record (tests/common/make_record.py).
## @par Usage
##   python3 check_record_layout.py RECORD.md CATALOGUE.json LOG_DIR
## Prints "ok", or what is wrong on one line.
import json
import re
import sys
from pathlib import Path

record, catalogue, log_dir = (Path(a) for a in sys.argv[1:4])
rec = record.read_text(encoding="utf-8") if record.exists() else ""
cat = json.loads(catalogue.read_text(encoding="utf-8"))
logs = sorted(p.name for p in log_dir.glob("*.log"))
total = sum(1 for p in log_dir.glob("*.log") for line in p.read_text(encoding="utf-8").splitlines()
            if line.startswith("@@"))
bad = []

# Sections in this order; the old "Test cases" table and the separate "Raw data" table are gone.
heads = re.findall(r"^## (.+)$", rec, re.M)
want = ["Setup", "Verdicts", "API coverage matrix", "Results", "Calls by module"]
if [h for h in heads if h in want] != want:
    bad.append(f"sections {heads}")
for h in ("Test cases", "Raw data"):
    if h in heads:
        bad.append(f"## {h} still there")

# Under Results: one section per catalogue tab, in the catalogue's order, each with the tab's plain paragraph.
results = rec.split("\n## Results\n", 1)[-1].split("\n## Calls by module\n", 1)[0]
titles = re.findall(r"^### (.+)$", results, re.M)
order = [t["title"] for t in cat["tabs"]]
if [t for t in titles if t in order] != [t for t in order if t in titles] or len(titles) < 10:
    bad.append(f"tab sections {titles}")
for t in cat["tabs"]:
    if t["title"] in titles and f"### {t['title']}\n\n{t['plain']}\n" not in results:
        bad.append(f"no plain paragraph under {t['title']}")

# The criteria counts of the sections add up to the result lines; every log is listed once.
counted = sum(int(n) for n in re.findall(r"<summary>\d+ test cases, (\d+) criteria", results))
if counted != total:
    bad.append(f"{counted} criteria counted, {total} reported")
listed = re.findall(r"`([^`]+\.log)`", "\n".join(l for l in results.splitlines() if l.startswith("Raw data: ")))
if sorted(listed) != logs:
    bad.append(f"logs listed {len(listed)}, distinct {len(set(listed))}, in the campaign {len(logs)}")

if "<code>spin.pwm</code>" not in rec.split("\n## Calls by module\n", 1)[-1]:
    bad.append("no calls under Calls by module")
print("ok" if not bad else "; ".join(bad)[:400])
