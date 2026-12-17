#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file make_record.py
## @brief Writes the test record (record.md) of a campaign from the criterion result lines.
## @see tests/common/README.md, docs/testing/test-procedure.md §8
"""Build the test record (record.md) of a campaign from the criterion lines.

Usage: make_record.py --out DIR --levels L0,L1 LOG [LOG ...]
       make_record.py --check-bench LOG

Each LOG is the captured output of one test binary or script. Lines that start
with "@@<TAB>" are criteria (see tests/common/check.h); everything else is
ignored here and stays available in the log file.

Exit code: 1 if any criterion is a new FAIL (not covered by an open finding or a\ncatalogue "known_failure"), or if L0-CAL failed or was blocked on a campaign that
asked for the bench (its data is not trustworthy); 0 otherwise. Standard library only.
"""

from __future__ import annotations

import argparse
import os
import json
import datetime as dt
import platform
import re
import subprocess
import sys
from collections import Counter, OrderedDict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# Same override as tests/common/l0_build.sh, so the record stamps the checkout under test.
LIBRARY = Path(os.environ.get("SINGLE_PHASE_INVERTER_DIR",
                              REPO / "owntech/lib/USB/single_phase_inverter")).resolve()
LIBRARY_OVERRIDDEN = "SINGLE_PHASE_INVERTER_DIR" in os.environ
PROCEDURE = REPO / "docs/testing/test-procedure.md"
ORDER = {"BLOCKED": 0, "FAIL": 1, "PASS": 2, "INFO": 2}


def run(cmd: list[str], cwd: Path = REPO) -> str:
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def git_state(path: Path) -> str:
    sha = run(["git", "rev-parse", "--short=7", "HEAD"], path) or "unknown"
    dirty = run(["git", "status", "--porcelain", "--untracked-files=no"], path)
    return sha + ("-dirty" if dirty else "")


def library_source(path: Path) -> str:
    """Where the library checkout comes from: remote repository and branch."""
    url = run(["git", "remote", "get-url", "origin"], path)
    repo = re.sub(r"(\.git)?$", "", re.sub(r"^.*github\.com[:/]", "", url)) if url else "unknown remote"
    branch = run(["git", "branch", "--show-current"], path) or "detached"
    return f"{repo} `{branch}`"


def procedure_version() -> str:
    if not PROCEDURE.exists():  # board-agnostic branches may have no procedure document
        return "none"
    match = re.search(r"Procedure version \| ([^|]+)\|", PROCEDURE.read_text(encoding="utf-8"))
    return match.group(1).strip() if match else "unknown"


def pulsim_version() -> str:
    for python in (REPO / ".venv/bin/python", Path(sys.executable)):
        if python.exists():
            out = run([str(python), "-c", "import pulsim; print(pulsim.__version__)"])
            if out:
                return out
    return "not installed"


def parse(logs: list[Path]) -> list[dict]:
    rows = []
    for log in logs:
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.startswith("@@\t"):
                continue
            parts = line.split("\t")[1:]
            parts += [""] * (5 - len(parts))
            rid, verdict, desc, limit, measured = parts[:5]
            rows.append(dict(id=rid, verdict=verdict, desc=desc, limit=limit,
                             measured=measured, log=log.name))
    return rows


def findings_register() -> list[dict]:
    """Findings from the procedure's findings register (§11).

    Each row of the register table whose first cell links an issue (#N)
    becomes {issue, url, criteria, status, open}. "criteria" holds the IDs of
    the second cell; a case ID (L0-GFL-08) covers all its criteria
    (L0-GFL-08.a, ...). Rows whose status starts with "Closed" are not open: a
    FAIL on their criteria is a regression and is reported as new.
    """
    findings = catalogue_findings()
    if not PROCEDURE.exists():
        return findings
    text = PROCEDURE.read_text(encoding="utf-8")
    start = text.find("## 11. Findings register")
    if start < 0:
        return findings
    end = text.find("\n## ", start + 1)
    for line in text[start:end if end > 0 else None].splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5:
            continue
        issue = re.search(r"#(\d+)", cells[0])
        if not issue:
            continue
        url = re.search(r"\((https?://[^)]+)\)", cells[0])
        findings.append(dict(
            issue=f"#{issue.group(1)}",
            url=url.group(1) if url else "",
            criteria=[c.strip(" `") for c in cells[1].split(",") if c.strip(" `")],
            status=cells[4],
            open=not cells[4].lower().startswith("closed")))
    return findings


def catalogue_findings() -> list[dict]:
    """Known failures marked in tests/catalogue.json (#35: fail on the baseline and on main = known failure).

    A test's optional "known_failure" {issue, url, criteria} names the issue that tracks it; "criteria" lists the
    criterion or case IDs it covers (default: the whole test). A FAIL there is reported as known and does not fail
    the campaign; once all of them pass, the record says the marking can be removed.
    """
    path = REPO / "tests/catalogue.json"
    if not path.exists():
        return []
    out = []
    for t in json.loads(path.read_text(encoding="utf-8")).get("tests", []):
        k = t.get("known_failure")
        if k:
            out.append(dict(issue=k["issue"], url=k.get("url", ""), criteria=k.get("criteria") or [t["id"]],
                            status="Open (catalogue)", open=True))
    return out


def covers(finding: dict, criterion_id: str) -> bool:
    """Whether a finding lists a criterion, directly or through its test case."""
    return any(criterion_id == c or criterion_id.startswith(c + ".") for c in finding["criteria"])


def finding_for(criterion_id: str, findings: list[dict]):
    """Open finding that covers a criterion, or None."""
    return next((f for f in findings if f["open"] and covers(f, criterion_id)), None)


def case_of(criterion_id: str) -> str:
    return criterion_id.split(".")[0]


def sort_key(row: dict) -> tuple:
    return (ORDER.get(row["verdict"], 3), row["id"])


def bench_untrusted(rows: list[dict]) -> list[str]:
    """L0-CAL criteria that keep the campaign's data from being trusted: FAIL (known or not), or BLOCKED on a campaign
    that asked for the bench (a run without it reports "not requested" and measures nothing)."""
    return sorted(r["id"] for r in rows if r["id"].startswith("L0-CAL-") and
                  (r["verdict"] == "FAIL" or
                   r["verdict"] == "BLOCKED" and not r["measured"].startswith("not requested")))


def verdict_cell(r: dict) -> str:
    if r["finding"]:
        f = r["finding"]
        return f"FAIL (known [{f['issue']}]({f['url']}))" if f["url"] else f"FAIL (known {f['issue']})"
    return "FAIL (**new**)" if r["verdict"] == "FAIL" else r["verdict"]


def count_text(items: list[dict]) -> str:
    """"146 criteria: 141 pass, 5 fail (5 known)"."""
    c = Counter(r["verdict"] for r in items)
    known = sum(1 for r in items if r["finding"])
    parts = [f"{c[v]} {v.lower()}" + (f" ({known} known)" if v == "FAIL" and known else "")
             for v in ("PASS", "FAIL", "INFO", "BLOCKED") if c[v]]
    return f"{len(items)} criteria: " + ", ".join(parts)


def tab_of(rows: list[dict]) -> dict:
    """Catalogue tab of each criterion: by its test case, else by the tab its prefix (L0-PWM) mostly belongs to.
    @return {criterion id: tab id or ""} and the catalogue tabs in their order."""
    try:
        cat = json.loads((REPO / "tests/catalogue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, []
    by_case = {t["id"]: t["tab"] for t in cat["tests"]}
    by_prefix: dict[str, Counter] = {}
    for t in cat["tests"]:
        by_prefix.setdefault(t["id"].rsplit("-", 1)[0], Counter())[t["tab"]] += 1
    out = {}
    for r in rows:
        case = case_of(r["id"])
        prefix = case.rsplit("-", 1)[0]
        out[r["id"]] = by_case.get(case) or (by_prefix[prefix].most_common(1)[0][0] if prefix in by_prefix else "")
    return out, cat["tabs"]


def coverage_part(path: Path) -> list[str]:
    """The API coverage matrix (tests/common/coverage.py render), before the results."""
    if not path.exists():
        return ["## API coverage matrix", "", "No coverage matrix written (see the campaign log).", ""]
    lines = path.read_text(encoding="utf-8").splitlines()
    if lines and lines[0].startswith("### "):
        lines[0] = "## " + lines[0][4:]
    return lines + [""]


def results_part(rows: list[dict], logs: list[Path]) -> list[str]:
    """One section per catalogue tab: what the tests are for, the criteria table (counted, folded open when a
    criterion failed or was blocked) and the log files that hold the full output."""
    tabs_by_id, tabs = tab_of(rows)
    groups: "OrderedDict[str, list[dict]]" = OrderedDict((t["id"], []) for t in tabs)
    groups[""] = []
    for r in rows:
        groups.setdefault(tabs_by_id.get(r["id"], ""), []).append(r)
    # A log goes with the tab of most of its criteria; a log without criteria (a flash log) with the test it
    # belongs to (target_io_flash.log -> l0_target_io.log).
    log_tab: dict[str, str] = {}
    for log in logs:
        mine = Counter(tabs_by_id.get(r["id"], "") for r in rows if r["log"] == log.name)
        if mine:
            log_tab[log.name] = mine.most_common(1)[0][0]
    tests = sorted(((n[3:-4], t) for n, t in log_tab.items() if n.startswith("l0_")), key=lambda x: -len(x[0]))
    for log in logs:
        if log.name not in log_tab:
            log_tab[log.name] = next((t for name, t in tests if log.name.startswith(name + "_")), "")
    info = {t["id"]: t for t in tabs}
    out = ["## Results", "",
           "One section per type of test. Each table opens when a criterion failed or was blocked; "
           "the rows that failed or were blocked come first.", ""]
    for tab_id, items in groups.items():
        files = [log.name for log in logs if log_tab.get(log.name) == tab_id]
        if not items and not files:
            continue
        tab = info.get(tab_id, {"title": "Other", "plain": "Criteria that no catalogue tab claims."})
        out += [f"### {tab['title']}", ""]
        if tab.get("plain"):
            out += [tab["plain"], ""]
        if items:
            cases = len({case_of(r["id"]) for r in items})
            bad = any(r["verdict"] in ("FAIL", "BLOCKED") for r in items)
            out += [f"<details{' open' if bad else ''}><summary>{cases} test cases, {count_text(items)}</summary>",
                    "", "| Criterion | Description | Limit | Measured | Verdict |", "|---|---|---|---|---|"]
            out += [f"| {r['id']} | {r['desc']} | {r['limit']} | {r['measured']} | {verdict_cell(r)} |"
                    for r in sorted(items, key=sort_key)]
            out += ["", "</details>", ""]
        if files:
            out += ["Raw data: " + ", ".join(f"`{f}`" for f in files) + ".", ""]
    return out


def calls_part(path: Path) -> list[str]:
    """Calls by module (tests/common/coverage.py render), last."""
    if not path.exists():
        return []
    return ["## Calls by module", "",
            "Every public call of Core, by module, with the tests that check it (and their tier) or, when no test "
            "checks it yet, the reason. Click a module to see its calls.", ""] + \
        path.read_text(encoding="utf-8").splitlines() + [""]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    parser.add_argument("--check-bench", action="store_true",
                        help="only check L0-CAL in the logs: exit 1 when it failed, was blocked or reported nothing")
    parser.add_argument("--levels", default="L0,L1")
    parser.add_argument("logs", nargs="*", type=Path)
    args = parser.parse_args()

    rows = parse(args.logs)
    if args.check_bench:
        return 1 if bench_untrusted(rows) or not any(r["id"].startswith("L0-CAL-") for r in rows) else 0
    if args.out is None:
        parser.error("--out is required")
    stopped = args.out / "not_run.txt"
    not_run = stopped.read_text(encoding="utf-8").split() if stopped.exists() else []
    findings = findings_register()
    for r in rows:
        r["finding"] = finding_for(r["id"], findings) if r["verdict"] == "FAIL" else None
    counts = Counter(r["verdict"] for r in rows)
    known = [r for r in rows if r["finding"]]
    new = [r for r in rows if r["verdict"] == "FAIL" and not r["finding"]]
    # Open findings whose criteria all ran without FAIL or BLOCKED: ready to close.
    fixed = []
    for f in findings:
        covered = [r for r in rows if covers(f, r["id"])]
        if f["open"] and covered and not any(r["verdict"] in ("FAIL", "BLOCKED") for r in covered):
            fixed.append(f)
    # A campaign that reports nothing must not look green. Known failures (open findings) do not fail it (#35).
    failed = bool(new) or not rows
    untrusted = bench_untrusted(rows)
    failed = failed or bool(untrusted) or bool(not_run)
    now = dt.datetime.now().astimezone()
    core = git_state(REPO)
    library = git_state(LIBRARY) if LIBRARY.exists() else "not fetched"
    gcc = run(["g++", "-dumpfullversion"]) or "unknown"
    levels = [lvl for lvl in args.levels.split(",") if lvl]
    l1_path = args.out / "l1-manifest.json"
    l1 = json.loads(l1_path.read_text()) if l1_path.exists() else {}
    plant = l1.get("plant_model", "none")
    contract = l1.get("contract", "v0")

    cases = {case_of(r["id"]) for r in rows}

    out = []
    out += ["---",
            f"campaign: {args.out.name}",
            f"date: {now.isoformat(timespec='seconds')}",
            f"operator: {run(['git', 'config', 'user.name']) or 'unknown'}",
            f"procedure_version: {procedure_version()}",
            f"core_commit: {core}",
            f"library_commit: {library}",
            f"library_source: {library_source(LIBRARY).replace('`', '')}",
            f"plant_model: {plant}",
            f"contract_version: {contract}",
            f"l1_integration_only: {str(l1.get('integration_only',False) if l1 else False).lower()}",
            f'toolchain: {{ gcc: "{gcc}", python: "{platform.python_version()}", '
            f'pulsim: "{pulsim_version()}" }}',
            f"levels: [{', '.join(levels)}]",
            f"verdict: {'FAIL' if failed else 'PASS'}",
            f"bench_untrusted: [{', '.join(untrusted)}]",
            f"new_failures: {len(new)}",
            f"known_failures: {len(known)}",
            "known_findings: [" + ", ".join(sorted({r['finding']['issue'] for r in known})) + "]",
            "findings_to_close: [" + ", ".join(f["issue"] for f in fixed) + "]",
            "counts: { " + ", ".join(f"{v}: {counts[v]}" for v in
                                    ("PASS", "FAIL", "INFO", "BLOCKED")) + " }",
            "---", ""]

    out += [f"# Test record {args.out.name}", "",
            f"**Campaign verdict: {'FAIL' if failed else 'PASS'}**: "
            + ("bench calibration (L0-CAL) did not pass, the bench data is not trustworthy; " if untrusted else "") +
            f"{counts['PASS']} pass, {counts['FAIL']} fail, {counts['INFO']} info, "
            f"{counts['BLOCKED']} blocked, over {len(cases)} test cases.", ""]
    if untrusted:
        out += [f"> **Bench data not trustworthy:** {', '.join(untrusted)} failed or blocked. Fix the bench and run the "
                "campaign again; no bench result below, pass or fail, counts.", ""]
    if not_run:
        out += [f"> **Campaign stopped after L0-CAL.** Not run: {', '.join(not_run)}.", ""]
    if counts["FAIL"]:
        out += [f"> **Failures:** {len(new)} new, {len(known)} known "
                f"(open findings: procedure §11 or catalogue known_failure). Only new failures need an issue; "
                f"known failures do not fail the campaign.", ""]
    if l1:
        out += ["> **L1 scope:** switching integration plus selected formal application criteria. First-50-ms startup, declared-window regulation and initial burst release are assessed. Full startup, repeated burst cycles and remaining scenarios are explicitly incomplete. No averaged model is required.", ""]
    if fixed:
        out += ["> **Findings ready to close:** " +
                ", ".join(f"[{f['issue']}]({f['url']})" if f["url"] else f["issue"] for f in fixed) +
                ": all their criteria pass in this campaign. Close the issue quoting this "
                "campaign ID and mark the finding Closed in §11.", ""]
    if counts["BLOCKED"]:
        blocked = sorted({case_of(r["id"]) for r in rows if r["verdict"] == "BLOCKED"})
        out += [f"> **Blocked:** {', '.join(blocked)}. See the results for the reason.", ""]
    if not rows:
        out += ["> **No criteria were reported.** Check the log files in this folder.", ""]

    out += ["## Setup", "",
            "| Item | Value |", "|---|---|",
            f"| Core commit | `{core}` |"]
    # Application rows appear only when the application is there (library checkout, L1 manifest).
    if LIBRARY.exists() or LIBRARY_OVERRIDDEN:
        out += [f"| Library commit | `{library}` (single_phase_inverter, "
                + library_source(LIBRARY)
                + (f", override `{LIBRARY}`" if LIBRARY_OVERRIDDEN else "") + ") |"]
    if l1:
        out += [f"| Plant model | {plant} |",
                f"| Contract | {contract} |",
                "| Control period | 100 µs (cold loop every 10 ticks) |"]
    out += [f"| Toolchain | gcc {gcc}, Python {platform.python_version()}"
            + (f", Pulsim {pulsim_version()}" if l1 else "") + " |",
            f"| Host | {platform.system()} {platform.release()} {platform.machine()} |",
            f"| Levels run | {', '.join(levels)} |", ""]

    if rows:
        out += ["## Verdicts", "", "```mermaid", "pie showData title Criteria by verdict"]
        out += [f'    "{v}" : {counts[v]}' for v in ("PASS", "FAIL", "INFO", "BLOCKED")
                if counts[v]]
        out += ["```", ""]

        out += coverage_part(args.out / "coverage.md")
        out += results_part(rows, args.logs)
    else:
        out += ["## Raw data", "", "| File | Content |", "|---|---|"]
        out += [f"| `{log.name}` | Full output of `{log.stem}` |" for log in args.logs]
        out.append("")
    if l1:
        out += ["### L1 files", "", "| File | Content |", "|---|---|",
                "| `l1-manifest.json` | Plant/profile/contract/toolchain identity |",
                "| `firmware-manifest.json` | Exact Core/dependency sources and native C-Block hash |",
                "| `contract.json` | Inputs, outputs and hardware-adapter assumptions |"]
        for file in sorted(args.out.glob("*/manifest.json")):
            out.append(f"| `{file.parent.name}/` | Scenario manifest, control.csv and waveforms.npz |")
        out.append("")
    if new:
        out += ["## Follow-up", "",
                "New failures: " + ", ".join(r["id"] for r in new) + ".", "",
                "Open one issue per failing test case on `luizvilla/Core` with the "
                "`needs-triage` label, quoting this campaign ID and the criterion IDs, "
                "then add it to the findings register (procedure §8.4, §11). Known "
                "failures already have an issue: comment there only if the behaviour changed.", ""]
    out += calls_part(args.out / "coverage-calls.md")

    args.out.mkdir(parents=True, exist_ok=True)
    record = args.out / "record.md"
    record.write_text("\n".join(out), encoding="utf-8")

    width = max([len(r["id"]) for r in rows] + [9])
    for r in sorted(rows, key=sort_key):
        tag = (f" (known {r['finding']['issue']})" if r["finding"]
               else " (NEW)" if r["verdict"] == "FAIL" else "")
        print(f"  {r['id']:<{width}}  {r['verdict']:<7}  {r['desc']}{tag}")
    print(f"\n{'FAIL' if failed else 'PASS'}: {counts['PASS']} pass, {counts['FAIL']} fail "
          f"({len(new)} new, {len(known)} known), {counts['INFO']} info, "
          f"{counts['BLOCKED']} blocked")
    if untrusted:
        print(f"Bench calibration did not pass ({', '.join(untrusted)}): the bench data is not trustworthy.")
    if not_run:
        print(f"Campaign stopped after L0-CAL; not run: {', '.join(not_run)}.")
    for f in fixed:
        print(f"Finding {f['issue']}: all its criteria pass. Ready to close.")
    print(f"Record: {record.relative_to(REPO) if record.is_relative_to(REPO) else record}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
