# Tests

Board-agnostic tests of the OwnTech Core. Every test is defined once in [`catalogue.json`](catalogue.json); results come only from campaigns under `tests/out/`, and `tests/out/control-center.html` shows where the validation stands. Terms (campaign, gate, graduation…) are defined in the [glossary](../GLOSSARY.md).

Application-specific tests live on their application branches; this folder holds what every board shares.

## Setup

```bash
python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt   # once: the review page needs numpy and matplotlib
```

Without `.venv`, a campaign still writes `record.md` and the control center; only the review page is skipped.

## Run

```bash
tests/run_all.sh --l0            # every tests/l0/*/run.sh; on-target tests report BLOCKED
tests/run_all.sh --l0 --target   # also the on-target tests: REFLASHES the Spin on the ST-Link
tests/run_all.sh --l0 --target --supervised   # also the supervised rows (hand-held probes): prompts on the terminal
tests/run_all.sh --l0 --target --nightly      # also the nightly-tier modules (L0-NVS: reflashes, NVS writes)
tests/run_all.sh                 # L0, then tests/l1/run.sh when there is one
bash tests/common/target_preflight.sh   # what on-target tests need, and how to fix what is missing
bash tests/common/spoc_preflight.sh     # what the SPOC bench needs (CUT, MUX, MHO984)
bash tests/l0/spoc_cal/run.sh --run     # one SPOC test as a campaign of its own
```

Each campaign writes `tests/out/<date>_<sha>_<time>_<id>/` with one log per test script, `record.md` (verdicts), `report.html` (the review page) and updates `tests/out/control-center.html`. The runner exits 1 on any FAIL, or when no criterion was reported. A failed or blocked L0-CAL (bench calibration) also fails a campaign that asked for the bench, and stops it there: its data is not trustworthy. The record lists what was not run.

**On-target tests** build a test firmware from `tests/firmware/` and flash it through an ST-Link into the MCUboot slot of the Spin on the probe. They run after the other L0 tests. On the SPOC bench, put the CUT back on Core-CUT afterwards: `SPOC_CUT_DIR=<Core-CUT checkout> bash tests/common/bench_restore.sh`.

**On a pull request**: a maintainer runs the campaign on the SPOC bench through GitHub, with the label `spoc-run` or `gh workflow run spoc.yml`. See [`runner/`](runner/README.md). On-target runs take a host-wide bench lock ([`common/bench_lock.sh`](common/bench_lock.sh)): anything else that flashes or drives the bench must take it too.

## Layout

| Path | Content |
|---|---|
| [`run_all.sh`](run_all.sh) | Campaign runner: every `tests/l0/*/run.sh`, then record, review page, control center |
| [`common/`](common/README.md) | Check helper, record writer, review page, control center, catalogue checker, on-target harness and preflight |
| [`firmware/`](firmware/) | Test firmware environments ([`pio_tests.ini`](firmware/pio_tests.ini)) and their app folders, built with `OWNTECH_APP_DIR` |
| [`firmware/api_compile/`](firmware/api_compile/main.cpp) | Build tier: every public call, built (never run) in the none/twist/ownverter (+twist130 for ngnd/uart) configs by `tools/build_api_compile.sh` on GitHub ([`api-build.yml`](../.github/workflows/api-build.yml)); known failures in [`known_failures.txt`](firmware/api_compile/known_failures.txt). The same workflow checks that every call in `docs/*.md` exists (`tools/api_calls.py docs`), and that every Twist and Ownverter overlay declares every property the Shield API reads (`tools/overlay_completeness.py`: overlay structure, also the calibration change class's devicetree check; ticketed gaps in its `KNOWN` list) |
| [`firmware/partner/`](firmware/partner/main.cpp) | Core-Partner (ADR 0018, #169): the partner Spin's firmware, env `PARTNER`. Every header pin high-Z at boot and on `Partner/xRelease`; ThingSet groups Pin, Uart (USART3 on the RS485 pins) and Sync (pulses on PB1, edges on PB2/PB6). Host side: [`common/spoc/partner.py`](common/spoc/partner.py); `spoc.boards` finds it by its root `Partner`. No CAN yet |
| [`l0/framework_selftest/`](l0/framework_selftest/README.md) | L0-FWK: the framework checks itself, without hardware |
| [`l0/target_smoke/`](l0/target_smoke/README.md) | L0-TGT: build → flash → SWD read on a Spin through an ST-Link |
| [`l0/target_critical_task/`](l0/target_critical_task/README.md) | L0-CTK: `createCritical()` refuses periods its source cannot produce and runs accepted ones at their period (Core#174) |
| [`l0/target_critical_restart/`](l0/target_critical_restart/README.md) | L0-CTR: a critical task stopped, defined again and restarted runs at its new period, and the board keeps running (TIM6 and HRTIM) |
| [`l0/target_io/`](l0/target_io/README.md) | L0-IOM: the IO module of the API regression suite: `spin.gpio/led/dac/comp/timer/uart` at effect depth over SWD, GPIO/LED/DAC levels and the UART frame on the scope through the MUX, loopbacks supervised until #16 (Core-staging#40). Folds in L0-DAC (the analog bus DAC, Core#168) under its IDs |
| [`l0/target_data_dispatch/`](l0/target_data_dispatch/README.md) | L0-ADD: ADC data dispatch under a critical task, on the chip (Core#161, #162, #173, #175) |
| [`l0/target_timing/`](l0/target_timing/README.md) | L0-TIM: cycles per call of the Core API hot-path calls and critical-task timing, on the chip; reference run on `main` and `pre-zephyr-4.4` (Core-staging#37) |
| [`l0/target_data_pins/`](l0/target_data_pins/README.md) | L0-PAD: DataAPI pin-to-ADC resolution on every Spin pin, on the chip (Core-staging#50) |
| [`l0/target_pwm/`](l0/target_pwm/README.md) | L0-PWM: the PWM module of the API regression suite: every `spin.pwm` call at effect depth over SWD, outputs/frequency/phase/convention on the scope through the MUX, latency to effect, Core#167 low duty (Core-staging#38). The pattern later modules copy |
| [`l0/target_metadata_nvs/`](l0/target_metadata_nvs/README.md) | L0-NVS: the MetaData / NVS module of the API regression suite: the 15 `spin.metaData` calls and the NVS store/retrieve paths across ST-Link resets and reflashes; backs the CUT's NVS up and writes it back (Core-staging#42). Nightly tier (`--nightly`) |
| [`l0/target_task_data/`](l0/target_task_data/README.md) | L0-TKD: the Task and Data module of the API regression suite: every `task` and `spin.data` call at effect depth on the chip; folds in L0-CTK, L0-ADD, L0-PAD and L0-TIM (Core-staging#39) |
| [`l0/target_shield/`](l0/target_shield/README.md) | L0-SHD: the Shield module of the API regression suite, tracer bullet with Twist 1.4.2: legs (driver pin, HRTIM outputs, overlay frequency on the direct probes), every sensor's conversion with the overlay's own parameters, NGND; expected values from the compiled devicetree; checks the chain, not the values (Core-staging#106) |
| [`l0/target_hrtim_reinit/`](l0/target_hrtim_reinit/README.md) | L0-HRI: an up-down HRTIM unit initialised again keeps its period and switching frequency (Core#172) |
| [`l0/target_interdep/`](l0/target_interdep/README.md) | L0-IDP: first L0 interdependency test: `spin.pwm.setFrequency()` while a critical task with data dispatch runs, task period and conversions per run before and after, on the chip; characterization of today's behaviour for #101 (Core-staging#100) |
| `l0/safety_allocation/` | L0-ALC: the Safety API's protection allocation on synthetic boards, and every shield devicetree builds in strict mode with its committed protection table (ADR 0009), no hardware |
| [`l0/safety_api/`](l0/safety_api/README.md) | L0-API: the one Safety API: development-only calls do not compile in production (no hardware); safe states, tighten-only thresholds, NVS thresholds, the software check and development mode on the CUT |
| `l0/safety_supervision/` | L0-SUP, L0-STK: CPU supervision (fatal-error handler, watchdog, system fault, stack guard) on a bare Spin, per-PR |
| `l0/safety_comparator/` | L0-CMP, L0-AWD, L0-SST: comparator and ADC-watchdog paths armed, self-tested and locked; start-up self-tests; per-PR |
| `l0/safety_inverted/` | L0-INV: a sensor whose counts fall as the value rises (#43), per-PR |
| `l0/spoc_trip/` | L0-TRP: every limit, bound and path of the manifest trips at its threshold on the SPOC bench; Twist per-PR, Ownverter, inverted and NVS calibration nightly |
| `l0/safety_timing/` | L0-TOV: the Safety API's cost per control period and jitter against Core main, nightly |
| `l0/spoc_dead/` | L0-CPU: the protection with the CPU dead (lockup, halted CPU), nightly |
| `l0/spoc_edge/` | L0-EDG: edge cases of the hardware trips (glitch filter, both bounds), nightly |
| `l0/spoc_latency/` | L0-LAT: trip latency and dead time on the direct probes, nightly |
| `l0/spoc_adc/` | L0-ADC: ADC offset and sample instant of the CUT, nightly |
| [`l0/spoc_cal/`](l0/spoc_cal/README.md) | L0-CAL: SPOC bench calibration (trim, cable check, gain and skew record) on the SPOC bench with the MHO984 |
| [`runner/`](runner/README.md) | The self-hosted runner that runs campaigns on the SPOC bench for pull requests: setup, hook, udev rules |
| [`catalogue.json`](catalogue.json) | Every test, defined once |
| [`coverage_gaps.json`](coverage_gaps.json) | Coverage matrix: the gap reason and target tier of each public call no test covers yet (second Spin, Safety pending graduation, module not built yet, unwrapped driver call, …); `drivers` lists the public C driver calls no test covers |
| [`requirements.txt`](requirements.txt) | Python packages of the review page |
| `out/` | Campaigns and `control-center.html` (git-ignored) |

## Coverage matrix

The matrix of the API regression suite (#35, #45) is generated, never written by hand: every public call (`tools/api_calls.py list`, the build tier's inventory) against the tiers whose tests cover it (`covers`, `tier`, `target_tier` in `catalogue.json`), with the newest campaign result of each test, the baseline (`pre-zephyr-4.4`) verdicts, and the timing marks (`l0/target_timing/reference.json`). A call no test covers is a gap, with its reason in [`coverage_gaps.json`](coverage_gaps.json). Only a test with status `implemented` or `partial` covers its calls: a `blocked` or `planned` row (e.g. L0-COM-30, CAN needs a second Spin) documents a gap and is shown next to it, but the call still needs its gap entry. `covers` may also name a C driver call declared in a `public_api` header (`nvs_storage_store_data` or `nvs_storage.h:nvs_storage_store_data`); it is drawn under *public driver calls*.

```bash
python3 tests/common/coverage.py check     # exit 1 if a public call has no matrix row (CI: .github/workflows/coverage.yml)
python3 tests/common/coverage.py render    # tests/out/coverage/{coverage.svg,coverage.md,matrix.json}
python3 tests/common/coverage.py render --campaigns <other>/tests/out --write /tmp/cov   # from another checkout's campaigns (read only)
```

Every campaign also writes `coverage.svg`, `coverage.md` and `coverage-calls.md` into its folder; `record.md`, which the SPOC job summary shows, puts the matrix before the results and the calls by module at the end, and the control center has an **API coverage** card, a **Coverage** tab (latest campaign of each tier, the picture, calls by module with their gap reasons) and the cost-per-call table in the **Timing** tab.

**Coverage rule**: a PR that adds or changes a public call adds its test (`covers`) or its gap entry. Once a test covers a call, remove its gap entry (the check warns).

## Adding a test

1. Add it to `catalogue.json` (tab, level, title, criterion, conditions, source, status; for an API test also `covers`, `tier`, `target_tier`, `depth`) and run `python3 tests/common/catalogue.py` and `python3 tests/common/coverage.py check`. IDs look like `L0-ABC-01`.
2. Write it in `tests/l0/<name>/` with a `run.sh` and a `README.md`; add its object code to `object_code()` in `run_all.sh`. If it reflashes the CUT, put a `## @flashes-cut` line in its `run.sh` header: the runner runs it after the SPOC tests. Each criterion prints one result line: `@@<TAB>ID<TAB>PASS|FAIL|INFO|BLOCKED<TAB>what<TAB>expected<TAB>measured`.
3. **A test firmware and the Safety API.** A firmware in `tests/firmware/` that does not test the Safety API, and enables a PWM output on the bare CUT, sets `safety-mode = "development"` in its `app.overlay` and calls `safety_disarm()` first in `main()`, before `task.startCritical()`. Otherwise the Safety API refuses to arm (with no power stage the sensors do not read zero) and refuses every output. Example: `tests/firmware/shield/` (ADR 0017).
4. **Results reach the control center only from a campaign under `tests/out/`**: `run_all.sh`, or a `run.sh` that writes a campaign of its own. Never report results into a scratch folder.
5. **Done means visible**: run it through a campaign, open `tests/out/control-center.html`, check the test shows its newest result and its link opens the review page.
