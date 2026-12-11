---
status: accepted
date: 2026-11-14
---

# Safety API: hardware protection paths, CPU supervision and DTS-generated tests

Decided by Luiz Villa on 2026-11-14, with Claude, after the bench incident of 2026-11-13 (branch `apf_quadrature`, firmware `019d33c`). The decision covers every OwnTech power shield, not one board. It is numbered 0009 to follow the ADRs of `apf_quadrature`, which this branch will be merged into.

## Context

**The incident.** During L2-INV-13 on the uSolarVerter (400 V bus, grid through a series bulb), both transistors of one bridge leg were destroyed. The console fell silent when the firmware scope dump started. On the bare Spin, the same freeze reproduces as `K_ERR_STACK_CHK_FAIL` in the background task (a 1 KiB stack overflowed by `sprintf`). Zephyr parks the CPU in `arch_system_halt()`, and the HRTIM goes on switching at its last duty. Every protection was software: the bench current trip, the grid observer, and the Safety API, which polls `peekLatestValue()` from the control task and calls `stop()` after 5 bad readings. All of them stopped together with the CPU.

**The current Safety API** (`zephyr/modules/owntech_safety_api`) has these properties:
- it is software only;
- user code can switch it off (`disableSafetyApi()`);
- user code can loosen any threshold, including thresholds stored in NVS;
- the reaction (open or short circuit) is chosen globally.

The HRTIM driver configures no fault input, and nothing uses a watchdog.

**What the STM32G474 offers** (RM0440 Rev 8, DS12288 Rev 6):

| Feature | Fact | Source |
|---|---|---|
| HRTIM fault inputs FLT1–6 | Disable the outputs with no CPU involvement; the source is a pin, a comparator or an external event | RM0440 §27.3.15, Table 82 |
| Fault source map | FLT1: PA12 / COMP2 / EEV1 · FLT2: PA15 / COMP4 / EEV2 · FLT3: PB10 / COMP6 / EEV3 · FLT4: PB11 / COMP1 / EEV4 · FLT5: PB0, PC7 / COMP3 / EEV5 · FLT6: PC10 / COMP5 / EEV6 | RM0440 Table 82 |
| ADC watchdog → external event | adc1_AWD1–3 → EEV1–3, adc2_AWD1–3 → EEV4–6 (EExSRC = 3), so an ADC watchdog can drive FLT1–6 | RM0440 Table 220 |
| Latency, comparator pin → HRTIM pin | 16 ns typ, 31 ns max (digital fault pin: 9 / 20 ns) | DS12288 Table 60 |
| Locks | FLTxLCK freezes a fault input's set-up and FLTLCK freezes which timers each fault stops, both until reset; COMPx LOCK makes COMPx_CSR read-only until reset; FAULTx[1:0] cannot change while the timer runs | RM0440 §27.3.15, §24.3.4, OUTxR |
| Fault output state | Per output: Inactive, Active or High-Z | RM0440 OUTxR FAULT1/2 |
| System fault | Cortex lockup, PVD, clock security, SRAM parity and flash ECC disable every fault-protected output | RM0440 §27.3.15 |
| Comparator | One direction per comparator (POL only inverts it); the inverting input is ¼, ½, ¾ or 1 × VREFINT, a DAC, or a pin; blanking comes only from general-purpose timers | RM0440 Tables 196–198 |
| ADC overrun | With OVRMOD = 0, unread data makes new conversions get discarded; OVRMOD = 1 overwrites | RM0440 §21.4 |

**Which sensors reach a comparator** (devicetree of every shield, Spin header map):

| Signal | MCU pin | Comparator | Boards |
|---|---|---|---|
| I1_LOW / I_LOW_1 | PA1 | COMP1+ | all |
| I2_LOW / I_LOW_2 | PC1 | COMP3+ (shared with PA0) | all |
| Ownverter third leg current | PB11 | COMP6+ | Ownverter |
| V1_LOW / V2_LOW / V_LOW | PA0 | COMP3+ (shared with PC1) | all |
| I_HIGH / I_AC | PC2 or PC3 | **none** | all |
| V_HIGH / V_DC_BUS | PC2 or PC3 | **none** | all |

On today's boards, peak-current mode already uses COMP1 (DAC3_CH1) and COMP3 (DAC1_CH1).

**The standards** (`/data/partage/OwnTech/2-Technical/12-Standards`):
- **IEC 62109-1 §15 and Annex B.** Firmware performing a safety function (over-current, synchronization of AC sources, connection/disconnection, emergency stop, temperature: B.2.1.4) is evaluated in one of two ways. Either (a) every abnormal condition is tested with all software limits disabled, and the hardware must protect alone, or (b) it complies with IEC 60730-1 Annex H.
- **IEC 60730-1 Annex H:**
  - Class B "prevents an unsafe state; its failure does not lead directly to a hazard" (H.3.21.2).
  - Its structure is a single channel with a functional test, or with periodic self-test (H.9.12.1.2.2).
  - Detection and reaction times are declared (H.8, H.11), and safety data is protected from the user (H.9.12.2.10).
  - Behaviour on a first fault: H.13.2.2.2. Evaluation: H.13.2.5. Tolerance and drift: H.17. Measures per MCU part: Table H.2.

## Decision

### Framing

- **The architecture follows IEC 62109-1 Annex B route (a).** Each protection must work with the CPU dead or the software disabled, and it is tested that way.
- **The process follows route (b).** Our hardware protection is configured and locked by firmware, so that firmware, the CPU supervision and the self-tests follow IEC 60730-1 Annex H, **Class B**, as single channel with functional test plus periodic self-tests. Class C would need dual-channel hardware the Spin does not have.

### Protection paths

| Path | Mechanism | Declared fault reaction time | Needs the CPU? |
|---|---|---|---|
| **Comparator path** | COMPx → HRTIM FLTx; HRTIM digital filter about 300 ns against switching spikes | < 0.5 µs | No, once armed and locked |
| **ADC-watchdog path** | ADC analog watchdog → EEVx → FLTx; no filter (AWDFILT = 0); OVRMOD = 1 | ≤ (channels on that ADC) × switching period + one conversion (1 µs): the watched channel is converted once every N triggers (16 µs for Twist ADC2 at 200 kHz) | No, while the HRTIM keeps triggering the ADC |
| **CPU supervision** | IWDG fed only from the control task (1 ms); a fatal-error handler (override of `k_sys_fatal_error_handler`) that disables every HRTIM output and drives the safe outputs before halting; system fault enabled (lockup, PVD, clock security, ECC) | Watchdog 1 ms; handler and system fault < 10 µs | Covers the CPU itself |
| **Software path** | Today's polling, kept for what the hardware cannot watch | 5 control periods (250 µs) | Yes |

### One Safety API

- The user declares a limit per sensor, or per computed quantity. **The build picks the strongest path available**: comparator, then ADC watchdog, then software. The user never chooses a path.
- The software path remains necessary for three reasons:
  - The hardware runs out of channels: 6 fault inputs, and only ADC1/ADC2 watchdogs reach them.
  - Some quantities must be computed: RMS, frequency, grid window, synchronization, power, temperature derating.
  - Plausibility checks and self-tests are software.
- The old functions stay as compatibility wrappers.
  - `setChannelReaction()` is replaced by the per-leg safe state.
  - NVS-stored thresholds are accepted only when tighter than the devicetree limit.
  - `disableSafetyApi()` affects only the software path, and only in development mode.

### Configuration

- **Limits** are devicetree values in physical units: the board's absolute maximum, set by the shield author.
  - User code may **tighten** them at run time with `safety.setTripThreshold()`, never loosen them.
  - DAC references and ADC watchdog thresholds are **read back every period**. The read-back trips on any mismatch.
- **Comparator reference**: a DAC, written once from the devicetree value and then read back. VREFINT fractions rarely match a useful threshold.
- **Fault-channel allocation is computed at build time** from the shield devicetree. A required protection with no free channel is a **build error**, unless the shield or the `app.overlay` declares the exception explicitly.
- **Bidirectional currents on today's boards**: the comparator takes one sign (the default is the conduction direction of the leg's high-side switch) and the ADC watchdog takes the other. A shield property overrides the default.
- **Peak-current mode**: the peak reference is clamped below the trip, and that leg trips through its ADC watchdog.
- **Protection manifest**: the build writes `protection-manifest.json`, from Zephyr's parsed devicetree (`edt.pickle`) and the allocation. It is the **single source** for:
  - the boot line;
  - the docs protection table;
  - the test firmware's expectations;
  - every generated test case.

### Behaviour

- **Arming**: `shield.power.start()` arms automatically if `safety.arm()` was not called. Arming means:
  1. configure;
  2. **functional test of every hardware trip**: with the outputs held off, move each threshold past the live reading, check that the fault flag sets, restore;
  3. **lock** (FLTxLCK, FLTLCK, COMPx LOCK).

  Any failure means no PWM.
- **Every trip stops every leg.** Each leg goes to **its own safe state**: `safe-state = "open" | "short-low" | "short-high"` on the leg node, or `safety.setSafeState()` before the PWM starts. The default is `"open"`. A `short-*` leg requires a trip on its own low-side current, or a devicetree statement accepting the risk.
- **Trips latch** until `safety.clearFault()`, which works only once the source is quiet and the PWM is stopped. Nothing retries automatically, and a fault within N s of a clear needs a reboot (repeat-clear rule: the time runs from the clear to the next fault; the converter shows that a reboot is required). A clear with the fault still present trips again into the same state (H.13.2.2.2 b).
- **Fault interrupt**: a zero-latency interrupt, above Zephyr's. It drives the **safe outputs** and records {source, path, sensor, time, last ADC values} for `safety.getFault()`.
- **Safe outputs** are declared in the shield devicetree: GPIO, safe level, and `reset-state-safe;` once the shield author has checked the board's pull resistor. Examples are the grid relay and driver enables. A missing `reset-state-safe;` gives a build warning that explains why (after a watchdog reset the pins float) and how to fix it. An app adds its own safe outputs with one line in `app.overlay`.

### Development mode

- `safety-mode = "development"` in `app.overlay`. Only then do `safety.disarm()` and run-time loosening **compile**: in any other build the calls are a compile error.
- Development mode prints a boot banner, sets a telemetry flag and tags the version string.
- **CPU supervision is never optional**, not even in development mode.

### Class B self-tests (IEC 60730-1 Table H.2)

- **At start-up**, always:
  - CPU register patterns;
  - March C over RAM;
  - flash image CRC (hardware CRC unit);
  - main clock against the LSI;
  - the trip functional test above.
- **At run time**, in background slices. Kconfig `CONFIG_OWNTECH_SAFETY_RUNTIME_SELFTEST`, on by default, can be turned off only in development mode:
  - program-flow checkpoints gating the watchdog feed;
  - interrupt rate against an independent timer;
  - VREFINT conversion range;
  - RAM slices, with the safety data kept as value plus inverted copy;
  - flash CRC slices;
  - CPU registers.
- **Sensor plausibility** (generic): the offset at idle within a band, and a reading frozen for N periods while the PWM runs. Cross-checks between sensors stay board-specific and optional.
- The self-tests are written in OwnTech code, following ST's Class B methods; X-CUBE-CLASSB is ST-licensed and not built for Zephyr. They live in a module under `zephyr/modules/`. Zephyr is not patched: the fatal hook is a supported weak override.

### Teaching and examples

- Examples gain **no safety calls**.
- The board shows one boot line, e.g. `safety: armed I1_LOW comp+, I2_LOW comp+, I_HIGH awd± · self-test OK`.
- Trip messages name the sensor, the path, the value and how to clear.
- A per-board protection table is generated into the docs from the manifest.

### Tests

All tests are generated from the protection manifest, with one hand-written input per board: its **bench file** (where the fault switch goes, source limits, output ports, scope wiring).

- **Generic test firmware.** One ThingSet app built for any shield, on the model of SPOC's `Core-CUT`. It arms, runs the PWM, reports and clears faults, and injects software faults:
  - stack overflow;
  - hard fault;
  - interrupts masked;
  - watchdog starved;
  - wild write to the DAC/COMP/HRTIM registers after locking.
- **L0 (bare Spin on the SPOC bench, Rigol MHO984):**
  - one case per (limit × sign × path), plus CPU-supervision cases;
  - edge cases: just below the threshold; a glitch shorter and one longer than the filter; a fault while arming; a fault during clear; two faults at once; a fault during dead time.
  - Injection, self-injection: CH1 selects a CUT DAC pin, CH2 the target, and one wire joins the two channels' signal test points TP1 and TP3 (on the mux side, before the 9 MΩ dividers).
  - Injection, independent: the SPOC's MUX Spin drives CH3's signal test point (TP5) from free pins, with DAC4 through OPAMP4 for levels and ramps and a GPIO for fast steps; it is a separate MCU, so it still injects while the CUT's CPU is dead. No third Spin.
  - CH4 watches the PWM pins. Wiring, pins and rules: implementation note of 2026-11-17.
  - Routes are set with the PWM stopped.
  - Each campaign starts with a **skew and gain calibration**: one CUT pin routed to all four channels.
  - The comparator latency verdict (31 ns) uses direct probes. The SPOC mux path adds an estimated tens of ns.
- **L1 (switched model):** the protection hardware is modelled in the plant (comparator with 31 ns, latch, per-output fault state, ADC watchdog at the ADC trigger) from the same manifest. Scenarios:
  - load short;
  - shoot-through;
  - DC bus overvoltage;
  - grid surge;
  - a sensor stuck at zero;
  - CPU death mid-period.
- **L2 (powered)**, criteria generated for the existing bench app, following the norms. For each protection, at full and at limited source current:
  - software path disabled (62109-1 B.1.1 a);
  - a CPU-dead variant;
  - the fault at random PWM/control phases and Spin supply at 85 % and 110 % (60730-1 H.13.2.5.1);
  - 3 immediate re-clears (62109-1 4.4.2.2);
  - single component faults: sensor open, stuck PWM line, bridge switch shorted (62109-1 4.4.4.1);
  - output shorts on every terminal pair and all together, with peak and 3-cycle RMS current recorded (4.4.4.5);
  - output overload (4.4.4.7);
  - backfeed with the bridge stopped (4.4.4.6).

  Three Spins measure the trip value and time spread, before and after thermal cycling and endurance (60730-1 H.17). Powered tests start at 50 V behind the series bulb and step up to rated voltage case by case.
- **Scope**: one interface, with the Rigol MHO984 as the first backend.
- **Coverage**:
  - every campaign build-checks every shield devicetree (Twist 1.2.0–1.4.2, Ownverter 0.9.0–1.1.0, uSolarVerter 0.9.0, O2 1.1.2);
  - on-target L0 runs for the newest board of each family;
  - L2 runs per board as its bench file is written.
- **New boards** follow `docs/safety_new_board.md`, including the design-time check `tools/safety_check.py <draft.overlay>`. It runs the same allocation on a draft devicetree and prints the coverage report before layout; the report is attached to the schematic review.

### Shield design rules (future boards)

- Every switch current and the AC current go to **two** comparator inputs, one per sign, where the pins allow it. Spare Spin pins: PB1 (37), PA3 (52), PA7 (44); PB0 (31) and PB11 (1) where free.
- Gate-driver FAULT/DESAT outputs, or a shield window comparator, go to an **HRTIM fault pin**: PA15 (48), PB10 (41), PC10 (16) or PC7 (9).
- Safe outputs and driver enables are pulled to their safe level, so that they are safe while the MCU resets.

For the uSolarVerter: owntech-foundation/micro-inverter#48.

### Calibration and inverted sensors (amended 2026-11-26)

Decided with Luiz in [Core-staging#17](https://github.com/owntech-foundation/Core-staging/issues/17), to be built in #43 and #44.

- **Thresholds follow the board's calibration.** A board's NVS calibration overrides its devicetree scaling for the readings, so the hardware limits must use it too. Otherwise they are off by the difference, up to about 4 % on the three v1.1.1 Ownverters measured. At boot, before arming, each protected sensor's limits are converted to counts with its NVS gain and offset when it has them, and with the devicetree's otherwise. A calibration that the application stores or sets at run time takes effect at the next boot. Flashing a new firmware leaves the NVS partition alone, so a calibrated board uses its calibration from its first boot.
- **A fishy calibration blocks arming.** A gain whose sign differs from the devicetree's, or more than 25 % away from it, means a corrupt or wrong entry. The Safety API refuses to arm and reports a fault, so the outputs stay off. In development mode it warns and uses the devicetree values. The devicetree is the sanity reference for every calibration.
- **Where the safety is linked is printed.** At boot there is one line per protected sensor: the source (NVS or devicetree), the gain and the programmed counts. At run time, a one-time warning is printed when the application changes a protected sensor's calibration. The manifest and docs table keep the devicetree values and say that an NVS calibration replaces them at boot.
- **Sensors whose counts fall as the value rises are supported.** Ownverter v1.1.x reads I_HIGH with its true sign (+I), as the production calibrations already do, so its devicetree gain is negative. The allocator swaps the bounds, the comparator's polarity is flipped, and the ADC watchdog takes the swapped window. Limits stay written in value terms, and tightening still means a lower high limit and a higher low limit. Run-time tightening follows the trip's count direction, not its bound (L0-INV-04 failed before that fix, passes after).
- **A backup watchdog sits 41 counts (1 % of full scale) beyond the comparator it backs up** (Luiz Villa, #43). The same count was used until then. On a falling ramp, the ADC, which reads a few mV low, tripped first: L0-TRP `--board=inverted` saw FLT1 at 306 mV and never FLT4, while the comparator alone trips at 301 mV. With the margin, the comparator acts first and stays verifiable on every board, and the watchdog is a real backup about 20 mV further out. Checked on 2026-11-26: L0-TRP inverted, Twist and Ownverter, L0-INV, L0-CMP/AWD and L0-ALC all pass.

### Out of scope

EMC immunity (IEC 60730-1 H.25, level 3 for a protective control) is left for its own series of runs.

## Consequences

- A board whose limits cannot all be covered no longer builds silently. Legacy shields need explicit exception lines in their devicetree for the sensors with no hardware path.
- Existing apps keep running. The devicetree defaults are the boards' absolute ratings, and the protection is on by default.
- About 6–8 KB more flash (the USB image slot is 222 KB, 76 % used) and about 20 ms more boot. The control task gains a few instructions per period: the watchdog feed, a flow checkpoint, the VREFINT check.
- A locked comparator or fault set-up can change only after a reset. Run-time tightening goes through DAC and ADC-watchdog thresholds with read-back.
- A watchdog reset reboots the board in the middle of a session, which loses the console and RAM. That is accepted: it is the only exit from a CPU that is stuck while still running.
- The test infrastructure of `apf_quadrature` (record writer, catalogue, control center) is brought board-agnostic onto this branch so the safety tests can show in the control center. That infrastructure has since reached `owntech-foundation/Core-staging` on its own; the Safety API PR targets Core-staging and carries the safety tests, adapted to staging's `tests/common` (#31).

## Proposal pending team review: fault-switch fixture

IEC 62109-1 4.4.4.1 asks for faults applied "using a switching device" with low impedance while the converter runs. The proposed fixture:
- a power MOSFET pair connected back to back (bidirectional for AC), with its own isolated driver;
- placed across the AC output, the DC bus, or one bridge switch;
- closed by an injector output (a free GPIO of the SPOC's MUX Spin) at a programmed or random phase of the PWM.

It makes "fault at any point of the program sequence" (60730-1 H.13.2.5.1) repeatable and keeps the operator's hands away from short-circuit tests. Ratings, layout and the current-limited first runs are to be agreed with the hardware team before anything is built.

## Implementation notes

**2026-11-14, CPU supervision (luizvilla/Core#16), measured on a bare Spin (L0-SUP).** Zephyr formats and logs the exception and the fatal error before it calls `k_sys_fatal_error_handler()`: 250 to 300 µs with the default `CONFIG_EXCEPTION_DEBUG=y`, during which the PWM kept switching. Overriding the handler is therefore not enough. CPU supervision wraps the two C entry points of the fault path with the linker (`--wrap=z_arm_fault`, `--wrap=z_fatal_error`) and disables every HRTIM output first: 0.82 µs from a stack overflow, 0.95 µs from an undefined instruction. Consequences: any CPU fault stops the PWM, including faults Zephyr could recover from (userspace, debug monitor; unused by OwnTech); a Zephyr update that renames these functions makes the link fail instead of losing the protection silently. The watchdog timeout follows the control task: at least 3 periods, never under the 1 ms default (6.9 ms with a 2 ms task). A fault caught by CPU supervision stays latched across resets (TAMP backup registers) until `safety.clearFault()` or a power cycle: nothing restarts the converter on its own.

**2026-11-14, comparator path (luizvilla/Core#18), measured on a bare Spin (L0-CMP).** The HRTIM fault input receives the comparator output **before** its polarity selector: COMPx POL has no effect on the trip (RM0440's block diagram suggested otherwise; checked by hand over SWD). A low-bound trip therefore keeps the comparator non-inverted and uses an active-low fault input (FLTxP = 0). The arming self-test cannot rely on the sensor's level (a voltage sensor sits at 0 V at start-up): it sets the fault input active low with the DAC at full scale, which trips for any sensor level below the reference, then restores the setting and checks the source is quiet. Measured: a step on the sensor pin sets the HRTIM fault flag in 0.476 µs (282 ns filter included; firmware polling, a scope check comes with the SPOC bench), every switching PWM pin reads low after the trip, and the locks (COMPx LOCK, FLTxLCK, FLTLCK) ignore later writes. Peak-current mode keeps its comparator: a trip on a comparator it already enabled is skipped with a console message until the ADC-watchdog path (#19) takes the bound.

**2026-11-14, ADC-watchdog path (luizvilla/Core#19), decided with Luiz Villa and measured on a bare Spin (L0-AWD).**
- *Through data acquisition, never beside it.* The watchdogs watch data acquisition's own regular, DMA-fed conversions; the Safety API adds no conversion and no interrupt. Its channels are enabled through DataAPI (`DataAPI::ensureChannel`) before the ADCs start; a software-triggered ADC is given its HRTIM trigger through DataAPI; if the first PWM output comes before data acquisition, the Safety API starts it with `DataAPI::startUnattended()` (DMA only, no dispatch interrupt: a DMA interrupt per sequence at 200 kHz starved the CPU in the first try).
- *A watchdog only on the sensor's default ADC* (the one data acquisition converts): the first allocation put three Twist windows on ADCs that never converted those channels. ADC2 AWD1/AWD2 are never assigned: their external events (EEV4/EEV5) belong to peak-current mode.
- *Twist/O2: ADC2's only free watchdog protects the I2_LOW low bound* (Luiz Villa's choice); I_HIGH stays software with a stated exception.
- *`hardware-bounds`*: by default both bounds of a current and only the high bound of other quantities need hardware. A low voltage limit is a range check, not a hazard: a boost output starts at 0 V, and a hardware trip on it would stop the converter from starting. The window's unprotected side is left open.
- *Set-up and self-test at ADC start*: the watchdog registers are writable only while the ADC is stopped (RM0440 §21.7), so `adc_start()` calls the Safety API between configuration and start: overrun mode overwrite, master-period HRTIM trigger if no leg triggers that ADC, watchdog channel and window (AWD1 with a two-conversion filter), external event and fault input, then a software conversion with a window every reading falls out of (AWD flag and HRTIM fault flag must rise) and one with the real window (must stay quiet). Arming then checks every watchdog passed, clears the sticky flags and refuses if one comes back. A watchdog window cannot be tightened at run time (the ADC would have to stop).
- *HRTIM FLT6 is bit 6* of ISR/ICR/IER (bit 5 is the system fault): fixed after it hid FLT6 trips and enabled the system-fault interrupt instead.
- Measured: comparator output to HRTIM fault flag 0.347 µs (the 282 ns filter included); ADC restart to fault flag through a watchdog 1.72 µs; every switching PWM pin low after either trip.

**2026-11-14, safe states, safe outputs, fault record, clear rule (luizvilla/Core#20), measured on a bare Spin (L0-SST).**
- *Safe state per leg is applied at timer init.* The HRTIM fixes an output's fault level once its timer runs, and `hrtim_tu_init()` starts the counter; the HRTIM driver asks the safety module for each unit's levels (`hrtim_safety_fault_levels`) before that. `safety.setSafeState()` exists for run-time choices but is refused once the timer runs or the trips are armed; the devicetree `safe-state` is the usual way. The low-side output comes from `pwm-x1-high`.
- *Software-found faults stop through a real hardware fault.* Disabling the outputs (ODISR) would put every leg in its idle state, i.e. open, even a leg whose safe state is a short. The emergency stop (fatal error, fault entry, threshold read-back) therefore raises a hardware fault: first by switching an ADC-watchdog fault input's external event (EEV1-3) to a forced TIMx TRGO (OC1REF forced active: a level, whatever the sensors read), else by moving a comparator threshold to the extreme (low bounds first: a high-bound comparator only trips this way if its sensor reads above 0 V), else by disabling the outputs. The fault interrupt no longer disables outputs: the HRTIM already applied the fault levels. Found on the way: a 2000-iteration poll for a comparator that could not trip (floating sensor at 0 V) ran in the control interrupt every period and starved the CPU.
- *Safe outputs* are driven to their safe level by the fault interrupt, the emergency stop, and at boot while a fault is latched. Found on the way: edtlib resolves the Spin header's gpio-map, so a safe output's cell is the MCU pin, not the Spin pin; the first version drove PC7 (a PWM pin) instead of PB9.
- *Fault record and text*: `safety.getFaultDescription()` and every console message name the sensor, bound and path ("hardware trip: I1_LOW high limit (COMP1->FLT4)").
- *Repeat-clear rule*: a second fault within `CONFIG_OWNTECH_SAFETY_REPEAT_CLEAR_MS` (10 s) of a clear makes `clearFault()` return -2 until a reboot. (As first built it compared clear with clear; corrected 2026-11-20, below.)

**2026-11-14, Class B self-tests and plausibility (luizvilla/Core#21), measured on a bare Spin (L0-STK).**
- *Start-up, every boot*: CPU registers R1-R12 (assembly), March C- over all of SRAM (transparent: block saved, tested, restored with interrupts off; the running stack window and the backup buffer are skipped) in 16.4 ms over 122 KB, CRC-32 of the image (hardware CRC unit, 3.8 ms over 192 KB) as the run-time reference, the system clock against the LSI through TIM5 input capture (TIM5 is the general-purpose timer whose input reaches the LSI), and VREFINT on ADC1. Found: the Spin's ADC reference is the internal VREFBUF at 2.048 V, not VDDA; VREFINT therefore checks VREF+ against the configured VREFBUF voltage (±3 %).
- *Run time*, every 10 ms in the system work queue (CONFIG_OWNTECH_SAFETY_RUNTIME_SELFTEST, default on): CPU registers, one RAM block of the image's .data/.bss, 1 KiB of flash CRC (over the image, `_flash_used` bytes from `__rom_region_start`; never slot 1 or the NVS partition, which change at run time: see 2026-11-24 in spoc_bench.md), the clock every second; longest slice 509 µs. Found: the MPU guards each thread's stack bottom inside .bss, so a block is tested with the MPU off (interrupts off, about 1 µs); DMA keeps writing during a block test, so blocks within 4 KiB above any enabled DMA channel's memory address are skipped (data acquisition's buffers come from the kernel heap, in .bss).
- *Control task*: two program-flow checkpoints per period gate the watchdog feed (thresholds read back, application task returned); three periods in a row shorter than half the declared one latch an interrupt-rate fault.
- *Plausibility*: at data-acquisition start (PWM off), a current sensor watched by an ADC watchdog must read within its `idle-band` (default a quarter of its larger limit) or arming is refused; with the PWM on, a current reading unchanged for CONFIG_OWNTECH_SAFETY_FROZEN_PERIODS (2000) periods latches a frozen-sensor fault. The frozen check needs dispatched data: it is inactive when the Safety API started acquisition itself (the application then reads no sensor; the hardware trips still protect). It runs in the control interrupt, so it uses DataAPI::peekAdcChannel and never the shield sensor API, which may read NVS on first use (found: it panicked).
- *Reaction*: any self-test failure latches SAFETY_FAULT_SELFTEST and stops through the emergency stop; only a reboot clears it, and the start-up tests run again. The legacy software path reconfigured PWM pins through the GPIO API, which takes a mutex: reworked in #22, below.

**2026-11-14, one Safety API and development mode (luizvilla/Core#22), tested on a bare Spin (L0-API).**
- *The software check reacts like every other trip.* `safety_action()` latches `SAFETY_FAULT_TRIP` with detail `SAFETY_TRIP_SOFTWARE | sensor` (bit 7 for the high bound) and the reading, then calls `safety_emergency_stop()`. Every leg takes its safe state through a forced HRTIM fault, and safe outputs drop. There is no GPIO reconfiguration and no mutex in the control interrupt. Measured: about 430 µs from release to stop, with a 100 µs control task (5 periods declared).
- *Found: an arm/latch/enable race.* The first output enable arms the hardware trips, which takes milliseconds. A software trip latched in that window, and the HRTIM driver then enabled the unit anyway, because the gate had already said yes. Fix: `hrtim_out_en()` and `hrtim_out_en_single()` ask the gate again with interrupts locked before writing the enable.
- *Found: the legacy loop checked sensor indices 0..N-1*, while `sensor_t` runs 1..N. It checked UNDEFINED_SENSOR and skipped the last sensor. Fixed. On the shields in the tree, the last sensor's threshold node is disabled.
- *Wrappers:*
  - `setChannelReaction()` sets every leg's safe state, and is refused (with a message) once a leg's timer runs.
  - `setChannelThresholdMax/Min()` refuse a value looser than the devicetree limit (-2), all or nothing for the whole list.
  - `retrieveThreshold()` ignores looser stored values (-5).
  - `disableSafetyApi()` is ignored outside development mode, with a message.
- *Development mode* comes from a `safety-config` node (`safety-mode = "development"`), read with devicetree macros in `safety_mode.h`. The protection manifest records it too.
  - `safety.disarm()` is a template that fails a `static_assert` in production, with a message naming `safety-mode`.
  - `CONFIG_OWNTECH_SAFETY_RUNTIME_SELFTEST=n` is an `#error` in production.
  - A development build prints a boot banner. `g_safety_development_mode` (SWD), `safety.isDevelopmentMode()` and the boot line report the mode.
  - `disarm()` only skips arming the trips; once armed they stay locked until a reset (-1).
- *Fault texts end with how to clear*: "clear: PWM off, clearFault()" for trips, "clear: reboot" for self-tests.
- `nvs_storage_delete_data()` was added so the test can remove its own NVS entry without erasing the board's calibration.

**2026-11-15, declared timing overhead (luizvilla/Core#27), measured on a bare Spin (L0-TOV, campaign `8276ed6-dirty_090549`).** Core `main` (B0) against `safety-hw` production (B1), same test firmware, 170 MHz, flash at 4 wait states in both builds, 10 µs load, data dispatch and PWM running. Declared for the Safety API (H.8, H.11):
- *Per control period:* ≤ 5 µs at every rate, with no software check watched (4.65 µs worst, 4.51 µs mean: plausibility 1.98, read-back 1.31, feed 0.91, empty software check 0.44). The old software check on the six Twist sensors adds 10.0 µs.
- *Interrupts off:* ≤ 2 µs (RAM self-test block of 4 words, 1.88 µs).
- *Against B0, 50 µs task:* CPU load +6.9 points, worst task-start deviation +3.9 µs (both above their provisional limits, open). With a 100 µs task: no measurable change.
- *Outside the control task:* a run-time self-test slice every 10 ms, longest 558 µs; arming at the first output enable 1.5 ms.
- *Threshold read-back:* one trip path per period, so a threshold changed behind the API is detected within N control periods (N = armed trip paths, 6 on Twist), not 1. To be investigated (open item in docs/safety/timing_overhead.md).
- *Software trip under load:* 222 µs from watch to outputs stopped, within the declared 5 control periods.
Step 1.4 fixes behind these numbers: no kernel feeder timer while the control task feeds; RAM self-test in 4-word blocks; frozen-sensor check on raw samples, one sensor per period; empty software check returns at once; read-back of one trip path per period.

**2026-11-26, timing overhead declared, no fix before the PR (luizvilla/Core#33), decided with Luiz Villa.** The note of 2026-11-15 above stands with these changes:
- *Final limits:* ≤ 5 µs per control period at every rate; ≤ 2 µs with interrupts off. Jitter and CPU load against Core `main` are information only: the CPU load is the cost per period over the period, and the only Safety API code that can delay the zero-latency control task is its interrupts-off window (the RAM self-test block, 1.88 µs; `irq_lock()` does not mask it). The +3.9 µs jitter and +6.9 points of CPU at 50 µs are declared, not open.
- *Threshold read-back:* detection within N control periods (N = armed trip paths, 6 on Twist) is final, no longer "to be investigated".
- *Old software check on six sensors:* about 10 µs per period, declared; its speed-up is out of scope for the PR.
- The figures in the PR are refreshed from the L0 campaign on the PR branch (luizvilla/Core#35).

**2026-11-17, SPOC bench wiring for L0 (luizvilla/Core#26), decided with Luiz Villa from the SPOC schematic, its netlist and RM0440.**
- *Test points.* Each of the four mux channels has a signal test point on the mux side of its 9 MΩ divider and a ground test point. Signal: TP1 (CH1), TP3 (CH2), TP5 (CH3), TP7 (CH4); ground: TP2, TP4, TP6, TP8. Channel to BNC, checked on the board: BNC1 = CH1 = sheet "Mux channel", BNC2 = CH2 = "Mux channel1", BNC3 = CH3 = "Mux channel2", BNC4 = CH4 = "Mux channel3". A wire from a signal test point to its own ground test point shorts the channel: the earlier "TP1 to TP2" wording was wrong.
- *No free DAC pin on the MUX Spin.* The G474's only DAC pins (PA4, PA5, PA6) address the muxes. DAC3 and DAC4 are internal, but OPAMP4/5/6 (present on the G474) take them as input (RM0440 Table 201, `VP_SEL = 11`) and, as followers, put them on free pins: PB12 (OPAMP4 ← DAC4_CH1), PA8 (OPAMP5 ← DAC4_CH2), PB11 (OPAMP6 ← DAC3_CH1).
- *Wiring:*

  | Wire | From | To | Scope | Purpose |
  |---|---|---|---|---|
  | 1 | TP1 | TP3 | CH1, CH2 | self-injection: CUT DAC pin (Spin 45/32/34) → target pin |
  | 2 | MUX Spin pin 2 (PB12, OPAMP4), through 220–470 Ω | TP5 | CH3 | levels and ramps, independent of the CUT |
  | 3 | MUX Spin pin 4 (PB13, GPIO), through ~100 Ω | TP5 | CH3 | fast step for latency cases |
  | — | TP7 | — | CH4 | watches one PWM pin |

  No ground wire: both Spins sit on the SPOC and share its ground.
- *Why the resistors.* The OPAMP drives at most 500 µA into at most 50 pF (datasheet); the mux node (switch, trimmer, wire) can exceed 50 pF, and the series resistor keeps it stable. Both resistors also limit the current if both sources drive at once: 3.3 V / 430 Ω ≈ 8 mA, safe for both pins.
- *Why a GPIO step as well.* OPAMP slew is 6.5 V/µs (45 V/µs in high-speed mode): enough for levels, ramps and filter glitches, too slow for latency verdicts. Free GPIOs on the MUX Spin, should more be needed: pins 5, 6 (PB14, PB15), 14, 15 (PA9, PA10), 19 (PC12), 21 (PB9), 22 (PC13), 41 (PB10), 58 (PB8); not 46–48 (SWD/JTAG).
- *Rules for the `Core-MUX` firmware:* one source enabled at a time, the idle one in analog mode (OPAMP off, GPIO analog: high impedance, Schmitt trigger off); the source changes only while CH3's mux is disabled; CH3's mux stays disabled whenever the MUX Spin is not injecting. Both pins come out of reset in analog mode, so nothing drives TP5 before configuration.
- *Consequences.* While TP1 and TP3 are joined, CH1 and CH2 both show the stimulus. One PWM channel means one PWM pin per trip, so "every PWM pin goes inactive" repeats the trip per pin. The 31 ns comparator latency verdict still uses direct probes.

**2026-11-19, SPOC injector (luizvilla/Core#26), built and checked on the bench.** `Core-MUX` branch `mux-injector` of `owntech-foundation/SPOC_Software`, pinned at `b500a4e` (`fe04fe3` from 2026-11-20: pulse mode for the glitch-filter case):
- *DAC level source:* full scale 2.048 V (the MUX Spin's VREFBUF), within ~20 mV at TP5. Levels above 2.048 V use the GPIO step (3.3 V).
- *GPIO step:* under ~6 ns at the pin.
- *CH3 rule as built:* a change of source disables CH3's muxes and leaves them disabled. While the injector is off (both pins high impedance), CH3 may be routed for measurement, so that the campaign calibration can route one CUT pin to all four channels. This relaxes "CH3's mux stays disabled whenever the MUX Spin is not injecting" (note of 2026-11-17). Confirmed by Luiz Villa (2026-11-19): with both injector pins high impedance, a routed CH3 only sees the pins' capacitance and leakage through the series resistors, already in place when CH3 was trimmed. Keep both Spins powered together: a CUT output routed to CH3 while the MUX Spin is unpowered could push up to ~30 mA through the 100 Ω resistor into that pin's protection diodes (G474 injection limit ~5 mA), if the muxes still conduct; how the SPOC powers its muxes is not checked.
- *Scope cables:* 30 cm BNC cables; with 1 m cables the MHO984's own measurements missed edges.

**2026-11-19, SPOC bench calibration L0-CAL (luizvilla/Core#26).** Each campaign on the SPOC bench starts with `tests/l0/spoc_cal/run.sh`: divider trim 95–105 % per channel, the scope's FREQuency/PDUTy steady (cable check), levels steady; gain and skew recorded in the campaign's `calibration.json`. First campaign: gains 0.990–1.000 against CH1, CH3 and CH4 lead CH1 by ~4 ns, CH2 lags by < 1 ns. Routing: one channel at a time, or `route_pair()` (`route()` disables every other route). While TP1–TP3 are wired, CH1 and CH2 share one node: never route two different CUT outputs to them except the self-injection source and target.

**2026-11-19, software fault injection on the SPOC bench (luizvilla/Core#23, C10).** The generic test firmware (`tests/firmware/safety_l0`, `/Fault`) injects faults while armed with production thresholds and a 100 µs control task:
- *Locked set-up holds:* writes to the armed comparators' CSR, HRTIM FLTINR1/2, the timers' FLTxR, the SYSCFG CFGR2 lock bits and, with the outputs on, the timers' OUTxR fault states do not take effect.
- *Read-back extended:* a comparator DAC or watchdog window changed by one count is caught within one read-back round (≤ 0.6 ms at 100 µs on Twist). Two unlocked parts of the watchdog path were not checked and now are: the external event that carries each watchdog to its fault input (EECR1/EECR2, snapshot at arming) and the AWD1 channel selection (CFGR AWD1CH, AWD1SGL). One more register read per watchdog turn; L0-TIM to re-measure the read-back cost.
- *Masking every interrupt (PRIMASK), a stuck control task and a lockup* all end in a watchdog reset with the fault latched.
- *ADC stopped (decided 2026-11-19, Luiz Villa):* the ADC watchdogs see only what the ADC converts. `data.stop()` now returns -2 while armed with the outputs on (weak hook `data_safety_stop_allowed()`, so the Spin API does not depend on the Safety API), and the read-back latches a trip (`SAFETY_TRIP_ADC_STOPPED`) when a watchdog's ADC is not converting with the outputs on. Bench: refused; ADSTP behind the API caught in 29 µs.
- *Kernel starved (decided 2026-11-19, Luiz Villa):* a thread spinning under `irq_lock()` stopped every thread while the zero-latency control task kept feeding the watchdog (no reset for minutes). Now the run-time self-test work (system work queue, 10 ms) stamps a heartbeat; when it is older than `CONFIG_OWNTECH_SAFETY_KERNEL_TIMEOUT_US` (default 20 ms), the feed latches a watchdog fault, stops the outputs and stops feeding (reset, fault kept). After a self-test failure the stamp goes on so the failure stays latched. Luiz asked for a timeout well under 100 ms, from grid-connected use. A 1 ms heartbeat thread with a 5 ms timeout was built first and cost about 3 CPU points and 3 µs of jitter at 100 µs (L0-TOV), so it was dropped for the work-queue stamp (worst gap measured 10.63 ms under load). Reasoning, standards chain (IEC 61508-2 process safety time, IEC 60730-1 Annex H declared times, grid clearing times of 100–200 ms) and measurements: [docs/safety/kernel_liveness.md](../safety/kernel_liveness.md).
- *Read-back turns:* each control period reads two registers, as before; the watchdog routing and ADC-converting checks have turns of their own, so a change behind the API is caught within 2W + C periods (10 on Twist: 0.5 ms at 50 µs, 1 ms at 100 µs). L0-TOV after the change: safety cost 4.74 µs worst (≤ 5 µs, PASS), read-back 1.22 µs.

**2026-11-20, L0-TRP on the SPOC bench (luizvilla/Core#23, C11): AWD1 filter removed.** The ADC1 watchdog on I1_LOW (Twist 1.4.2) did not trip in service: with `TR1.AWDFILT` at "two consecutive detections", AWD1 watching one channel of ADC1's 3-channel sequence never flagged (I1_LOW at 250 mV against a 300 mV low bound); with the filter cleared it tripped at once. The arming self-test converts the channel alone, so it passed. AWD1 now runs without a filter, like AWD2 and AWD3, and the read-back covers the filter bits. Every hardware path is now driven across its threshold on the bench from the manifest (L0-TRP): the four current-limit paths trip within 16 mV of their thresholds on their own fault inputs; the voltage-watchdog and software-path cases wait for TP5–TP7, which lets the injector hold both current pins (a floating current pin fails the idle plausibility check, so the second build first planned for them could not arm).

**2026-11-20, CPU-dead cases on the SPOC bench (luizvilla/Core#23, C12): the system fault needs a fault channel.** The HRTIM system fault (lockup, SRAM parity, flash ECC, PVD; SYSCFG_CFGR2 at arming) acts only on timers listening to an enabled fault channel (RM0440 28.3.17: "as long as the output is protected by the fault mechanism"). In a build without hardware trips no timer listened to one, and after a Cortex-M4 lockup every PWM pin kept switching until the watchdog reset, about 1 ms (L0-CPU-01). Arming now enables a sentinel when no trip uses a fault input: FLT1 from its pin, active high, locked; without the HRTIM alternate function the pin input reads low. All PWM pins now go low within 27 ns of the lockup, which closes L0-SUP-08.c. Boards with hardware trips were already covered. With the CPU halted over SWD, each hardware trip on the Twist current limits turned the outputs off on its own fault input when its threshold was crossed by an SWD write to the injection DAC (L0-CPU-02): route (a) of IEC 62109-1 Annex B shown on the bench for those paths; the voltage watchdogs wait for TP5–TP7.

**2026-11-20, edge cases on the SPOC bench (luizvilla/Core#23, C14 part), one question open.** Arming with a limit already exceeded is refused; a clear while the limit is still exceeded is refused; two limits exceeded in turn are both recorded; nothing trips 20 mV inside the thresholds over 10 s (L0-EDG). Open: this ADR states the repeat-clear rule both as "a repeated clear within N s needs a reboot" (Behaviour, and the code) and as "a second fault within N s of a clear" (implementation note above, Kconfig). A fault 70 ms after a clear, cleared 0.6 s later, is accepted today. *Decided the same day, below.*

**2026-11-20, repeat-clear rule decided (Luiz Villa, luizvilla/Core#23).** The time runs from a clear to the next fault (reading B): a fault within `CONFIG_OWNTECH_SAFETY_REPEAT_CLEAR_MS` of a clear means the converter faults again as soon as it restarts, whatever the operator waits before the next clear, so `clearFault()` returns -2 until a reboot. Clear-to-clear time (the code until then) let anyone who waited N s retry forever. The operator must see why a clear is refused: `SafetyAPI::rebootRequired()` returns it, the fault text ends with "repeat fault after a clear: reboot required", and an application puts it on its data nodes (`/Safety rRebootRequired` in the test firmware). Implementation: two flags in the fault word of the backup record (bit 8 "clear recent", bit 9 "reboot required"), so a fault that resets the board inside the window (watchdog, fatal error) is counted too. The window ends after N ms (a delayed work) or at any reset. "Reboot required" is lifted by a deliberate reboot only: a software reset (`sys_reboot`, `RCC_CSR.SFTRSTF`), the reset pin alone, or a power cycle; a watchdog reset keeps it. Checked on the bench by L0-EDG-03.

**2026-11-20, sensor data dispatch (Luiz Villa, luizvilla/Core#23).** When the first PWM output came before data acquisition, the Safety API started acquisition unattended and the control task, started afterwards, did not dispatch: every reading was "no value" and the frozen-sensor check skipped every period without saying so. Now the control task takes the dispatch over after an unattended start, and a watched current sensor with no reading for `CONFIG_OWNTECH_SAFETY_FROZEN_PERIODS` periods while the PWM runs latches a self-test fault (`SAFETY_SELFTEST_NO_DATA`). Checked by L0-EDG-07 and L0-EDG-08. The first run with the dispatch working found a Spin API bug behind it: in task dispatch, a channel never fetched with `data.get*()` filled its 32-slot buffer, then every sample was written one past its end (heap) and `peek` stayed frozen, which the frozen-sensor check flagged. Fixed in `data_dispatch.cpp`: a full buffer keeps its last slot for the newest sample.

**2026-11-23, watchdog-path reaction time follows the ADC sequence (Luiz Villa, luizvilla/Core#23, C13).** The declared "≤ 3 switching periods" assumed a fault counter of two events. That counter (AWDFILT = 1) was dropped on 2026-11-19, because it never flagged one channel of a multi-channel sequence. The ADC converts one channel of its regular sequence per HRTIM trigger, so the watched channel is sampled every N periods, N being the number of channels on that ADC. Measured with direct probes (L0-LAT-03, Twist 1.4.2, ADC2 with V2_LOW, I2_LOW, I_HIGH, 200 kHz): from the pin crossing the I2_LOW low bound to the outputs off, 0.68 to 15.16 µs over 30 trips, spread evenly over three periods plus about 0.16 µs of conversion. The declared time is now N × switching period + one conversion (1 µs), from the board's manifest; the 3-period figure held for Twist only because its ADC2 has three channels. The comparator path measured 258 to 310 ns (L0-LAT-02), within its < 0.5 µs; a fault landing in a dead time keeps the next output off (L0-LAT-05).

**2026-11-23, L0 on the SPOC bench complete (luizvilla/Core#23, C15).** Every Safety API path the L0 plan lists was measured on the SPOC bench, for Twist 1.4.2 and Ownverter 1.1.0:
- every limit, bound and path of each board's manifest trips at its threshold (L0-TRP);
- the hardware trips act with the CPU halted, and a lockup turns every PWM pin off within 27 ns (L0-CPU);
- arming, clearing and the repeat-clear rule hold at the edges (L0-EDG);
- the trips' latency and their behaviour in the dead time were measured on direct probes (L0-LAT);
- the CPU supervision and the comparator path hold on a bare Spin (L0-SUP, L0-CMP/AWD).

The final campaign is `2026-11-23_ff4df40-dirty_150533_7bVcN7`; its results are in `docs/safety/spoc_bench.md`. Open: the Ownverter I3_LOW calibration (#28) and the L0-TOV task-start jitter (#27). L1 and L2 follow.


**2026-11-25, Zephyr 4.3 and later (luizvilla/Core#32, #38).** The Safety API was checked against Zephyr 4.4.2 (owntech-foundation/Core#160; findings on branch `research/zephyr-4.4.2-safety`, `docs/safety/zephyr_4_4_2.md`). Two points changed the code, both building on today's 4.0.0:
- Zephyr 4.3 refuses a zero-latency interrupt registered with `IRQ_CONNECT()` (build check in `include/zephyr/arch/arm/irq.h`). The HRTIM fault interrupt is now a direct ISR (`ISR_DIRECT_DECLARE`, `IRQ_DIRECT_CONNECT`). It returns 0: a zero-latency interrupt never asks the kernel to reschedule.
- Zephyr 4.4's `CONFIG_USE_SWITCH` raises a planned `udf` fault through `z_arm_fault()` on normal context switches. The `--wrap` of `z_arm_fault` runs first and would stop the PWM on every switch, so a `BUILD_ASSERT` keeps `CONFIG_USE_SWITCH` off.

Checked on a bare Spin: L0-CMP/AWD/SST 40 PASS, 2 INFO (`2026-11-25_2297259-dirty_175935_Ccmn55`); L0-SUP/STK all PASS, 3 INFO (`2026-11-25_2297259-dirty_180114_vjb4ws`). The control task's TIM6/7 zero-latency interrupt still uses `irq_connect_dynamic()`, which has no such build check; it is out of scope for the Safety API PR and is to be raised as a separate Core-staging issue (#31).

**2026-11-25, `safety-hw` on Zephyr 4.4.2 (owntech-foundation/Core#160 merged in, branch `test/safety-hw-zephyr-4.4.2`).** One more change was needed, in the build, not in the Safety API: Zephyr 4.4 reads and resets `APP_DIR` (`cmake/modules/kconfig.cmake`), which `zephyr/CMakeLists.txt` used for the test environments' app folder, so their `app` target had no sources. The folder is now `OWNTECH_APP_PATH` (deb03c54). With that, on a bare Spin: L0-CMP/AWD/SST 40 PASS, 2 INFO, three runs (`2026-11-25_156ffd1-dirty_182920_iHhKnr` and the two after it); L0-SUP/STK 37 PASS, 3 INFO (`2026-11-25_156ffd1-dirty_183012_gQIV4S`), the same verdicts as on 4.0.0. Timings match 4.0.0 (watchdog timeout 949 µs, fault to outputs off 0.96–1.02 µs, comparator step to flag 0.718 µs) except the ADC-watchdog step to flag (L0-AWD-02.b), 4.19–6.18 µs, inside its 4.0.0 spread (1.59–6.11 µs, the ADC trigger phase) and its 60 µs limit. So the bump can land before the Safety API PR.

**2026-12-08, port to Core-staging (luizvilla/Core#34), decided by Luiz Villa.** Staging's `tests/common` and `spoc_cal` win over Core2's copies, because they are newer (direct probes, scope fixes, the bench lock). The safety tests were ported to them. The new Safety API replaces Staging's old module. The L0-SAF checks that still apply moved into the new tests (L0-API-05.b, L0-TRP-03), and L0-SAF is retired with that reason in the catalogue. Core2's `docs/testing/design/` stays out. Tiers: `spoc_dead`, `spoc_latency` and `safety_timing` are nightly; `spoc_trip` (Twist) and the host tests are per-PR. The nightly tier runs once on the PR branch before the merge, and on Staging `main` after it.

**2026-12-09, L0-TOV-04 judges the production build only (Core-staging#125), decided by Luiz Villa.** Late periods are judged on the Safety API build (B1). In the baseline (B0, Staging `main`) and the development build (B2), they are information. Staging `main`'s task-start jitter is a real issue, tracked in Core-staging#127 (ADR 0010).

**2026-12-09, trigger of a watched, software-triggered ADC (Core-staging#125, L0-COM-22), decided by Luiz Villa.** The ADC gets its HRTIM trigger, and the HRTIM master counts at 10 kHz from data start (option B). `getAnalogCommValue()` and other software reads keep working with the PWM off. Rejected: switching the trigger at arming, which means an ADC stop and restart in the arming path. Also rejected: documenting the limit.
