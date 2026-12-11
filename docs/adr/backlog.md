# Decisions backlog: 2026-11-05 to 2026-12-11

Built 2026-12-11 from:
- every PR and issue body on owntech-foundation/Core-staging (72 PRs, 79 issues) and luizvilla/Core (3 PRs, 44 issues), and every comment on them (164 and 110);
- `docs/adr/` on every branch;
- `GLOSSARY.md` on Staging `main`;
- the effort's local notes: the choice records CH1–CH7 and the iteration 4 framing (grilling of 2026-12-07). These are not in the repo; the ADRs below carry what they decided.

Each row says where the decision is written today, and what the domain-modeling skill would do with it. An **ADR** is used only when the decision passes all three of the skill's tests: hard to reverse, surprising without context, and the result of a real trade-off.

**Verdict column**

| Verdict | Meaning |
|---|---|
| **in ADR** | already recorded in a repo ADR |
| **ADR →** | should become an ADR (number proposed below) |
| **glossary** | a term: belongs in `GLOSSARY.md` |
| **doc** | belongs in a README, API doc or catalogue, not an ADR; the row says where it is |
| **none** | sequencing or a one-off; the ticket is enough |

## What exists in the repos

- **ADRs 0001–0008** come from Core2 (`apf_quadrature` and its branches). They are not on Staging `main`:
  - 0001 firmware in the loop via Pulsim;
  - 0002 switched plant only;
  - 0003 boost current-driven burst;
  - 0004 averaged model;
  - 0005 on-target timing tests (results in RAM, read over SWD);
  - 0006 control rate 20 kHz;
  - 0007 APF quadrature;
  - 0008 IAC two samples.
- **ADR 0009** (Safety API) is on Staging `main`, with dated implementation notes up to 2026-11-26.
- **ADR 0010** (critical task zero-latency, #151) and **ADR 0011** (failed clone BLOCKED, #147) are `proposed` in their PRs. Merging a PR accepts its ADR.
- **ADRs 0012, 0014, 0015**, the three ADR 0009 notes and the iteration 4 glossary terms are added by #152, the PR that adds this file.
- **Choice records CH1–CH7** are in the effort's local notes. For CH1–CH3, the reasons were reconstructed afterwards, and they wait for Luiz's confirmation.
- **Iteration 4 glossary terms** (Shield binding, Overlay structure, Overlay contents, Test level, Test scope, Shared resource, Interdependency, Configuration constraint) had never been committed. #152 adds them.

## A. Workflow, gate and graduation

| # | Date | Decision | Who | Written in | Verdict |
|---|---|---|---|---|---|
| A1 | 2026-11-25 | Self-hosted runner on Luiz's laptop. A run starts on the `spoc-run` label, then an approval in the `spoc-bench` environment. | Luiz | CH6; Core-staging#4, #12 | **ADR → 0014** |
| A2 | 2026-11-25 | Tests that flash the CUT run last. `bench_restore.sh` puts Core-CUT back before and after each campaign. | Luiz | #12 comment | doc: `tests/README.md` (on-target tests, `@flashes-cut`) |
| A3 | 2026-11-25 | A host-wide bench lock, because GitHub concurrency does not cover people or other sessions. | Luiz | #12 comment | doc: `tests/README.md` (bench lock) |
| A4 | 2026-11-25 | Host setup is a sudo script (`tests/runner/install.sh`), not a wizard. | Luiz | #12 comment | none |
| A5 | 2026-11-26 | Small fixes do not wait for the regression suite; their own before/after test is the evidence. | Luiz | #35 comment | in A8's ADR |
| A6 | 2026-11-26 | Zephyr bump plan: merge on Staging first; tag `pre-zephyr-4.4` just before; graduate only after the per-PR tier passes; build every example meanwhile. | Luiz | #35 comment | in A8's ADR |
| A7 | 2026-12-01 | A failed or blocked L0-CAL fails the campaign. | Luiz | #74 comment, PR #76 | in A8's ADR |
| A8 | 2026-12-03 | **The gate.** Every change reaches Core by graduation. Each PR carries a change-class label, and each class has its own gate row. The whole per-PR tier runs, with no selection by touched paths. A bench fault gets one rerun and no manual override. A code fault is fixed or made a known failure. | Luiz (grilling) | #13 resolution | **ADR → 0012** |
| A9 | 2026-12-03 | Approving a labelled run is a security review of `tests/`, `.github/` and `tests/runner/`. Approvers are Luiz and the maintainers he names; self-approval is allowed. | Luiz | #13 resolution | in A1's ADR |
| A10 | 2026-12-03 | Graduation report: Markdown made by a script from the records, in 6 sections, used as the graduation PR body. | Luiz | #13, #93 | doc: PR #140 (open) |
| A11 | 2026-12-03 | One graduation PR per original Core PR. The Staging records suffice unless the diff differs outside `tests/`. The test framework stays on Staging until the maintainers approve the pipeline. | Luiz | #13 | in A8's ADR |
| A12 | 2026-12-03 | Graduation is refused while a public call has no coverage-matrix row. | Luiz | #13, PR #66 | in A8's ADR |
| A13 | 2026-12-03 | Nightly tier at 02:00 Paris on Staging `main`, only when `main` changed, with no approval. A failure opens or updates one "nightly FAIL" issue. | Luiz | #13, #91 | doc: PR #141 (open) |
| A14 | 2026-12-03 | L0-CAL retries an `invalid` reading up to 3 times. | Luiz | #13, #90 | doc: PR #148 (open) |
| A15 | 2026-12-03 | Pilot graduation: changed from DAC init to the critical task period (Core#174). The #13 text still says DAC init. | Luiz | #94 | none (fix the #13 text) |
| A16 | 2026-12-07 | Any pass→fail before/after on the Zephyr bump blocks it. A bench fault gets one rerun and never an override; there is no maintainer waiver. | Luiz | framing Q7 | in A8's ADR |
| A17 | 2026-12-07 | "The testing PR" is Core#176; Core#160 graduates after it. Four tracks, A–D. | Luiz | framing Q15–16 | none |
| A18 | 2026-12-08 | Safety tests split by tier: per-PR (L0-SUP/STK, CMP/AWD/SST, INV, TRP Twist) and nightly (TOV, CPU, LAT, ADC, EDG). The nightly tier also runs once on the PR branch before the merge. | Luiz | lv#34, lv#46 | doc: `tests/catalogue.json` tiers, `tests/README.md` |
| A19 | 2026-12-09 | L0-TOV-04 judges the Safety API build (B1) only; late periods in B0 and B2 are information (#127). | Luiz | PR #125 body, lv#46 | **ADR 0009 note** (missing) |

## B. How the bench tests Core

| # | Date | Decision | Who | Written in | Verdict |
|---|---|---|---|---|---|
| B1 | 2026-11-05 | Core2's own framework (catalogue, `run_all.sh`, one `@@` line per criterion, records). twister and `pio test` were never compared. | (came with the work) | CH1 (reasons to confirm) | **ADR → 0013** after Luiz confirms the reasons |
| B2 | 2026-11-19 | One test firmware per module, built from the PR's tree. Core-CUT is only the rest state and the L0-CAL source. | Luiz | CH2 (reasons to confirm); Core-staging#3 | in B1's ADR |
| B3 | 2026-11-12 | Results in RAM, read over SWD; no console in the measurement. | Luiz | Core2 ADR 0005 (not on Staging), CH3 | in B1's ADR (cite ADR 0005) |
| B4 | 2026-12-01 | Scope inputs: CH2 is a direct probe on PA9 (pin 14), CH3 on PB12 (pin 2). BNC2/3 are off the scope. | Luiz | #16 comment, CH4 | doc: `tests/l0/spoc_cal/README.md` (direct probes) |
| B5 | 2026-12-01 | TP1–TP3 and TP5–TP7 stay soldered. | Luiz | #16, CH5 | doc: `tests/l0/spoc_cal/README.md` |
| B6 | 2026-11-18 | Rigol driver `rigol_mho.py` over Linux usbtmc. | Luiz | CH7 | none |
| B7 | 2026-12-07 | A test is named by its level (L0/L1/L2) and its scope. | Luiz | framing Q2; Test level / Test scope terms | **glossary** (#152) |
| B8 | 2026-12-07 | Average model is an L1 scope. Pure design checks with no firmware are not Core regression tests; the D- prefix goes. | Luiz | framing Q13, PR #112 | glossary + doc (catalogue ID rule) |
| B9 | 2026-12-07 | **Shield API on a bare Spin: check the chain, not the values.** Whether a gain matches the physical sensor is an overlay-contents question, answered only by L2 data. | Luiz | framing Q8, #41, #103 | **ADR → 0015** |
| B10 | 2026-12-07 | Overlay completeness is a blocking build-only check on all overlays. It doubles as the calibration row's `zephyr.dts` check. | Luiz | framing Q10, #41 | in B9's ADR |
| B11 | 2026-12-07 | Shields per tier: per-PR `twist_v1_4_2` and `ownverter_v1_1_0`; nightly and build-only, all of them. O2 dropped (it does not build on Staging). | Luiz | framing Q9, Q16, #41 | doc: `tests/catalogue.json` (in the shield stack, #116–#121) |
| B12 | 2026-12-07 | Interdependencies come in three kinds: setting, budget, configuration constraint. | Luiz | framing Q11, #98, #99 | **glossary** (#152) |
| B13 | 2026-12-07 | L2 is automated, modelled on powerTestBench; how it converges with Core2's L2 is open (CH8). | Luiz | framing Q14, #102 | ADR later, once CH8 is settled |
| B14 | 2026-12-11 | A failed library clone is BLOCKED; no library cache until the libraries are pinned. | Luiz | ADR 0011 (#147) | **in ADR** (accepted) |

## C. Core API behaviour (small fixes on Staging)

| # | Date | Decision | Who | Written in | Verdict |
|---|---|---|---|---|---|
| C1 | 2026-11-26 | Merge order of the ADC dispatch fixes: Core#161 and #173 go in one combined PR; #162 needs #175. | Luiz | #9 comment, PR #34 | none |
| C2 | 2026-11-26 | `connectCapacitor()` / `disconnectCapacitor()` are Twist-only, guarded in `Power.h`. | Luiz | #53 | doc: `Power.h` guard |
| C3 | 2026-11-26 | `enableAcquisition(2)` defaults to ADC1, by the "lowest ADC" rule. This is a behaviour change, to be noted in the graduation PR. | Luiz | PR #57 comment | doc: `DataAPI.h` ("lowest number"); to note in the graduation PR |
| C4 | 2026-11-26 | Gaps in the old Safety API: document, don't fix; the new Safety API covers them. | Luiz | #47 | none (superseded by PR #125) |
| C5 | 2026-11-26 | Ownverter I_HIGH reads `+I`, its true sign. This supersedes lv#28 of 2026-11-24, which kept `−I`. | Luiz | Core-staging#17, PR #123; ADR 0009 amended 2026-11-26 | **in ADR** (0009) |
| C6 | 2026-11-26 | A calibration change is cleared by data from 3 boards, a `zephyr.dts` check and a sign-off, not by a SPOC test. | Luiz | #17, PR #123, #13 | in A8's ADR |
| C7 | 2026-12-01 | HRTIM duty near 1 rounds up to 100 %, as a duty near 0 rounds down (center-aligned only). | Luiz | PR #80 | doc: `hrtim.h` (duty cycle update) |
| C8 | 2026-12-02 | Data API safe restart: `start()` works again after `stop()`. | Luiz | PR #86, #70 | doc: `DataAPI.h` (`stop()`) |
| C9 | 2026-12-02 | `convertValue()` returns `NO_VALUE` when the channel has no conversion parameters. | Luiz | PR #82, #68 | doc: `DataAPI.h` (`convertValue()`) |
| C10 | 2026-12-07 | Interdependency pilot: Luiz's position is R2 (recompute when exact, refuse otherwise; `setFrequency()` returns a code). The fallback is R3. The maintainers decide. | Luiz (position) | framing Q12, #101 | **ADR later**, when #101 is decided |
| C11 | 2026-12-09 | NVS: "pin not found" is `-2` as documented, a version mismatch gets `-6`, and `nvs_storage_store_data` returns `0`. | Luiz | PR #145 | doc: in PR #145 (open) |
| C12 | 2026-12-11 | The critical task is a zero-latency interrupt on both sources, so it makes no kernel call. | Luiz | ADR 0010 (#151) | **in ADR** (accepted) |

## D. Safety API (luizvilla/Core → Core-staging)

All of these are in **ADR 0009** (decision and dated notes), except the last three rows.

| # | Date | Decision | Written in |
|---|---|---|---|
| D1 | 2026-11-14 | Hardware protection paths, CPU supervision, one API, DTS-generated tests | ADR 0009 |
| D2 | 2026-11-14 | ADC watchdogs through data acquisition; `hardware-bounds` default; start-up order | ADR 0009 note, lv#19 |
| D3 | 2026-11-14 | Class B self-tests: run-time RAM coverage = `.data`/`.bss`; `idle-band`; a failed self-test clears only with a reboot | ADR 0009 note, lv#21 |
| D4 | 2026-11-15 | Safety cost limit is a fixed 5 µs at every rate | ADR 0009 note, lv#27 |
| D5 | 2026-11-17 | SPOC bench wiring for L0 | ADR 0009 note, lv#26 |
| D6 | 2026-11-20 | Repeat-clear rule, reading B; frozen-sensor check | ADR 0009 note, lv#23 |
| D7 | 2026-11-23 | The watchdog path's reaction time follows the ADC sequence | ADR 0009 note, lv#23 |
| D8 | 2026-11-24 | V1–V3_LOW keep the −10 V low limit | lv#28 only. Covered by ADR 0009? Not checked |
| D9 | 2026-11-25 | The Zephyr 4.4.2 bump lands before the Safety API | lv#31, ADR 0009 note of 2026-11-25 |
| D10 | 2026-11-26 | Timing overhead declared, no fix before the PR | ADR 0009 note, lv#33 |
| D11 | 2026-11-26 | No I_HIGH limit on the Ownverter for now; backup watchdog 41 counts beyond the comparator | ADR 0009 (amended), lv#43 |
| D12 | 2026-11-26 | The Safety API goes to Core-staging as one PR, with its tests in the same PR | lv#31 resolution; ADR 0009 mentions Core-staging |
| D13 | 2026-11-14 | V_HIGH has `priority = <15>` on every shield | lv#17 "to review"; **no `priority` in ADR 0009**, and no record that Luiz confirmed it |
| D14 | 2026-12-08 | Port: staging's `tests/common` wins; L0-SAF is retired; `docs/testing/design/` stays out | lv#34 only: **ADR 0009 note missing** |
| D15 | 2026-12-09 | A software-triggered ADC that the Safety API watches gets its HRTIM trigger; the master counts at 10 kHz from data start (option B) | PR #125 body only: **ADR 0009 note missing** |

## ADRs from this backlog

Numbers continue after 0011. Status `accepted`, with the original date, because the decision is already made.

| ADR | Title | From |
|---|---|---|
| 0012 (#152) | Every change reaches Core by graduation, through a gate per change class | A5–A8, A11, A12, A16, C6 |
| 0013 (kept free) | The bench runs Core2's framework, one test firmware per module, results over SWD | B1–B3 (needs Luiz to confirm CH1–CH3 reasons first) |
| 0014 (#152) | The SPOC bench runner is self-hosted; a labelled run is approved as a security review | A1, A9 |
| 0015 (#152) | Shield API on a bare Spin: check the chain, not the values | B9, B10 |
| 0009 notes (#152) | Three notes: 2026-12-08 port decisions (D14), 2026-12-09 ADC trigger option B (D15), 2026-12-09 L0-TOV-04 judges B1 only (A19) | D14, D15, A19 |
| later | Interdependency pilot (C10), once #101 is decided; L2 automation (B13), once CH8 is settled | C10, B13 |

**Glossary:** #152 adds the 8 iteration 4 terms. #151 adds **Critical task** and #147 adds **Blocked**.

## Decisions still open

| Decision | Who | Where |
|---|---|---|
| `k_busy_wait()` in a zero-latency critical task | Luiz | #151, ADR 0010 |
| Interdependency pilot R2 / R3 | maintainers | #101 |
| L2 convergence (CH8) | Luiz | #102, framing Q14 |
| The gate revised per change class (this closes iteration 4) | Luiz | #13 |
| The reasons behind CH1–CH3, and V_HIGH priority 15 (D13) | Luiz | choice records, lv#17 |
| Background-task stack size default (1024 B overflowed on 2026-11-13) | Luiz | lv#16 |
| ADC conversions stopped, and a thread spinning under `irq_lock()`: not caught | Luiz | lv#23 |
| TIM6 period range: a software divider or the prescaler | Luiz | Core-staging#18 |
| Merge Core's `main` back into Staging after each graduation | Luiz | #153 (ADR 0016 when decided) |

## Decided on 2026-12-11

- ADR 0010 accepted: the critical task is zero-latency on both sources (#151).
- ADR 0011 accepted: a failed clone is `BLOCKED`, and a `BLOCKED` build does not fail the campaign (#147).
- #146 is `class:fix`.
- Merged branches on Core-staging deleted.
