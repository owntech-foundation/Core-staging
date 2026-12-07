# L2 infrastructures: Core2 micro-verter versus powerTestBench

Research for [Core-staging#102](https://github.com/owntech-foundation/Core-staging/issues/102). Date: 2026-12-07.

All facts come from the code and documents of the two repositories, read only. Sources are given as `repo@commit:path`:

- **Core2**: branch `apf_quadrature` @ `4dd95e9d` (the L2 bench app is there and on `research/island-waveforms`, and on no other branch); branch `safety-hw` @ `f3a51f1c` (ADR 0009, written after the L2 incident).
- **powerTestBench**: branch `new_gui` @ `2426b61` (same as `OTF/new_gui`).
- **Core-staging**: `main` @ `b2f580dd`.

**Unverified** marks a claim not confirmed in those sources. Words in *italics* are this note's own terms.

## Short answer

The two infrastructures have almost no code in common, and they test different things.

- **Core2's L2** is a *supervised bench session* of one application (the uSolarVerter grid-following inverter, 400 V bus, mains through a bulb). A person follows a written sheet. A local web app sends the firmware's menu keys, captures the Tektronix MSO54, and asks the person for the checks no instrument makes. **It already uses Core-staging's framework**: catalogue rows `L2-INV-*`, `@@` lines, a campaign folder under `tests/out/`, the *bench* kind of the review page. But it is not automated: no source, load or meter is under program control, and the firmware is flashed by hand.
- **powerTestBench** is an *automated factory test* of low-voltage boards (Twist, Ownverter: PSU 12–60 V, load up to 6 A). It drives the PSU, the active load, four DMMs and a temperature probe. It flashes a fixed DUT image over USB (mcumgr). It judges each module with hard-coded thresholds and uploads a CSV report to the OwnTech production server under the board's serial number. Its process is automated, but a person is still needed: QR scan, key swaps during Ownverter calibration, a "continue?" prompt after a failure.

**The overlap is small but important.** Both talk to the board over its USB serial port. Both control the power stage through a firmware that the bench owns. powerTestBench's DUT firmware (`tools/firmware/twt`, `owt`) is the nearest thing to a **fixed L2 test application**, and a Core L2 test needs one: rebuild it on the Core build under test, and the bench checks Core instead of the board. This was already done by hand once: the Ownverter calibration of 2026-12-07 used `~/code/Core4` (Zephyr 4.4.2) with the OWT sources and `core.patch` in its working tree.

**Gaps against Core-staging's framework.** powerTestBench has none of the framework's contracts: no catalogue IDs, no `@@` lines, no campaign record, no build from a commit under test, no bench lock, and its verdicts are booleans with no INFO or BLOCKED. Core2's L2 has the contracts but no automation and no unattended safety. Neither infrastructure has a protection that works without the processor: the Core2 incident showed this matters (see §1.7).

Four convergence options are given in §5. No decision is made here.

## 1. Core2 L2 (micro-verter campaigns)

### 1.1 What it is

Level L2 is defined as "the flashed firmware on the board", with "serial menu commands, bench sources" as its inputs and "the real converter on the bench" as its plant. It is recorded as a campaign by the bench app `tests/l2/app.py` (Core2@4dd95e9d:`docs/testing/test-procedure.md` §2). The app "walks the tester through that sheet on a local web page", and "`tests/run_all.sh` does not run L2: a bench session is run by hand, step by step" (Core2@4dd95e9d:`tests/l2/README.md`).

What it tests is the **uSolarVerter inverter application** (relay sequence, PLL, current loop, feedforward, dead time). It does not test Core's API. Core2's own tests README says: "Application-specific tests (for example the uSolarVerter's L0/L1/L2 suites) live on their application branches" (Core2@f3a51f1c:`tests/README.md`). The earlier research [test-framework-scope](https://github.com/owntech-foundation/Core-staging/blob/research/test-framework-scope/research/test-framework-scope.md) §3.2 came to the same conclusion.

The other micro-verter work, the boost (`~/code/core-micro-verter-boost` @ `43e249e`), has no test infrastructure. Its bench evidence is three Tektronix screenshots with a README (Core2@4dd95e9d:`docs/testing/bench/2026-11-06_andres-boost/README.md`).

### 1.2 Instruments and drivers

| Instrument | Control | Driver |
|---|---|---|
| Tektronix MSO54 (4 channels: differential probes on both sides of the relay, current probe, relay command) | Automated: measurements created per session, statistics, single shot, screenshots, waveforms | `tests/common/scope.py`, pyvisa + pyvisa-py over USB, udev rule `99-tektronix-mso54.rules` |
| Board (Spin + uSolarVerter 0.9.0) | Menu keys and telemetry over USB CDC, `/dev/serial/by-id/*SPIN*`, 115200 baud | `tests/l2/console.py` (pyserial) |
| 400 V DC source | **Manual**: voltage and current limit set by hand (sheet pre-check L2-INV-10.c) | none |
| Mains through a 100 W incandescent bulb, breaker | **Manual** | none |
| Ohmmeter, 5 V / 1 kΩ contact circuit | Manual | none |

Sources: Core2@4dd95e9d:`tests/l2/README.md` (Requirements, Run a session), `tests/l2/criteria.json` (`default_channels`), `docs/testing/bench/inverter-session.md` (Bench setup).

### 1.3 Test structure

- `tests/catalogue.json` holds one row per test (`L2-INV-00` … `L2-INV-13`, `level: "L2"`, `hardware: "bench"`, `source` the bench sheet). It gives the title, criterion and conditions.
- `tests/l2/criteria.json` holds how each row is judged: capture points, menu keys, and criteria with parts. Each part is `value` (an expression over the scope's own measurements with `lo`/`hi`, e.g. `100*(RMS(V_inv)-RMS(V_grid))/RMS(V_grid)`), `telemetry` (conditions on the console over the step window: `all`, `holds`, `reaches`, `console_lacks`, `after_key`/`before_key`) or `operator` (`true` for a pass/fail answer, `"info"` for text). All parts of a criterion must pass.
- The bench sheet `docs/testing/bench/inverter-session.md` gives the procedure, the wiring and the limits. The limits are "copied unchanged from the bench sheet".
- The session engine (`tests/l2/session.py`) and its two front ends, the web page (`app.py`, `web/index.html`, 127.0.0.1:8765) and a CLI for agents (`bench.py status|capture|check|step`).

12 L2 rows exist: 3 are `implemented` (INV-09, -11, -12), 9 are `planned`. INV-05 and -06 were retired by ADR 0007 (Core2@4dd95e9d:`tests/catalogue.json`).

### 1.4 Firmware under test: build and flash

The person builds and flashes it **by hand**: "Build and flash with `pio run -e USB -t upload`", from the branch the sheet names (Core2@4dd95e9d:`docs/testing/bench/inverter-session.md`, Firmware line). The app does not build or flash. "The firmware does not print its version yet, so the session records the repository HEAD unless the tester sets the firmware in Setup" (`tests/l2/README.md`, Note). Live tuning goes through menu keys (`+ - > <` gains, `w s` dead time, `[ ]` ADC instant), and the session records the firmware settings with every capture.

### 1.5 Pass criteria and verdicts

Verdicts are PASS, FAIL, INFO and BLOCKED, per criterion `.a`, `.b`, …. A criterion is BLOCKED when its capture point is missing, a measurement has no value, the step was never started, no telemetry fell in the window, or an operator answer is missing. With several points, `agg` (`max`, `min`, `maxabs`) judges the worst (Core2@4dd95e9d:`tests/l2/README.md`, How a criterion is judged). Many criteria are operator checks: for example L2-INV-02.b "transient settled within 100 ms", read by the person on the capture.

### 1.6 Record and report

The campaign folder is `tests/out/<date>_<sha>_<time>_bench/`. It holds `bench_session.json` (operator, firmware, channel map), `console.txt` (every console line and key, time-stamped), `firmware_scope/` dumps, and one folder per test: `bench_manifest.json` (step window, captures, pinned evidence, answers, notes), `captures/<time>_<point>/` (screen.png, capture.json, summary.md, waveforms.npz), and `l2_<obj><nn>.log` with **`@@` result lines** written by `Session.write_log`. Then come `record.md`, `report.html` and the control center, rewritten after every change (Core2@4dd95e9d:`tests/l2/README.md` Files; `tests/l2/session.py:493-499`). A `--dry-run` session is a reference and never a test result.

### 1.7 Platform and safety

- **Platform: Linux**: udev rules, `/dev/serial/by-id`, `.venv`.
- **Safety is in the person and in software.** The sheet says: differential probes only; stop with `x`; emergency means DC source off and mains breaker open; the bulb limits a fault current; the firmware trips at 3 A AC, and the grid observer trips outside 207–253 V / 47.5–52.5 Hz (Core2@4dd95e9d:`docs/testing/bench/inverter-session.md` §Safety). The app asks for confirmation before keys that close the relay or inject current (`criteria.json` `confirm`).
- **Incident, 2026-11-13 (L2-INV-13).** A bridge leg of the uSolarVerter was destroyed. The console fell silent at a firmware scope dump. The cause was later reproduced on a bare Spin as a stack overflow that halts Zephyr, while the HRTIM goes on switching at its last duty. "Every protection was software … All of them stopped together with the CPU" (Core2@f3a51f1c:`docs/adr/0009-safety-api-hardware-protection.md`, The incident; operator account in Core2@4dd95e9d:`docs/testing/worklog.md`, 2026-11-13 Incident).
- ADR 0009 plans **L2 safety tests "criteria generated for the existing bench app"**: software path disabled, CPU-dead variant, random fault phase, re-clears, single faults, output shorts, overload, backfeed. They start "at 50 V behind the series bulb" and "L2 runs per board as its bench file is written". The Core2 safety map shows "#25 L2 powered tests" as out of scope (Core2@f3a51f1c:`docs/adr/0009…md` L2 bullet; `docs/safety/map.md:20`).

### 1.8 Maturity

The bench app was written in one day: 8 commits, all on 2026-11-13 (`git log apf_quadrature -- tests/l2`). It was used for real sessions on 2026-11-13 (INV-09, -11, -12 results in the catalogue). It has no self-tests apart from the dry-run session. It is bound to one board and one scope model: the channel map, keys and telemetry fields are the uSolarVerter's.

## 2. powerTestBench factory test

### 2.1 What it is

It is a production test of **a board with fixed firmware**. A person scans the board's QR code. The bench resolves the product version from the OwnTech production API, flashes the DUT test image, runs the enabled modules in order, and uploads the report (powerTestBench@2426b61:`doc/04-test-procedures.md`, Execution order; `doc/02-test-modules-target.md`).

### 2.2 Instruments and drivers

| Instrument | Transport | Registry module |
|---|---|---|
| EA-PSI 9750-06 PSU (high side) | VISA | `bench_instruments/instruments/eapsi9750_psu` |
| ITECH IT8512B active load (low side) | serial, BK8500 protocol, probed by model prefix | `it8512b_load` |
| 4 × Keithley 2000 DMM (VHigh, VLow, IHigh and ILow across 10 mΩ shunts) | GPIB (Agilent 82357A, Linux-GPIB) through VISA | `keithley2000_dmm` (multiplicity multiple) |
| Temperature probe | serial | `temperature_probe` |
| DUT, master/cooldown-fan board | USB serial | `configured_serial` (multiple) |
| Camera (QR) | OpenCV | used by the `read_qr` module, not a registry entry |

Each instrument module has a `manifest.json` (`id`, `module`, `multiplicity`, `transport`, optional `probe`) and implements `BenchInstrumentModule.create(config, context)` (`bench_instruments/base.py`, `registry.py`). `FactoryTest.instrument_plan()` maps aliases (VLow, …) to instances (`Libraries/factory_test.py:554`). The "ST-Link" in the ticket is only the legacy name of the DUT's virtual COM port (`Libraries/FrontBackNoJsonSave.py:87-91`). Nothing flashes or debugs over SWD.

### 2.3 Test structure

- Each test is a folder `bench_tests/tests/<id>/` with `manifest.json` (`id`, `label`, `module`, `requirements` such as `dmm`, `power_supply`, `active_load`, `dut_serial`, `dut_programming`, `api_auth`, `camera`, optional `supported_products` by shield type and version, `default_status` RUN/SKIP, `order`, `kwargs`) and `module.py` (`bench_tests/tests/*/manifest.json`).
- `BenchTestModule.run(context)` is the contract (`bench_tests/base.py`). Most modules are thin `FactoryMethodTest` wrappers that call a method of the 3353-line `FactoryTest` class (`bench_tests/support.py`; `Libraries/factory_test.py`). The modular target in `doc/02` (capabilities, `validate()`, structured `TestResult`, server-defined plans) is **not yet built**: `TestContext` only carries `factory_test` and a serial number.
- `TestRegistry` loads the manifests, builds the default plan, filters by product (`compatible_plan`) and orders the execution (`bench_tests/registry.py`).
- Modules: program_DUT, feeder, communication (with the master over CAN/sync), hall_sin_cos (Ownverter), driver_switch, open_circuit, temperature, capacitor (Twist), calibration (writes NVS), efficiency (SKIP, "incomplete"), inductor_experiment (opt-in), and the API steps read_qr, get/refresh/upload report, test number, manual SN.

### 2.4 Firmware under test: build and flash

- The bench flashes a **prebuilt image** from `bins/`, chosen by shield type: `DUT_bin_TWIST_1_4_1_SPIN_1_2_0_V3.bin`, `DUT_bin_OWNVERTER_1_1_0_SPIN_1_2_0_V3.bin`, or `DUT_bin_ayoub_v0.3.bin` for unknown shields (`Libraries/factory_test.py:320-329`).
- Flashing goes over USB through MCUboot with **mcumgr** (`image list` to compare the hash, `image upload`, `reset`). The board is found again after re-enumeration by its USB identity (`Libraries/prog_utils.py`: `mcumgr_command`, `check_hash_bootloader`, `flash_prog_procedure`, `wait_for_same_board`). If the hash matches, the flash is skipped unless `force_flash`. The manifest sets `force_flash: true`.
- The images were rebuilt bit for bit on 2026-12-07 from `tools/firmware/{twt,owt}`: the app `src/`, a `platformio.ini` pinning `comm_protocol` to `c829b9c`, and a `core.patch`, on **a clean Core at `69458e54`** (before v1.0.0) (`tools/firmware/README.md`; commit `2426b61`). The patch renames `reference_value` in CAN communication, changes `getStartStopState()`'s type and the sync-slave pin, and sets the USB PID in `prj.conf`. FOLLOW_UP.md lists real Core bugs among them: the sync slave on PB2 for every shield, and `getStartStopState()` returning `float32_t` (`tools/firmware/FOLLOW_UP.md` item 9).
- The stale `bin_hash` values in `factory_test.py:321,326` belong to the V1 images. As a result, a board still on V1 is reported as "already in flash" (FOLLOW_UP item 5). The `force_flash: true` default covers this in practice. **Unverified**: whether every run path uses that default.
- The DUT image drives the power stage with `shield.power.initBuck/start/stop/setDutyCycle`, `shield.sensors.*`, `task.createCritical/createBackground` and `communication.can/sync/analog`, through the text protocol of `comm_protocol` (IDLE, POWER_OFF, POWER_ON, CALIBRATE, …) (`tools/firmware/twt/src/main.cpp`).

### 2.5 Pass criteria

The thresholds are hard-coded per module. `doc/04-test-procedures.md` (§Reading results) lists them:

| Check | Threshold | Fails the module? |
|---|---|---|
| Feeder | every current within reference ±20 % | yes |
| Communication | four firmware flags true | yes |
| Hall/sin/cos | parsed values sum to 2 | not reliably (string/bool mismatch) |
| Driver switch | VLow > 9 V | yes (stale flags on reuse) |
| Open circuit | R² > 0.99 and every VLow within ±20 % | yes |
| Temperature | 10–50 °C | yes |
| Capacitor | VC_OFF > VC_ON | no, recorded only |
| Calibration | R² > 0.9 on the selected channels and NVS acknowledged | yes |
| Efficiency | none | incomplete |
| PSU OCP | status bit 1 | stops the whole run |

Some verdicts come from the DUT firmware itself (`get_test_results_DUT`, `factory_test.py:2255`). Verdicts are booleans in `test_flags[shield]`, and the final verdict is "TEST PASSED" or "TEST KO" (`Libraries/test_finished.py:112`).

### 2.6 Record and report

`Libraries/Results/factoryTests_<SN>_<timestamp>.csv` holds named blocks. The delimiters are mixed: tab-separated for most tests, comma-separated for calibration and efficiency (doc/04). Next to it are `.instruments.log` (every instrument call, its value and timing), SVG/PNG plots for feeder, open circuit and calibration with an asset manifest, and the report upload to the production server through `owntechproductionsdk` (git submodule, SSH access), keyed by board serial. The report records the bin name and the flash result, not a source commit.

### 2.7 Platform and safety

- **Platform.** The top README says "developped to run under windows 10". The `new_gui` branch is installed and checked on **Debian 13** (`INSTALLATION.md`: Linux-GPIB build, udev, `start_bench.sh` refreshes the `dialout`/`gpib` groups). `prog_utils.mcumgr_command` handles both OSes (`mcumgr.exe` when `os.name == "nt"`).
- **Safety is in software, on the instruments.** Before each module the bench checks the PSU alarm (`STAT:QUES:COND?`) and polls it every 1 s. On OCP, or after 3 failed polls, it latches an abort, turns the PSU output off, disables the load input, interrupts the waits, marks the module failed and the rest stopped, and does not offer to continue. A GUI emergency stop (hold to trigger) calls `all_off()` and `reset_remote_devices()`. The final cleanup puts the DUT and master in IDLE. The PSU alarm must be acknowledged by hand (doc/04 §Safety monitoring and shutdown; `factory_test.py:494-553, 1151-1186`).
- The operating envelope is low voltage: calibration sweeps 12–60 V and 1–6 A at a 20 V / 6 A PSU setting (doc/04 §Calibration). **Unverified**: any hardware interlock (e-stop wiring, enclosure) beyond the GUI button.
- Not every step is unattended: the QR scan, "Please swap keys for {INNER/OUTER} voltage" during Ownverter calibration (`factory_test.py:2588`), and `ask_continue_after_failure`.

### 2.8 Maturity

The bench is in production use. It has 59 commits from 2026-06-26 to 2026-12-07, 36 host-side `test_*.py` files with 205 test functions (32 use mocks), and a `mock_bench.py` / `--mock` GUI mode that needs no instruments. doc/04 lists known gaps: the Hall flag mismatch, the capacitor test that never fails, efficiency incomplete, stale hashes.

## 3. Side by side

| | Core2 L2 (micro-verter) | powerTestBench | Core-staging framework (L0 today) |
|---|---|---|---|
| Under test | an application on one board | a board with fixed firmware | the Core build under test |
| Operator | at every step | QR, key swaps, continue prompt | none (per-PR, nightly) or prompts (supervised) |
| Instruments | MSO54 automated; source, mains, meters manual | PSU, load, 4 DMMs, temperature probe, all automated | MHO984, MUX Spin, ST-Link |
| Instrument layer | `scope.py` (one model) | registry plus manifests (5 types) | `rigol_mho.py`, `spoc/` |
| Test definition | catalogue row + `criteria.json` + sheet | `manifest.json` + `FactoryTest` method | catalogue row + `tests/l0/<name>/run.sh` |
| Build and flash | by hand, `pio run -e USB -t upload` | prebuilt bin, mcumgr over USB | `tests/firmware/` env, OpenOCD over ST-Link |
| Verdicts | PASS/FAIL/INFO/BLOCKED per criterion | booleans per module | PASS/FAIL/INFO/BLOCKED per criterion |
| Record | `tests/out/` campaign, `@@` lines, record.md, report.html | CSV + instrument log + plots, production API | `tests/out/` campaign, `@@` lines, record.md, report.html, control center |
| Commit traced | repo HEAD (or typed) | bin name only | sha7[-dirty] in the folder name |
| Platform | Linux | Debian 13 (README still says Windows) | Linux |
| Unattended safety | none (person, bulb, software trip) | PSU OCP poll, outputs off, GUI e-stop | n/a (no power) |
| Maturity | 1 day, 3 tests run | in production, 205 host tests, mock mode | per-PR runner, gate |

## 4. Overlap

1. **Board link.** Both drive the board over its USB CDC port with a firmware-side text protocol: menu keys and telemetry lines (Core2) or `comm_protocol` commands (powerTestBench). Neither uses SWD for the test itself.
2. **The firmware owns the power stage, the bench owns the sources.** In both, a bench-specific firmware app sets the operating point, and the host judges with external instruments and firmware telemetry. Core2's L2 also compares instrument readings against firmware readings, as the calibration does (e.g. L2-INV-13: the firmware IAC against the DC ammeter).
3. **Per-test declarative description.** Core2's `criteria.json` (points, keys, criteria) and powerTestBench's `manifest.json` (requirements, products, order) do the same job: they keep the test's data out of the engine. They describe different halves: Core2 how to judge, powerTestBench what the test needs.
4. **Verdict categories partly match.** Core2 has BLOCKED for missing data. powerTestBench's `requirements` and `supported_products` produce a SKIP, which is the nearest equivalent to BLOCKED or "not applicable".
5. **Linux host.** Both run on Linux today, as does the SPOC runner.
6. **Real Core bugs found on the way.** powerTestBench's `core.patch` holds two Core bugs (sync slave pin, `getStartStopState` type), and the Core2 incident led to ADR 0009. Both are already L2 evidence feeding Core.

No code is shared: no common driver, protocol or result format.

## 5. Gaps against Core-staging's framework

Core-staging's framework already reserves L2. `catalogue.py` accepts `L2-ABC-NN` IDs and the four tiers, `control_center.py:291` has an "L2 · on the board (bench)" row, and `review_report.py` still holds Core2's *bench* renderer, which imports `tests/l2/console.py`, a file that does not exist on Core-staging (`tests/common/review_report.py:16-19, 499`). `run_all.sh` only knows `--l0` and `--l1`. The coverage matrix has a `power-stage` gap reason, "supervised only (#35)" (`tests/coverage_gaps.json:8`).

For each contract of the framework:

| Contract | Core2 L2 | powerTestBench | What is missing for an automated Core L2 test |
|---|---|---|---|
| **Catalogue row** (`L2-XXX-NN`, criterion, conditions, `tier`, `covers`) | yes (`L2-INV-*`), but no `tier` or `covers`: an application, not API calls | no | Rows with `covers` (e.g. `shield.power.setDutyCycle`, `shield.sensors.getLatestValue`, calibration and NVS calls) so the coverage matrix can close the `power-stage` gaps |
| **`run.sh`** under `tests/<level>/<name>/`, run by `run_all.sh` | no: run by hand through the app | no: GUI or CLI with interactive plan prompts | A non-interactive entry point; `run_all.sh --l2` |
| **`@@` lines** (`@@\tID\tVERDICT\twhat\texpected\tmeasured`) | yes (`session.write_log`) | no: booleans, CSV rows, "TEST PASSED/KO" | An adapter from module results to criterion lines with expected and measured values; INFO and BLOCKED where today it gives SKIP or a silent pass (Hall, capacitor) |
| **Campaign record** (`tests/out/<date>_<sha>_<time>_<id>/`, record.md, report.html, control center) | yes (bench kind) | no: `Libraries/Results/` CSV and production API upload | The campaign written in the Core checkout; **no upload to the production database** (a Core test is not a board's factory record, and would mix with real serials) |
| **Firmware under test from the commit** | no (by hand; HEAD or typed) | no (prebuilt bin; source at Core `69458e54` + `core.patch`) | Build the fixed bench app (`tools/firmware/twt`/`owt`) on the Core commit under test, with `OWNTECH_APP_DIR` as `tests/firmware/` does; no `core.patch` (FOLLOW_UP item 9); `comm_protocol` pinned or vendored |
| **Flash path** | USB (pio) | USB (mcumgr) | The framework flashes over the ST-Link (OpenOCD) today; L2 needs either path, plus a firmware identity check (MCUboot image hash, which powerTestBench already reads) |
| **Tier** | supervised by nature | in production with a person; most modules could run with none | Unattended per-PR or nightly needs the written safety criteria of map #1 ("current-limited supply, hardware trip, watchdog power-off"); until then `supervised` |
| **Bench lock** (`common/bench_lock.sh`) | no | no | Shared lock if the L2 bench and SPOC share a host |
| **Known-good board and its identity** | one uSolarVerter (damaged in the incident) | the board is the DUT | A *reference board* per shield, with its serial and calibration recorded in the bench snapshot; a board fault must read as BLOCKED, not as a Core FAIL (as L0-CAL does for the SPOC bench) |
| **Bench self-check** (L0-CAL equivalent) | dry run only | `validate_bench_equipment`, OCP check before each module | A bench-calibration criterion that stops the campaign when the instruments or the reference board are not fit |
| **Safety independent of the processor** | none (the incident) | instrument-side OCP poll from the host, 1 s | Hardware trip on the power stage (ADR 0009, Safety API not yet on Core) and a host-independent supply limit |

## 6. Candidate convergence options

These are options, not recommendations. The decision is Luiz's.

### A. powerTestBench stays the engine; a Core adapter wraps it

Core-staging gets `tests/l2/<name>/run.sh`. It builds the TWT/OWT bench app on the commit under test, calls powerTestBench headless with a fixed plan (no QR, no API, report upload off, manual serial = reference board), and turns its results and CSV into `@@` lines in a campaign folder.

- For: it reuses a production-proven instrument layer and safety monitor, and most of the factory modules (feeder, open circuit, driver switch, calibration) already exercise `shield.power` and `shield.sensors`. Little new code in Core-staging.
- Against: powerTestBench's verdicts are booleans buried in `FactoryTest`. The adapter would parse CSV blocks with mixed delimiters, or patch powerTestBench to emit structured results. It needs a headless mode without prompts: today calibration has key swaps and failures ask to continue. Two repos must stay in step, with a cross-repo version pin. The factory limits (±20 %, R² > 0.9) were set to screen boards. A firmware regression may pass inside them.

### B. Shared instrument layer, Core-owned tests

Extract powerTestBench's `bench_instruments` (registry, manifests, PSU/load/DMM drivers) and its OCP monitor into a package both repos use. Write Core L2 tests in Core-staging the way L0 tests are written (catalogue row, `run.sh`, `@@` lines), with limits chosen for firmware regressions.

- For: Core owns its criteria, tiers and `covers`. The instrument drivers and the safety stop are written once. It fits the framework without an adapter. Core2's `criteria.json` ideas (value expressions, telemetry conditions, BLOCKED on missing data) can be reused for automated judging without the operator part.
- Against: an extraction and packaging job in powerTestBench, which is in production and whose refactor target (doc/02, doc/03) is not built yet. New test code: little of the factory modules moves as-is. The bench app firmware is still needed (same build question as A).

### C. Core2's bench app grows automation and becomes the L2 engine

Bring `tests/l2/` (session engine, criteria.json, bench renderer) into Core-staging, as the review page already expects. Add instrument backends for the PSU, load and DMMs (from powerTestBench's drivers), and turn operator parts into instrument or telemetry parts where possible.

- For: it already speaks the framework's contracts (`@@`, campaign, review page, catalogue). Its `value`/`telemetry` criterion model is richer than powerTestBench's booleans. The review-page code is already on Core-staging.
- Against: it was built around a person and one application (uSolarVerter keys, Tektronix, mains). The parts that make it valuable (operator answers, live keys, plots) are the ones an automated test does not need. It has never run unattended and is one day old. Its only board was damaged in the incident. Its safety story is the weakest of the two.

### D. Two lanes, joined only at the record

Leave both infrastructures where they are. powerTestBench (on Core4-style rebuilds) produces L2 *evidence* for Core changes that need it, such as the Zephyr bump and calibration changes. Core2-style sessions stay for application work. Core-staging only defines a small import: a script that turns a powerTestBench run, or a bench session, into a campaign folder with `@@` lines and a catalogue row at the `supervised` tier, so that graduation reports can link to it.

- For: the least work. It matches what is happening now (Core-staging#97: "Luiz adds the L2 evidence … with Core4/powerTestBench"). It needs no decision on unattended safety yet.
- Against: L2 stays manual and outside the gate. The firmware build stays ad hoc (Core4's working-tree patch). Coverage gaps stay open. It postpones convergence rather than achieving it.

**Common to every option.** (1) A fixed L2 bench application that builds on current Core without `core.patch`: fix the two Core bugs upstream, rename in `comm_protocol`, move the USB PID to `app.conf` (FOLLOW_UP item 9). (2) Reference boards per shield. (3) Written unattended-power criteria, before any per-PR or nightly L2 tier.

## 7. Open questions for Luiz

1. **What is the L2 firmware?** Is it powerTestBench's TWT/OWT DUT app, rebuilt on the Core under test (protocol `comm_protocol`)? Or a new Core-owned bench app in `tests/firmware/`, like the L0 test firmwares? The first reuses the factory host code. The second keeps Core free of the `comm_protocol` dependency.
2. **Which boards are reference boards** (Twist 1.4.x, Ownverter 1.1.x), who keeps them, and how is a reference board declared unfit (an L0-CAL-like criterion)?
3. **Does the L2 bench share a host with SPOC** (bench lock, runner), or does it get its own Debian host where powerTestBench already runs?
4. **The voltage envelope for unattended runs.** powerTestBench works at ≤ 60 V. Is that the limit for automated L2, with 400 V / mains (Core2) supervised only?
5. **Report destination.** Confirm that Core L2 runs never upload to the production server. Should powerTestBench grow a "no upload, local report" mode, or should the adapter own that?
6. **Limits.** Do Core L2 criteria start from the factory thresholds and tighten them, or from a reference run per board (as L0-TIM does with `reference.json`)?
7. **Calibration writes NVS.** Is a Core L2 test allowed to rewrite the reference board's calibration (L0-NVS backs the CUT's NVS up and writes it back)?
8. **Should the stale Core2 bench renderer** in Core-staging's `review_report.py` (imports a missing `tests/l2/console.py`) be removed now, or kept for option C?
