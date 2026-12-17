# tests/common

Shared code for every test. Nothing here is compiled into the firmware.

| File | Role |
|---|---|
| [`check.h`](check.h) | `tc::Criterion`, `tc::info`, `tc::blocked`, `tc::finish`: per-criterion reporting |
| [`make_record.py`](make_record.py) | Turns result lines into `record.md` |
| [`review_report.py`](review_report.py) | Writes a campaign's or study's `report.html` |
| [`interactive_plot.py`](interactive_plot.py) | Interactive review figures: zoom in time, read values (uPlot) |
| [`vendor/`](vendor/) | uPlot 1.6.32 (MIT, `uPlot-LICENSE`), inlined into the review pages so they work offline |
| [`catalogue.py`](catalogue.py) | Loads and checks [`../catalogue.json`](../catalogue.json) |
| [`coverage.py`](coverage.py) | Coverage matrix (#45): `check` (every public call has a row: a test `covers` it or `../coverage_gaps.json` gives its gap reason), `render` (picture `coverage.svg`, `coverage.md`, `coverage-calls.md`, `matrix.json`); the control center's Coverage and Timing tabs |
| [`graduation_report.py`](graduation_report.py) | Graduation report (#93): the graduation PR body in six sections, from the Staging PRs, their labelled runs and the before/after campaigns; refused (exit 2, reasons on stderr) when the gate of the change class (#13) is not met. `--class fix --staging-pr N --closes M --own L0-XXX --before DIR --after DIR`; `--facts FILE` works offline. The "In plain words" part stays hand-written |
| [`control_center.py`](control_center.py) | Writes `tests/out/control-center.html`: where the validation stands, one tab per stage |
| [`target_harness.py`](target_harness.py) | On-target tests: build and flash a `tests/firmware` env over the ST-Link (then `tools/restore_board_lines.py`; a failed library clone is retried once, then `flash_verdict()` gives `BLOCKED`, Core-staging#131), find a symbol, read and write RAM over SWD without halting, command/acknowledge protocol, result lines |
| [`openocd_dir.py`](openocd_dir.py) | The OpenOCD the harness runs: PlatformIO `tool-openocd` 3.1200.0, found by the version in its `package.json` (as `tool-openocd` or `tool-openocd@3.1200.0`); `SPOC_OPENOCD_DIR` overrides. With 3.1200.7 the first SWD write to a running CUT fails |
| [`target_preflight.sh`](target_preflight.sh) | What on-target tests need (PlatformIO, OpenOCD, ST-Link, USB access, MCUboot), one line each, with the fix; `--install` runs the fixes that need no sudo |
| [`rigol_mho.py`](rigol_mho.py) | Rigol MHO984 over Linux usbtmc (SPOC bench): setup, single acquisition, the scope's own measurements, screen waveforms. Standalone: `python3 tests/common/rigol_mho.py` prints `*IDN?` and CH1..CH4 measurements |
| [`spoc/`](spoc/) | SPOC bench host side: `boards.py` finds the CUT and MUX shell ports by their ThingSet root; `thingset.py`, `mux_controller.py` copied from SPOC_Software (`MuxController.route('ch1', 'PA8')`); `waveform.py` metrics; firmware pins `CUT_FW`, `MUX_FW` in `__init__.py` |
| [`cut_fault_record.py`](cut_fault_record.py) | Reads, and with `--clear` erases, the Safety API's latched fault record on the CUT (`TAMP_BKP0R`..`BKP9R`, which survive a reset and a reflash). `bench_restore.sh` clears it after each upload of Core-CUT |
| [`spoc_preflight.sh`](spoc_preflight.sh) | What the SPOC bench needs: both Spins, scope access, scope answering `*IDN?` |
| [`udev/`](udev/) | `99-rigol-usbtmc.rules`: MHO984 access without root (`sudo cp tests/common/udev/99-rigol-usbtmc.rules /etc/udev/rules.d/ && sudo udevadm control --reload`, then replug the scope) |

## check.h

A `tc::Criterion` collects observations and prints **one** result line when it goes out of scope. A failing observation does not stop the test, so every criterion gets a verdict.

```cpp
{
    tc::Criterion c("L0-ABC-02.a", "Leg 1 alone below and at its current limit");
    c.check("leg 2 off", !leg2_enabled);                    // boolean
    c.near("current ref", i_ref, 2.0, 1e-5);                // |measured - expected| <= tol
    c.range("duty", duty, 0.0, 0.95);                      // lo <= measured <= hi
}
tc::info("L0-ABC-03", "PLL lock time", t, "s");            // INFO: no limit stated
tc::blocked("L1-ABC-01", "IDLE on a healthy grid", "plant model missing");
return tc::finish();                                       // 1 if any criterion failed
```

Result line format, one per criterion:

```
@@<TAB>id<TAB>verdict<TAB>description<TAB>limit<TAB>measured
```

| Verdict | Produced by |
|---|---|
| `PASS` | `Criterion` with at least one observation and none failed |
| `FAIL` | `Criterion` with a failed observation, or with no observation at all |
| `INFO` | `tc::info` |
| `BLOCKED` | `tc::blocked` |

## make_record.py

```bash
python3 tests/common/make_record.py --out DIR --levels L0,L1 LOG [LOG ...]
```

Reads every `@@` line from the logs and, when the branch has one, the findings register of `docs/testing/test-procedure.md`, and writes `DIR/record.md`: front-matter (commits, toolchain, counts, verdict), setup table, verdict chart, the API coverage matrix (`coverage.md`, from `coverage.py render`, which `run_all.sh` runs first), the results with one section per catalogue tab (the tab's `plain` paragraph, the criteria count, the table with `BLOCKED` first, then `FAIL`, folded open when one failed or was blocked, and the tab's log files), on failure the follow-up reminder, and the calls by module last (`coverage-calls.md`). A `FAIL` on a criterion listed in an open finding is marked *known* with its issue, any other `FAIL` **new**; an open finding whose criteria all pass is listed under `findings_to_close`. Exit code 1 if any criterion is `FAIL` (known or new) or none was reported. Standard library only.

Application branches may set `SINGLE_PHASE_INVERTER_DIR` to the library checkout under test; the record then stamps its commit.

## CUT backup registers

The CUT's backup registers survive a reset and a reflash. They are shared as follows (ADR 0009, note of 2026-12-12):

| Registers | Owner | Use |
|---|---|---|
| `TAMP->BKP0R` to `BKP9R` | the Safety API | the latched fault record. No test firmware writes to them directly: use `safety.clearFault()` |
| `TAMP->BKP10R` to `BKP31R` | the test firmwares | state kept across their own resets (for example `tests/firmware/safety_api/`: boot count, results, pending case) |

A fault latched by one module stays in `BKP0R` to `BKP9R` for the modules after it. `bench_restore.sh` clears it before and after each campaign (`cut_fault_record.py --clear`); within a campaign, a firmware calls `safety.clearFault()` to start clean.
