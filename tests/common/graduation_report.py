#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file graduation_report.py
## @brief Writes the graduation report (the graduation PR body) from campaign records (Core-staging#93, gate #13).
## @par Usage
##   python3 tests/common/graduation_report.py --class fix --staging-pr 31 --closes 174 --own L0-CTK \
##       --before tests/out/<campaign before> --after tests/out/<campaign after> [--out report.md]
##       fetches the Staging PRs, their labelled SPOC runs (and artifacts) and the build checks with `gh`,
##       checks the gate of the change class, and writes the six-section report.
##   python3 tests/common/graduation_report.py --facts facts.json [--out report.md]
##       the same from facts saved earlier (--dump-facts FILE), without the network (self-test L0-FWK-07/08).
## @par Exit code
##   0: report written. 2: refused, the reasons on stderr (gate not met, a public call without a matrix row,
##   a missing record). 1: usage or fetch error.
## @par Gate (Core-staging#13)
##   docs: build checks pass. fix: build + a passing labelled run (per-PR tier) on the merged head; its own test
##   fails before and passes after (or, with --no-behaviour-change, passes both). feature: fix's run and own
##   tests + a nightly PASS on a `main` commit that contains the merge. platform: build + labelled run + the
##   per-PR tier before (the `pre-*` tag) and after (tag + change): no pass->fail. calibration: build +
##   --production-data (3 or more boards, #17). All classes: every public call has a coverage-matrix row.
## Standard library only (plus `gh` on PATH when fetching).
"""Graduation report: six sections generated from the campaign records, refused when the gate is not met."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
STAGING = "owntech-foundation/Core-staging"
CORE = "owntech-foundation/Core"
GH = "https://github.com"
CLASSES = {
    "docs": "docs-only",
    "fix": "small fix",
    "feature": "feature",
    "platform": "platform change",
    "calibration": "calibration change",
}
GATE_TEXT = {
    "docs": "build checks only",
    "fix": "build checks + the whole per-PR tier, with its own test failing before and passing after",
    "feature": "build checks + the whole per-PR tier with its own new tests + a nightly PASS on a `main` commit "
               "that contains it",
    "platform": "build checks + the whole per-PR tier, and the per-PR tier against the `pre-*` tag: "
                "a pass→fail blocks, a fail→fail is a known failure",
    "calibration": "build checks + a `zephyr.dts` check + production data from 3 or more boards "
                   "(a declared exception to the bench-test rule)",
}
BENCH_CLASSES = ("fix", "feature", "platform")
OK = ("PASS", "INFO")


# ---------------------------------------------------------------- campaign records

def front_matter(text: str) -> dict:
    """The YAML-like header of a record.md, as strings (counts parsed to ints)."""
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    out: dict = {}
    for line in (m.group(1).splitlines() if m else []):
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip()
    counts = re.findall(r"(\w+): (\d+)", out.get("counts", ""))
    out["counts"] = {k: int(v) for k, v in counts}
    return out


def find_campaign(path: Path) -> Path:
    """A campaign folder, or the one campaign folder inside a downloaded artifact."""
    if (path / "record.md").exists():
        return path
    found = sorted(p.parent for p in path.rglob("record.md"))
    if len(found) != 1:
        raise FileNotFoundError(f"{path}: expected one campaign (record.md), found {len(found)}")
    return found[0]


def load_campaign(path: Path) -> dict:
    """Header and criteria of a campaign folder: {name, verdict, counts, commit, rows: {id: row}}."""
    path = find_campaign(Path(path))
    fm = front_matter((path / "record.md").read_text(encoding="utf-8"))
    rows = {}
    for log in sorted(path.glob("*.log")):
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.startswith("@@\t"):
                continue
            f = line.split("\t")[1:] + [""] * 5
            rows[f[0]] = dict(id=f[0], verdict=f[1], what=f[2], expected=f[3], measured=f[4])
    return dict(name=fm.get("campaign", path.name), verdict=fm.get("verdict", "?"), counts=fm["counts"],
                commit=fm.get("core_commit", "?"), rows=rows)


def counts_text(c: dict) -> str:
    n = c["counts"]
    return f'{n.get("PASS", 0)} pass, {n.get("FAIL", 0)} fail, {n.get("INFO", 0)} info, {n.get("BLOCKED", 0)} blocked'


def own_rows(camp: dict, own: list[str]) -> dict:
    """Criteria that belong to the change's own tests (IDs or ID prefixes such as L0-CTK)."""
    return {k: r for k, r in camp["rows"].items()
            if any(k == o or k.startswith(o + "-") or k.startswith(o + ".") for o in own)}


def known_failures(catalogue: Path) -> list[dict]:
    """Catalogue `known_failure` marks: {issue, url, criteria, note, test}."""
    if not catalogue.exists():
        return []
    out = []
    for t in json.loads(catalogue.read_text(encoding="utf-8")).get("tests", []):
        k = t.get("known_failure")
        if k:
            out.append(dict(issue=k["issue"], url=k.get("url", ""), criteria=k.get("criteria") or [t["id"]],
                            note=k.get("note", ""), test=t["id"]))
    return out


def known_for(cid: str, marks: list[dict]):
    return next((k for k in marks if any(cid == c or cid.startswith(c + ".") for c in k["criteria"])), None)


# ---------------------------------------------------------------- facts (fetched with gh, or read from a file)

def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout


def gh_json(*args: str):
    return json.loads(gh(*args) or "null")


def fetch_pr(n: int) -> dict:
    d = gh_json("pr", "view", str(n), "-R", STAGING, "--json",
                "number,title,state,mergedAt,mergeCommit,headRefOid,files,commits,author,statusCheckRollup")
    return dict(number=n, title=d["title"], state=d["state"], merged_at=(d.get("mergedAt") or "")[:10],
                merge_commit=(d.get("mergeCommit") or {}).get("oid", ""), head=d["headRefOid"],
                author=(d.get("author") or {}).get("name") or (d.get("author") or {}).get("login", ""),
                commits=[c["oid"] for c in d.get("commits", [])],
                files=[dict(path=f["path"], additions=f["additions"], deletions=f["deletions"])
                       for f in d.get("files", [])],
                checks=[dict(name=c.get("name") or c.get("context", ""), conclusion=(c.get("conclusion") or
                             c.get("state") or "").upper(), url=c.get("detailsUrl") or c.get("targetUrl", ""))
                        for c in d.get("statusCheckRollup", [])])


def fetch_spoc_runs(sha: str) -> list[dict]:
    runs = gh_json("api", f"repos/{STAGING}/actions/workflows/spoc.yml/runs?head_sha={sha}&per_page=20")
    return [dict(run_id=r["id"], url=r["html_url"], sha=r["head_sha"], conclusion=r.get("conclusion") or "",
                 event=r["event"], title=r.get("display_title", ""), created=r["created_at"][:10])
            for r in runs.get("workflow_runs", [])]


def download_campaign(run_id: int, cache: Path) -> str:
    dest = cache / str(run_id)
    if not dest.exists():
        dest.mkdir(parents=True)
        gh("run", "download", str(run_id), "-R", STAGING, "-D", str(dest))
    return str(find_campaign(dest))


def contains(base: str, head: str) -> bool:
    """Whether commit `head` contains commit `base` (GitHub compare: head is ahead of or equal to base)."""
    d = gh_json("api", f"repos/{STAGING}/compare/{base}...{head}")
    return d.get("status") in ("ahead", "identical")


def gather(a: argparse.Namespace) -> dict:
    """Facts for the report, fetched from GitHub; every record the report reads is a local folder."""
    cache = Path(a.cache)
    prs = [fetch_pr(n) for n in a.staging_pr]
    runs = []
    for pr in prs:
        for r in fetch_spoc_runs(pr["head"]):
            if r["conclusion"] in ("success", "failure"):
                r["pr"] = pr["number"]
                r["campaign"] = download_campaign(r["run_id"], cache)
                runs.append(r)
                break  # newest finished run on the merged head
    nightly = []
    if a.change_class == "feature":
        for r in gh_json("api", f"repos/{STAGING}/actions/workflows/spoc.yml/runs?branch=main&per_page=30"
                         ).get("workflow_runs", []):
            if r["event"] in ("schedule", "workflow_dispatch") and r.get("conclusion") in ("success", "failure"):
                ok = all(contains(p["merge_commit"], r["head_sha"]) for p in prs if p["merge_commit"])
                nightly.append(dict(run_id=r["id"], url=r["html_url"], sha=r["head_sha"],
                                    conclusion=r["conclusion"], contains=ok, created=r["created_at"][:10]))
    return dict(change_class=a.change_class, feature=a.feature or (prs[0]["title"] if prs else ""),
                closes=a.closes, core_pr=a.core_pr, staging_prs=prs, labelled_runs=runs, nightly=nightly,
                before=a.before, after=a.after, own=a.own, no_behaviour_change=a.no_behaviour_change,
                production_data=a.production_data, exceptions=a.exception, supervised=a.supervised,
                not_decided=a.not_decided, author=a.author or (prs[0]["author"] if prs else ""))


# ---------------------------------------------------------------- coverage

def coverage_facts() -> dict:
    """The coverage check on this checkout: {ok, calls, covered, gaps, problems}."""
    sys.path.insert(0, str(HERE))
    import catalogue
    import coverage
    m = coverage.matrix(catalogue.load(), [], baseline_camps=[])
    t = coverage.totals(m)
    p = m["problems"]
    return dict(ok=not (p["missing"] or p["unknown_covers"] or p["bad_gaps"]), calls=t["calls"],
                covered=t["covered"], gaps=t["gaps"], missing=list(p["missing"]))


# ---------------------------------------------------------------- the gate

def refusals(f: dict, before: dict | None, after: dict | None, runs: list[dict]) -> list[str]:
    """Why the report must not be written; empty when the gate of the change class is met."""
    why = []
    cls = f["change_class"]
    cov = f["coverage"]
    if not cov["ok"]:
        why.append(f"coverage: {len(cov['missing'])} public calls have no matrix row "
                   f"({', '.join(cov['missing'][:5])}{'…' if len(cov['missing']) > 5 else ''})")
    for pr in f["staging_prs"]:
        if pr.get("state") != "MERGED":
            why.append(f"Staging PR #{pr['number']} is not merged")
        bad = [c["name"] for c in pr.get("checks", []) if c["conclusion"] in ("FAILURE", "CANCELLED", "TIMED_OUT")]
        if bad:
            why.append(f"Staging PR #{pr['number']}: build checks failed: {', '.join(bad)}")
    if cls in BENCH_CLASSES:
        for pr in f["staging_prs"]:
            mine = [r for r in runs if r["pr"] == pr["number"]]
            if not mine:
                why.append(f"Staging PR #{pr['number']}: no labelled SPOC run on its merged head")
            elif mine[0]["conclusion"] != "success" or mine[0]["camp"]["verdict"] != "PASS":
                why.append(f"Staging PR #{pr['number']}: labelled run {mine[0]['run_id']} is not a PASS")
    if cls in ("fix", "feature"):
        if not f["own"]:
            why.append("no own test given (--own): the test behind the change must be in the catalogue")
        elif before is None or after is None:
            why.append("own test: --before and --after campaigns are needed")
        else:
            b, a = own_rows(before, f["own"]), own_rows(after, f["own"])
            if not a:
                why.append(f"own test: no criterion of {', '.join(f['own'])} in the after campaign")
            elif any(r["verdict"] not in OK for r in a.values()):
                why.append("own test: not every criterion passes after the change")
            elif f["no_behaviour_change"]:
                if any(r["verdict"] not in OK for r in b.values()):
                    why.append("own test: --no-behaviour-change, but it does not pass before the change")
            elif not any(r["verdict"] == "FAIL" for r in b.values()):
                why.append("own test: it does not fail before the change (use --no-behaviour-change if that is "
                           "the point)")
    if cls == "feature" and not any(n["conclusion"] == "success" and n["contains"] for n in f["nightly"]):
        why.append("feature: no nightly PASS on a `main` commit that contains the merge")
    if cls == "platform":
        if before is None or after is None:
            why.append("platform: --before (the `pre-*` tag) and --after (tag + change) campaigns are needed")
        else:
            pf = [k for k, r in before["rows"].items() if r["verdict"] in OK
                  and after["rows"].get(k, {}).get("verdict") == "FAIL"]
            if pf:
                why.append(f"platform: {len(pf)} pass→fail against the tag ({', '.join(pf[:5])})")
    if cls == "calibration" and not f["production_data"]:
        why.append("calibration: --production-data is needed (3 or more boards, #17)")
    return why


# ---------------------------------------------------------------- the report

def link_core(n: int, kind: str = "issues") -> str:
    return f"[#{n}]({GH}/{CORE}/{kind}/{n})"


def link_pr(n: int) -> str:
    return f"[Core-staging#{n}]({GH}/{STAGING}/pull/{n})"


def run_link(r: dict) -> str:
    return f"[run {r['run_id']}]({r['url']})"


def table(rows: list[list[str]], head: list[str]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return out + ["| " + " | ".join(str(c or "").replace("|", "\\|") for c in r) + " |" for r in rows]


def cell(r: dict | None) -> str:
    if r is None:
        return "not run"
    v = r["verdict"]
    return f"{r['measured']} **{v}**" if v in ("FAIL", "BLOCKED") else f"{r['measured']} {v}"


def render(f: dict, before: dict | None, after: dict | None, runs: list[dict], marks: list[dict]) -> str:
    cls = f["change_class"]
    prs = f["staging_prs"]
    L: list[str] = []
    closes = ", ".join(link_core(n) for n in f["closes"])
    lead = (f"Fixes {', '.join('#%d' % n for n in f['closes'])}. " if f["closes"] else "")
    passed = [r for r in runs if r["conclusion"] == "success"]
    L.append(lead + "**Graduation from Core-staging." +
             (f" Labelled run passed ({', '.join(run_link(r) for r in passed)}).**" if passed else "**"))
    L += ["", "## In plain words", "",
          "<!-- Written by the author (Context, Problem, Fix, Proof), in Simplified Technical English: "
          "see the core-pr skill. The script does not write this part. -->", ""]

    # 1. Header
    files = [p for pr in prs for p in pr["files"] if not p["path"].startswith("tests/")]
    add, rem = sum(p["additions"] for p in files), sum(p["deletions"] for p in files)
    head = []
    if f["closes"]:
        head.append(["**Closes**", "issue " + closes if len(f["closes"]) == 1 else "issues " + closes])
    if f.get("core_pr"):
        head.append(["**Core PR**", link_core(f["core_pr"], "pull")])
    for pr in prs:
        own = [c[:7] for c in pr["commits"]]
        head.append(["**Staging PR**", f"{link_pr(pr['number'])}, merged {pr['merged_at']} "
                     f"(`{pr['merge_commit'][:7]}`); commits {', '.join('`%s`' % c for c in own)}"])
    head.append(["**Change class**", CLASSES[cls]])
    if files:
        head.append(["**Files**", ", ".join(f"`{p['path']}`" for p in files) + f" (+{add} −{rem})"])
    head.append(["**Tests**", "stay on Core-staging with the test framework; linked below"])
    L += ["## 1. Header", ""] + table(head, ["", ""]) + [""]

    # 2. Gate applied
    gate = []
    for pr in prs:
        checks = pr.get("checks", [])
        ok = all(c["conclusion"] in ("SUCCESS", "NEUTRAL", "SKIPPED") for c in checks)
        gate.append(["Build-only", "PASS" if ok else "**FAIL**",
                     f"Core-staging CI on #{pr['number']}: " + (", ".join(dict.fromkeys(c["name"] for c in checks)) or "none")])
    for r in runs:
        c = r["camp"]
        v = "PASS" if r["conclusion"] == "success" and c["verdict"] == "PASS" else "FAIL"
        gate.append([f"Per-PR (labelled SPOC run on #{r['pr']})", f"**{v}**: {counts_text(c)}",
                     f"{run_link(r)} (record in the summary, campaign `{c['name']}` in the artifact)"])
    for n in f["nightly"]:
        if n["contains"]:
            gate.append(["Nightly on `main`", "**PASS**" if n["conclusion"] == "success" else "**FAIL**",
                         f"{run_link(n)} on `{n['sha'][:7]}`, {n['created']}"])
    if cls == "platform" and before and after:
        gate.append(["Per-PR against the tag", "see section 3", f"`{before['name']}` vs `{after['name']}`"])
    if cls == "calibration":
        gate.append(["Production data", "given", f["production_data"]])
    L += ["## 2. Gate applied", "", f"{CLASSES[cls].capitalize()}: {GATE_TEXT[cls]} "
          f"([gate]({GH}/{STAGING}/issues/13)).", ""] + table(gate, ["Tier", "Verdict", "Record"]) + [""]

    # 3. Own tests
    L += ["## 3. Own tests: before and after", ""]
    if cls in ("fix", "feature") and before and after:
        b, a = own_rows(before, f["own"]), own_rows(after, f["own"])
        changed = [k for k in sorted(a) if b.get(k, {}).get("verdict") != a[k]["verdict"]]
        L += [f"{', '.join(f['own'])}. Campaigns `{before['name']}` (before) and `{after['name']}` (after).", ""]
        rows = [[f"{k} {a[k]['what']}", a[k]["expected"], cell(b.get(k)), cell(a[k])] for k in changed]
        rows.append(["**Campaign**", "", f"**{before['verdict']}** {before['counts'].get('PASS', 0)} / "
                     f"{before['counts'].get('FAIL', 0)}", f"**{after['verdict']}** "
                     f"{after['counts'].get('PASS', 0)} / {after['counts'].get('FAIL', 0)}"])
        L += table(rows, ["Criterion", "Expected", "Before", "After"]) + [""]
        same = len(a) - len(changed)
        if same:
            L += [f"{same} other criteria of the same tests have the same verdict before and after.", ""]
    elif cls == "platform" and before and after:
        keys = sorted(set(before["rows"]) | set(after["rows"]))
        trans: dict = {}
        for k in keys:
            t = (before["rows"].get(k, {}).get("verdict", "—"), after["rows"].get(k, {}).get("verdict", "—"))
            trans[t] = trans.get(t, 0) + 1
        L += [f"Same tests, firmware at the tag (`{before['name']}`) and at the tag + the change "
              f"(`{after['name']}`).", ""]
        L += table([[f"{x} → {y}", str(n)] for (x, y), n in sorted(trans.items())], ["Verdict", "Criteria"]) + [""]
    else:
        L += ["No own bench test for this change class.", ""]

    # 4. Coverage and timing
    cov = f["coverage"]
    timing = []
    for r in runs:
        timing += [x for k, x in r["camp"]["rows"].items() if k.startswith("L0-TIM") and x["verdict"] == "FAIL"]
    L += ["## 4. Coverage and timing", "",
          f"- **Coverage:** the coverage check passes. All {cov['calls']} public calls have a matrix row: "
          f"{cov['covered']} covered, {cov['gaps']} gaps with a reason.",
          "- **Timing:** " + ("no call moved beyond the threshold (L0-TIM)." if not timing else
                              "beyond the threshold: " + "; ".join(f"{x['id']} {x['what']}: {x['measured']} "
                                                                    f"(limit {x['expected']})" for x in timing)), ""]

    # 5. Departures
    known = []
    for r in runs:
        for k, x in sorted(r["camp"]["rows"].items()):
            m = known_for(k, marks)
            if x["verdict"] == "FAIL" and m:
                known.append(f"{k}: [{m['issue']}]({m['url']})" if m["url"] else f"{k}: {m['issue']}")
    dep = ["- **Test framework:** the tests stay on Core-staging. Core gets the code change only. The framework "
           "comes to Core when the maintainers agree."]
    dep.append("- **Known failures:** " + ("none in the labelled run." if not known else "; ".join(known) + "."))
    for s in f["supervised"]:
        dep.append(f"- **Supervised evidence:** {s}")
    for e in f["exceptions"]:
        dep.append(f"- **Declared exception:** {e}")
    if cls == "calibration":
        dep.append(f"- **Declared exception:** bench-test rule (production data instead, #17): {f['production_data']}")
    for n in f["not_decided"]:
        dep.append(f"- **Not decided here:** {n.rstrip('.')}.")
    L += ["## 5. Departures", ""] + dep + [""]

    # 6. Sign-off
    who = f.get("author") or "the author"
    L += ["## 6. Sign-off", ""] + table([["**Signed by**", "_(to be filled by the signer)_"], ["**Date**", ""],
                                         ["**Author of the change**",
                                          f"{who}. If {who.split()[0]} signs, this is the author's own sign-off."]],
                                        ["", ""]) + [""]
    return "\n".join(L)


# ---------------------------------------------------------------- main

def build(f: dict, base: Path) -> tuple[str, list[str]]:
    """The report and the refusals, from facts; campaign paths are relative to `base`."""
    def camp(p):
        return load_campaign(base / p) if p else None
    before, after = camp(f.get("before")), camp(f.get("after"))
    runs = [dict(r, camp=load_campaign(base / r["campaign"])) for r in f.get("labelled_runs", [])]
    why = refusals(f, before, after, runs)
    marks = known_failures(base / f["catalogue"]) if f.get("catalogue") else known_failures(REPO / "tests/catalogue.json")
    return ("" if why else render(f, before, after, runs, marks)), why


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--facts", type=Path, help="read the facts from this file instead of GitHub")
    ap.add_argument("--dump-facts", type=Path, help="also write the facts gathered to this file")
    ap.add_argument("--class", dest="change_class", choices=sorted(CLASSES))
    ap.add_argument("--staging-pr", type=int, action="append", default=[], help="Staging PR number (repeat)")
    ap.add_argument("--closes", type=int, action="append", default=[], help="Core issue it closes (repeat)")
    ap.add_argument("--core-pr", type=int, help="existing Core PR that becomes the graduation PR")
    ap.add_argument("--feature", help="feature name (default: the first Staging PR's title)")
    ap.add_argument("--own", action="append", default=[], help="own test ID or prefix, e.g. L0-CTK (repeat)")
    ap.add_argument("--before", help="campaign folder before the change (or at the pre-* tag)")
    ap.add_argument("--after", help="campaign folder with the change")
    ap.add_argument("--no-behaviour-change", action="store_true", help="own test passes before and after")
    ap.add_argument("--production-data", help="calibration: link to the production data (3+ boards)")
    ap.add_argument("--exception", action="append", default=[], help="declared exception (repeat)")
    ap.add_argument("--supervised", action="append", default=[], help="supervised evidence and who (repeat)")
    ap.add_argument("--not-decided", action="append", default=[], help="left open by this change (repeat)")
    ap.add_argument("--author", help="author of the change (default: the PR author)")
    ap.add_argument("--cache", default=str(REPO / "tests/out/graduation"), help="where run artifacts go")
    ap.add_argument("--out", type=Path, help="write the report here (default: stdout)")
    a = ap.parse_args(argv)
    try:
        if a.facts:
            f = json.loads(a.facts.read_text(encoding="utf-8"))
            base = a.facts.parent
        else:
            if not (a.change_class and a.staging_pr):
                ap.error("--class and --staging-pr are needed (or --facts)")
            f = gather(a)
            f["coverage"] = coverage_facts()
            base = Path(".")
        if a.dump_facts:
            a.dump_facts.write_text(json.dumps(f, indent=1) + "\n", encoding="utf-8")
        report, why = build(f, base)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as ex:
        print(f"graduation_report: {ex}", file=sys.stderr)
        return 1
    if why:
        print("Graduation report refused: the gate is not met.", file=sys.stderr)
        for w in why:
            print(f"- {w}", file=sys.stderr)
        return 2
    if a.out:
        a.out.write_text(report + "\n", encoding="utf-8")
    else:
        print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
