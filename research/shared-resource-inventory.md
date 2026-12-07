# Shared-resource inventory: settings and budgets

Research for [#98](https://github.com/owntech-foundation/Core-staging/issues/98). It answers one question: how many
interdependencies at risk does Core have, counted per **shared resource** and not per module pair?

- **Source**: static reading of `zephyr/modules/` on `github-OTF-staging/main` at `b2f580dd` (2026-12-07). Nothing was
  built, flashed or measured. Each claim cites `file:line`. Paths are relative to `zephyr/modules/` unless they start
  with `zephyr/`, `tests/` or `docs/`.
- **Tests**: `tests/catalogue.json` (180 entries) and `tests/l0/*`, matched by their criteria and `covers` lists.
- **Terms**: *Shared resource*, *Interdependency* and *Configuration constraint* as in `GLOSSARY.md`.

## Results

| | Value |
|---|---|
| **Sum of setting risk pairs (N)** | **44**, in 16 setting rows (10 of them have pairs) |
| **Budgets at risk** | **6 of 9** |
| Torn-update pairs (reported apart, see S6) | 14 |
| Silent configuration constraints found along the way (not in N) | 8 |
| Setting rows with a catalogue test of the interdependency itself | **0** (every pair is a gap; single calls are often tested on their own) |

**Counting rule.**
- A **runtime writer** is a public call that a user can make after the resource is in use (critical task started,
  `spin.data.start()` done, or legs initialised), and that changes the resource.
- A **cached reader** is a module that copies the resource, or a value derived from it, at setup and does not read it
  again.
- **Risk pairs at a link** = runtime writers × cached readers at that link. A link whose writers all run at init only
  adds 0. Its readers are still listed, because they inherit the risk from the link above.
- Live readers add 0. One exception is a live read that is not atomic against its writer. Those pairs are counted apart
  as *torn-update pairs*, and the ticket's N leaves them out.

**What the count shows.** About half of N comes from three resources: the HRTIM period (12), the pins (11) and the
HRTIM timing-unit configuration (6). Each has one root cause. A rescale-on-change hook for the period, a pin-ownership
check, and a refusal of setters after `initUnit()` would close 29 of the 44 pairs. So the risk does not grow as module
pairs (≈ n²). It grows with the number of shared resources, and each resource has a small fix.

## Settings

Columns: **W-init** = writers at init only; **W-run** = runtime writers; **Readers** with **C** = cached (file:line)
or **L** = live; **Pairs**; **Test** = the catalogue test of the interdependency, or `gap` and the reason.

### S1. HRTIM master period and timing-unit periods (PWM frequency): 12 pairs

- **W-init**: `spin.pwm.initFixedFrequency`, `spin.pwm.initVariableFrequency` (`owntech_spin_api/zephyr/src/PwmHAL.cpp:184-199`),
  the first `spin.pwm.initUnit` (master init: `owntech_hrtim_driver/zephyr/src/hrtim.c:675-679`, `503-539`),
  `shield.power.initBuck/initBoost/initMode` (`owntech_shield_api/zephyr/src/Power.cpp:91`, `138`).
- **W-run (2)**: `spin.pwm.setFrequency` (`PwmHAL.cpp:475-482`, which calls `hrtim_change_frequency`, `hrtim.c:1640-1717`)
  and `shield.power.setFrequency` (`Power.cpp:603-627`).
- `hrtim_change_frequency` rewrites the master PER, each unit's PER, CMP1 (duty) and the phase shift (`hrtim.c:1669-1711`).
  It writes **nothing else**.

| Link (derived quantity) | Reader | C/L | Pairs | Test |
|---|---|---|---|---|
| period → critical-task period in µs (`source_hrtim`) | `createCritical` turns `task_period_us` into a master repetition count once (`owntech_task_api/zephyr/src/uninterruptible_synchronous_task.cpp:182-208`). The REP register keeps the count, so after `setFrequency` the task runs at *count × new period*, and `task_period` (`:206`) goes stale. | C | 2 | gap: L0-CTK-04, L0-PWM-12 and L0-TIM-03 run at one fixed frequency |
| period → repetitions between dispatches (`source_tim6`) | `startCritical(true)` computes `task_period / master_period_us` once (`uninterruptible_synchronous_task.cpp:244-254`) → `DataAPI::setRepetitionsBetweenDispatches` (`owntech_spin_api/zephyr/src/DataAPI.cpp:947-950`). TIM6 stays at its period, so after a frequency rise each dispatch gets more conversions than the count. | C | 2 | gap: L0-ADD-02 and L0-TKD-24 never change the frequency |
| repetitions → DMA buffer size (end of the Core#162 chain) | `data_dispatch_init`: buffer = repetitions × 4 (+ channels) (`owntech_spin_api/zephyr/src/data/data_dispatch.cpp:306-340`), `dma.cpp:136`. More conversions than the buffer between two dispatches are *silently lost* (the comment says so, `data_dispatch.cpp:309-314`). For TIM6, a rise above ×4 (less with a late dispatch) loses data. | C (writers are init only) | 0 (inherits) | gap |
| period → ADC trigger instant (TIMx CMP3) | `enableAdcTrigger` writes 0.06 × period or 100 (`PwmHAL.cpp:287-302`). `setAdcTriggerInstant` / `power.setTriggerValue` write ratio × period as an absolute count (`PwmHAL.cpp:304-313`, `Power.cpp:541-545`). Nothing rescales them. If the new period ≤ CMP3, **the trigger never fires**: the ADC stops, the dispatch delivers nothing, and safety keeps reading the last value (`owntech_safety_api/zephyr/src/safety_setting.cpp:302-303`). | C | 2 | gap: L0-PWM-11 checks CMP3 at one frequency; L0-PWM-08 checks only PER and CMP1 after `setFrequency` |
| period → Power duty clamp (`duty_min_user`, `duty_max_user`) | Computed at init (`hrtim.c:361-362`), read by `power.setDutyCycleRaw` (`Power.cpp:257-268`). `power.setFrequency` recomputes it (`Power.cpp:617-625`). `spin.pwm.setFrequency` does not. | C | 1 | gap |
| period → current-mode sawtooth step (TIMx CMP2 = period / 100) and the DAC slope | `hrtim_tu_init` (`hrtim.c:741-747`). `slopeCompensation` assumes 100 steps per period (`owntech_spin_api/zephyr/src/DacHAL.cpp:224-235`). Not rescaled, so the slope is wrong after a change. | C | 2 | gap: L0-IOM-10 checks registers at one frequency; L0-IOM-34 is a declared gap |
| period → current-mode duty limit (TIMx CMP1 = `duty_max_user`) | Set at init (`hrtim.c:733-737`). `hrtim_change_frequency` rewrites CMP1 from `pwm_conf.duty_cycle` (`hrtim.c:1683-1710`), which current mode never sets, so CMP1 may become 0. *Not verified on the bench.* | C | 2 | gap |
| period → `PowerAPI` frequency copy | `timer_frequency` changes only through `power.setFrequency` (`Power.cpp:615`). A later `power.initMode` of another leg calls `initVariableFrequency(timer_frequency)` (`Power.cpp:91`, `hrtim.c:914-932`) with the old value, so the new leg's period is computed from the stale frequency (`hrtim.c:806-808`). | C | 1 | gap |
| period → duty (CMP1), phase shift, `getPeriodUs` | Rescaled (`hrtim.c:1693-1710`) or read live (`PwmHAL.cpp:213-216`, `hrtim.c:945-964`) | L | 0 | L0-PWM-08 (duty kept) |

Not counted:
- `PwmHAL::period[]` is written (`PwmHAL.cpp:36`) and never read.
- `initFixed/VariableFrequency` called after init rewrites the frequency fields without touching the hardware
  (`hrtim.c:914-932`). The phase-shift "same frequency" test then reads them (`hrtim.c:1222-1227`). This is misuse of
  an init call, so it is not counted.

### S2. Master repetition counter and period-event callback (the critical task's interrupt): 4 pairs

- **W-init**: `task.createCritical(…, source_hrtim)` (`uninterruptible_synchronous_task.cpp:208`).
- **W-run**: `spin.pwm.setPeriodEvntRep(MSTR, n)` (`PwmHAL.cpp:337-340`), `spin.pwm.configurePeriodEvnt(MSTR, n, cb)`
  (`PwmHAL.cpp:320-325`, which **replaces** `user_callback`, `hrtim.c:1546-1550`), and `spin.pwm.disablePeriodEvnt(MSTR)`
  (`hrtim.c:1608-1610`).

| Reader | C/L | Pairs | Test |
|---|---|---|---|
| `startCritical(true)` reads REP once (`uninterruptible_synchronous_task.cpp:240-243`) → dispatch repetitions → DMA buffer size | C | 2 (setPeriodEvntRep, configurePeriodEvnt) | gap |
| TaskAPI assumes its proxy is the callback: `user_task_proxy` runs safety and the dispatch (`uninterruptible_synchronous_task.cpp:107-123`). `configurePeriodEvnt(MSTR)` silently removes safety, the dispatch and the user task. | C | 1 | gap |
| TaskAPI's `uninterruptibleTaskStatus` (`:58`) stays `running` after `disablePeriodEvnt(MSTR)` | C | 1 | gap: L0-PWM-12 drives the period event alone, with no critical task |

Not counted: `task.stopCritical()` also stops safety monitoring, because safety runs inside the proxy (`:109-111`).
That is a live dependency, not a cached one.

### S3. TIM6 (critical-task timer when `source_tim6`): 0 pairs

- **W-init**: `createCritical(…, source_tim6)` (`uninterruptible_synchronous_task.cpp:148-178`). It refuses while the
  task runs (`:141-143`).
- The ARR is applied at `timer_start` (`owntech_timer_driver/zephyr/src/stm32_timer_driver.c:274-275`). There is no
  public TIM6 writer: `TimerHAL` exposes TIM3 and TIM4 only.
- The drift against the HRTIM is counted in S1.
- Tests: L0-CTK-02..05, L0-TKD-02..05.

### S4. ADC triggering: HRTIM ADC-trigger routing and ADC trigger/sequence configuration: 3 pairs

- **W-init**:
  - `spin.pwm.setAdcTrigger`, `enableAdcTrigger`, `setAdcEdgeTrigger` (`PwmHAL.cpp:287-302`, `352-402`)
  - `spin.data.configureTriggerSource`, `configureDiscontinuousMode` (`DataAPI.cpp:391-452`)
  - `shield.sensors.enableDefaultSensors` (`owntech_shield_api/zephyr/src/Sensors.cpp:325-333`)
  - `power.initMode` (`Power.cpp:152-163`)
- **W-run**: the same `configureTriggerSource` and `configureDiscontinuousMode` called after `start()`, and
  `spin.pwm.setAdcTrigger` after `enableAdcTrigger`.
  - These have a live hardware effect: `spin.pwm.setAdcDecimation`, `setAdcTriggerPostScaler`, `power.setAdcDecim`
    (postscaler, `hrtim.c:1434-1438`), `disableAdcTrigger`, `spin.data.triggerAcquisition` (`DataAPI.cpp:154-166`).

| Reader | C/L | Pairs | Test |
|---|---|---|---|
| `adc_start()` applies the trigger source and DISCEN once (`owntech_adc_driver/zephyr/public_api/adc.c:185-241`). The setters only store (`adc.c:59-76`), so a call after `start()` is a silent no-op. | C | 2 | gap: L0-TKD-12/13 call the setters before `start()` |
| `hrtim_adc_trigger_en` copies the trigger number into ADCxR (`hrtim.c:1441-1451`). `setAdcTrigger` afterwards changes only the struct (`hrtim.c:1465-1469`). A later `disableAdcTrigger` then clears the *new* trigger and leaves the old one firing (`hrtim.c:1454-1463`). | C | 1 | gap: L0-PWM-11 runs the calls in order on one unit |
| The postscaler is per ADC trigger, so it is shared by every leg routed to that ADC. `power.setAdcDecim(leg)` changes its neighbours' rate. It only lowers conversions per dispatch, so no overflow. | L | 0 | L0-PWM-11 (registers) |

### S5. ADC channel set and ranks: 0 pairs

- **W-init**: `spin.data.enableAcquisition`, `shield.sensors.enableSensor`, `enableDefault*Sensors`.
- **Readers (C)**: the sequence in `adc_start` (`adc.c:156-174`), `enabled_channels_count` (`data_dispatch.cpp:290`),
  and the converted buffers sized at `start()` (`DataAPI.cpp:681-703`).
- Runtime writes are **refused** after `start()` (`DataAPI.cpp:473-474`).
- Test: L0-TKD-11.

### S6. Conversion parameters (gain, offset, NTC) per channel: 0 cached pairs, 14 torn-update pairs

- **W-run (7)**:
  - `spin.data.setConversionParametersLinear`, `setConversionParametersNtcThermistor`, `retrieveConversionParametersFromMemory`
  - `shield.sensors.setConversionParametersLinear`, `setConversionParametersNtcThermistor`, `retrieveParametersFromMemory`
  - `shield.sensors.setTwistSensorsUserCalibrationFactors`
- **Readers (L, in interrupt context, 2)**: the conversion in the critical task (`getValues`, `getLatestValue`,
  `peekLatestValue`, `convertValue`, all through `data_conversion_convert_raw_value`, `data/data_conversion.cpp:133-191`)
  and `safety_watch` (`safety_setting.cpp:302`).
- **Why the update is torn**:
  - Each setter switches the type first, then does `k_free` and `k_malloc` on the parameter array
    (`data_conversion.cpp:203-213`, `227-239`, `413-418`), from a thread.
  - A critical task (a zero-latency interrupt with `source_tim6`) can land in between. It then reads freed memory, or
    reads a 2-float array as the 4 NTC floats.
- **Test**: gap. L0-TKD-19/20 and L0-NVS-06 set the parameters with no task running.

### S7. DMA1 channels: 0 pairs

- ADC1–5 use DMA1 ch1–5, hard-coded (`data/dma.cpp:188-189`). RS485 uses DMA1 ch6 (TX) and ch7 (RX), also hard-coded
  (`owntech_communication/zephyr/src/Rs485.cpp:54-67`). Ch8 and DMA2 are free.
- **W-init**: `spin.data.start` / `task.startCritical(true)` (`dma_configure_adc_acquisition`, `dma.cpp:125-198`), and
  `communication.rs485.configure/configureCustom`.
- The two sets are disjoint, and no Zephyr driver in the tree requests DMA1. So there are 0 pairs. Any future
  `dma_request_channel` user collides with them silently.
- RS485 TX runs at `VERYHIGH` priority (`Rs485.cpp:277-279`); the ADC channels keep Zephyr's default.
- Tests: L0-COM-02 (channels). Gap: ADC and RS485 running together.

### S8. Interrupt vectors and priorities: 0 pairs (see budget B4)

- All are set at init:
  - HRTIM master IRQ 67 at priority 0 (`hrtim.c:37-41`, `1588-1594`)
  - Timing-unit IRQs 68–72 and 74 at priority 0 (`hrtim.c:1530-1536`)
  - TIM6 with `IRQ_ZERO_LATENCY` (`stm32_timer_driver.c:111-122`)
  - RS485 RX on DMA1 ch7, IRQ 17, `IRQ_DIRECT_CONNECT(…, IRQ_ZERO_LATENCY)` (`Rs485.cpp:314`)
- No public call changes a priority at runtime.

### S9. HRTIM synchronisation (SYNCIN / SYNCOUT, master reset on sync): 1 pair

- **W-run**: `communication.sync.initMaster` and `initSlave` (`owntech_communication/zephyr/src/SyncCommunication.cpp:35-95`).
  Neither has an init guard. `initMaster` stops and restarts timer A (`:37`, `:57`). `initSlave` stops the master and
  makes it reset on the sync input (`:62-69`, `:94`).

| Reader | C/L | Pairs | Test |
|---|---|---|---|
| `hrtim_PeriodicEvent_en(MSTR)` picks the REP interrupt or the SYNC interrupt from `GetSyncInSrc` once, at `startCritical` (`hrtim.c:1575-1586`). After an `initSlave` that comes later, the critical task keeps firing on REP and does not follow the sync pulse. | C | 1 | gap: L0-COM-10 (registers only); L0-COM-31 blocked (needs a second Spin) |
| `_hrtim_callback` reads SYNCIN / SYNCOUT on each interrupt (`hrtim.c:399-426`) | L | 0 | — |

### S10. Pins (GPIO mode and alternate function): 11 pairs

- **W-run**: `spin.gpio.configurePin`, which reaches any pin by Spin number or STM32 name
  (`owntech_spin_api/zephyr/src/GpioHAL.cpp:40-48`, `101-160`). Core has no pin-ownership check.
- **W-run, not counted**: the safety trip sets the PWM pins as GPIO outputs (`safety_setting.cpp:114-142`). That is a
  latched trip by design.
- **Readers (C)**: 11 peripherals that set their pins once and assume them:
  1. HRTIM outputs (`hrtim.c:778-793`)
  2. ADC analog inputs (pinctrl, `zephyr/boards/owntech/spin/spin.dts:238-250`)
  3. DAC1 OUT1 PA4 and DAC2 OUT1 PA6 (`DacHAL.cpp:146`, `spin.dts:289-291`)
  4. Comparator inputs PA1 and PC1 (`owntech_comparator_driver/zephyr/src/comparator_driver.c:45-74`)
  5. RS485 DE on PB14 (`Rs485.cpp:199-225`)
  6. Sync PB1, PB6 and PB2 (`SyncCommunication.cpp:44-92`)
  7. USART1
  8. TIM3 and TIM4 encoder pins (`spin.dts:194-212`)
  9. LED PA5 (`owntech_spin_api/zephyr/src/LedHAL.cpp:43`)
  10. NGND (`owntech_ngnd_driver/zephyr/src/owntech_ngnd_driver.c:51`)
  11. Analog-bus PC4 (`owntech_communication/zephyr/src/AnalogCommunication.cpp:45-48`)
- **Pairs**: 1 × 11 = 11.
- **Test**: gap. L0-IOM-03/04 drive free pins only.
- **Static conflicts (configuration constraints, not in N)**:
  - PB6 is claimed three times: sync-slave SCIN (`SyncCommunication.cpp:84-91`, AF12), USART1 TX (L0-IOM-14 sees TX
    on PB6) and TIM4 encoder CH1 (`spin.dts:194-199`, which also takes PB7).
  - PA6 is both ADC2_IN3 and DAC2_OUT1 in the same board file (`spin.dts:247`, `291`).

### S11. DAC channels: 5 pairs (3 uncertain)

- **DAC2 ch1**:
  - Boot writes 2048 (`owntech_spin_api/zephyr/src/hardware_auto_configuration.cpp:76-85`). The test plan calls this
    "relied-on behaviour R2" (`tests/l0/target_io/README.md:28`).
  - **W-run**: `communication.analog.init` (sets 0), `communication.analog.setAnalogCommValue`
    (`AnalogCommunication.cpp:41-66`), `spin.dac.setConstValue(2, …)` and `initConstValue(2)` (`DacHAL.cpp:48-98`).
  - **Reader (C)**: whatever relies on 2048 at boot. The code does not name it. With three writers that makes 3 pairs,
    *uncertain*.
- **DAC1 and DAC3 ch1**:
  - The current-mode sawtooth comes from `power.initMode` (`Power.cpp:168-187`, `DacHAL.cpp:100-198`).
  - **W-run**: `spin.dac.setConstValue(1|3, 1, …)` and `initConstValue(1|3)`.
  - **Reader (C)**: the current-mode loop configured once (comparator threshold). 2 pairs.
- **Test**: gap. L0-IOM-02, L0-DAC-03/04 and L0-IOM-08/10 check each writer alone.

### S12. HRTIM timing-unit configuration applied by `initUnit` (mode, modulation, convention, EEV, ADC edge, dead-time prescaler): 6 pairs

- **W-run**: setters that are accepted after `initUnit` but only change the struct:
  - `spin.pwm.setModulation` (`hrtim.c:861-864`)
  - `setSwitchConvention` (`:871-875`)
  - `setMode` (`:1046-1049`)
  - `setEev` (`:1056-1059`)
  - `setAdcEdgeTrigger` (`:1476-1480`)
  - plus `setDeadTime` / `power.setDeadTime`, which writes the hardware but with the dead-time prescaler fixed at init
    (`hrtim.c:1092`, `1250-1347`), so a longer dead time is clamped silently at 511 steps.
- **Reader (C)**: the hardware configuration made by `hrtim_tu_init` (`hrtim.c:667-771`). Several live readers then
  disagree with the hardware:
  - `getPeriodUs` doubles after `setModulation(UpDwn)` (`hrtim.c:952-964`).
  - `hrtim_output_hot_swap` uses the new convention while the hardware keeps the old one (`hrtim.c:1719-1745`). Near
    duty 0 or 1 the outputs can come out inverted.
- **Pairs**: 6 × 1 = 6.
- **Test**: gap. L0-PWM-14/17 call them before `initUnit` only; L0-HRI-04/05 re-init.

### S13. HRTIM compare registers used across units: 2 pairs

- A TIMB phase shift needs TIMA CMP2 free and TIMA left-aligned. Otherwise it silently falls back to the master reset,
  i.e. 0° (`hrtim.c:1182-1198`).
- Current mode on PWMA takes CMP2 for the DAC step (`hrtim.c:741-747`).
- **W-run**: `spin.pwm.setPhaseShift`, `power.setPhaseShift`.
- **Reader (C)**: PWMA's CMP2 use, fixed at its `initUnit`. 2 pairs.
- **Test**: gap. L0-PWM-09/10 run with PWMA in voltage mode.

### S14. Data-dispatch mode and buffers: 0 pairs

- `setDispatchMethod` and `setRepetitionsBetweenDispatches` are private: friends only (`owntech_spin_api/zephyr/src/DataAPI.h:105-107`, `707-732`).
- `spin.data.stop/start` while the task runs is guarded by `dispatch_ready` (`data_dispatch.cpp:101-103`, `223-235`, `384-385`).
- Tests: L0-TKD-22, L0-ADD-05.

### S15. HRTIM burst mode: 0 pairs

- **W-run**: `spin.pwm.initBurstMode/setBurstMode/startBurstMode/stopBurstMode/deInitBurstMode` (`hrtim.c:1350-1406`).
- The burst counts PWM periods, live.
- **Note**: `burst_clk` is never assigned, so the burst clock is the reset value. The loop writes one global field six
  times (`hrtim.c:1360-1365`). Idle mode is set on **every** unit's outputs, so a burst idles all legs.
- Test: L0-PWM-13 (registers).

### S16. Other exclusive owners: 0 pairs

- **TIM3 and TIM4 encoders**: `spin.timer.startLogIncrementalEncoder` (`owntech_spin_api/zephyr/src/TimerHAL.cpp:40-106`).
  Test: L0-IOM-12/22.
- **USART1**: `spin.uart.usart1Init`, `usart1WriteChar` (`UartHAL.cpp:79-124`).
- **LPUART1**: `spin.uart.usart1SwapRxTx` swaps **LPUART1**, not USART1 (`UartHAL.cpp:126-131`). The O2 shield also
  swaps LPUART1 at boot (`hardware_auto_configuration.cpp:200-206`). Test: L0-IOM-13..15/21.
- **USART3**: RS485 (`Rs485.cpp:162-236`). Test: L0-COM-02..06.
- **COMP1/COMP3**: `spin.comp.initialize`. Test: L0-IOM-11.
- **LED**: `spin.led.*`. **NGND**: `shield.ngnd.turnOn/turnOff`. Both are GPIO, counted in S10.
- **NVS partition**: `spin.metaData.*`, `store/retrieve…FromMemory`, `safety.storeThreshold/retrieveThreshold`.
  Writes return errors (not silent). Test: L0-NVS-02..16.
- **CAN (ThingSet)**: `communication.can.*` set fields read live. Disabled by default (`zephyr/prj.conf`). Test:
  L0-COM-30, a declared gap.

### Settings summary

| Row | Resource | Pairs |
|---|---|---|
| S1 | HRTIM period / PWM frequency (and derived: task period, dispatch repetitions, DMA buffer, CMP3, duty clamp, sawtooth) | 12 |
| S2 | Master repetition counter and period-event callback | 4 |
| S3 | TIM6 | 0 |
| S4 | ADC triggering (HRTIM routing, ADC trigger and DISCEN) | 3 |
| S5 | ADC channel set and ranks | 0 |
| S6 | Conversion parameters | 0 (+14 torn) |
| S7 | DMA1 channels | 0 |
| S8 | Interrupt vectors and priorities | 0 |
| S9 | HRTIM synchronisation | 1 |
| S10 | Pins | 11 |
| S11 | DAC channels | 5 |
| S12 | Timing-unit configuration applied by `initUnit` | 6 |
| S13 | HRTIM compare registers across units | 2 |
| S14 | Data-dispatch mode and buffers | 0 |
| S15 | Burst mode | 0 |
| S16 | Exclusive owners (TIM3/4, USART1, LPUART1, USART3, COMP, NVS, CAN) | 0 |
| | **Total N** | **44** |

## Budgets

| # | Budget | Users | Share grows with a runtime parameter | Margin check | At risk |
|---|---|---|---|---|---|
| B1 | **Heap**, `CONFIG_HEAP_MEM_POOL_SIZE=4096` (`zephyr/prj.conf:8`) | (a) conversion parameters for **all 5 × 19 channels** at `start()` (`data_conversion.cpp:90-107`, ≈ 95 × 16 B ≈ 1.5 KB, estimate); (b) DMA buffer per ADC, 2 B × (repetitions × 4 + channels) (`data_dispatch.cpp:154`, `316`); (c) channel double buffers, 2 × 32 × 2 B per channel (`:174-188`); (d) converted values, channels × 32 × 4 B per ADC (`DataAPI.cpp:692`); (e) the sensor list (`Sensors.cpp:810`); (f) transient NVS buffers (`safety_setting.cpp:385`, `432`; `data_conversion.cpp:324`, `385`); (g) the user | (b) grows with critical-task period / PWM period. `source_hrtim` allows up to 256 repetitions (≈ 2 KB per ADC). `source_tim6` allows up to 6553 µs / 5 µs = 1310 repetitions (≈ 10 KB per ADC). (c) and (d) grow with enabled channels. | Graceful failure only: the ADC is left out with a printk (`data_dispatch.cpp:345-355`, `DataAPI.cpp:695-701`), checked by L0-ADD-05/06. No headroom check. The test firmwares raise the heap to 16 KB and 24 KB because the default does not fit (`tests/firmware/task_data/app.conf:4-5`, `tests/firmware/data_pins/app.conf:1-3`). | **yes** |
| B2 | **Stacks**: main 2048 and system workqueue 2304 (`zephyr/prj.conf:28-29`); background tasks 1024 each, up to 3 (`owntech_task_api/zephyr/Kconfig:15-24`; `prj.conf:129` comments 512); safety error thread 512 (`uninterruptible_synchronous_task.cpp:40-46`); **ISR stack** (Zephyr default, not set) | The ISR stack carries the critical task: user code, safety and the dispatch. TIM6 is zero-latency, so it nests on top of any other interrupt. The background stacks carry user code. | User critical-task and background code size; nesting depth | None: no `CONFIG_HW_STACK_PROTECTION`, `THREAD_ANALYZER` or stack sentinel in `prj.conf` | **yes** |
| B3 | **CPU per critical-task period** | Interrupt entry and exit; `safety_task` (loops over all DT sensors and converts each watched one, `safety_setting.cpp:294-318`); `doFullDispatch` (∝ conversions per dispatch, `data_dispatch.cpp:421-456`); the user task; the sync-master pulse with `k_busy_wait(1)` in **every** critical interrupt (`hrtim.c:411-421`) | Watched-sensor count (`safety.setChannelWatch`); conversions per dispatch (task period / PWM period, channels); task period itself | L0-TIM-02/03/04 compare cost against a reference (regression); L0-ADD-07 is INFO. Nothing checks that the sum fits the period, and there is no overrun detection at runtime. | **yes** |
| B4 | **IRQ latency at the top priority level** | TIM6 critical task (zero-latency); RS485 RX DMA callback running the **user function** at zero-latency, same level (`Rs485.cpp:112-120`, `314`); HRTIM master and unit period events at priority 0 with user callbacks (`hrtim.c:1501-1537`); DMA1 ch1–5 interrupts in `on_dma_interrupt` dispatch | RS485 callback length and frame rate; number and rate of unit period events | L0-TIM-05 (HRTIM source, nothing else running) and L0-TKD-05 measure the critical task alone. Gap: no test with RS485 or unit events active. | **yes** |
| B5 | DMA1 channels and bandwidth | ADC1–5 (ch1–5), RS485 (ch6–7) | ADC rate grows with PWM frequency; RS485 ≤ 10.6 Mbaud | None, but there is headroom: a few MB/s against the bus. Channels are disjoint (S7). | no |
| B6 | **ADC conversion time per trigger** | Conversions per trigger × ≈ 0.6 µs (12.5-cycle sampling at PCLK/4, `owntech_adc_driver/zephyr/src/adc_core.c:427-430`, `450-451`; the comment above it still describes 92.5 cycles) must fit PWM period × decimation | PWM frequency (`setFrequency`); channels per trigger (DISCEN off by default for `spin.data` users, `adc.c:49`) | None. An overrun blocks the DMA requests until the next restart (`adc_core.c:247-252`). | **yes** |
| B7 | Static RAM (.data/.bss: stacks, application buffers such as the micro-verter scope buffer) | Every module and the application | Application buffer sizes (build time) | The linker fails the build on overflow; nothing reports the headroom left to the heap and stacks | no (see uncertainties) |
| B8 | NVS flash partition | Metadata, conversion parameters, safety thresholds | Number of stored entries | L0-NVS-07 shows space falling. Writes return an error when full. | no |
| B9 | CPU outside the critical task (background) | DMA interrupts in `on_dma_interrupt` mode (one per buffer half: rate ∝ PWM frequency / channels); USART1 and RS485 ISRs; busy-looping background tasks at priority 14 (`owntech_task_api/zephyr/src/asynchronous_tasks.cpp:41-53`); USB and console | PWM frequency, channel count | L0-ADD-07 INFO only | **yes** |

**Budgets at risk: 6 of 9** (B1, B2, B3, B4, B6, B9).

## Silent configuration constraints found along the way (not in N)

These are init-time limits that are neither refused nor documented. They are listed because they end the same chains.

1. **Dispatch sizing assumes one conversion per PWM period per ADC.** The buffer holds repetitions × 4 conversions
   (`data_dispatch.cpp:44-45`, `316`). With DISCEN off (the `spin.data` default, `adc.c:49`) and ≥ 4 channels on a
   PWM-triggered ADC, or `EdgeTrigger_Both`, one dispatch exceeds the buffer. Whole buffer turns are lost every
   dispatch with no message. `shield.sensors.enableDefaultSensors` avoids it by setting DISCEN 1 on ADC1 and ADC2
   (`Sensors.cpp:333-334`). L0-ADD-02 tests only that case.
2. **Master period in whole µs.** `hrtim_period_Master_get_us` truncates period × 184 ps × prescaler to an integer
   (`hrtim.c:44`, `945-950`). At 150 kHz (6.67 µs) it returns 6. `createCritical(120 µs)` then sets 20 periods, which
   is 133 µs. The 184 ps constant also ignores the real APB2 clock that the period is computed from (`hrtim.c:273-288`).
3. **`power.initMode` writes the ADC decimation before routing the trigger** (`Power.cpp:154-160`). The postscaler
   lands on the unit's default trigger (`hrtim.c:103-104`: PWMA → ADCTRIG_3, PWMC → ADCTRIG_1), not on the trigger it
   gets next. On Twist (PWMA → ADC_1, PWMC → ADC_2, `zephyr/boards/shields/twist/twist_v1_4_1.overlay:26-47`), the two
   legs' overlay decimations land swapped. This is harmless while both are 1.
4. **TIMB phase shift needs TIMA left-aligned and TIMA CMP2 free**, otherwise 0° with no message (S13).
5. **PB6** is shared by sync-slave SCIN, USART1 TX and the TIM4 encoder; **PA6** by DAC2_OUT1 and ADC2_IN3 (S10).
6. **DMA channel numbers are hard-coded** in two modules (S7).
7. **Setters that only take effect at `initUnit`** are accepted at any time (S12).
8. **Safety only runs inside the critical-task proxy** (`uninterruptible_synchronous_task.cpp:107-113`). No critical
   task means no safety, and nothing says so.

## Coverage: every public call that writes a hardware resource

| Public call(s) | Row |
|---|---|
| `spin.pwm.initFixedFrequency`, `initVariableFrequency`, `setFrequency`; `shield.power.setFrequency` | S1 |
| `spin.pwm.initUnit`; `shield.power.initMode/initBuck/initBoost` | S1, S4, S10, S11, S12 |
| `spin.pwm.setDutyCycle`, `setDutyCycleRaw`; `shield.power.setDutyCycle`, `setDutyCycleRaw`, `setDutyCycleMin/Max(Raw)` | S1 (live / clamp) |
| `spin.pwm.setPhaseShift`; `shield.power.setPhaseShift` | S1 (rescaled), S13 |
| `spin.pwm.setModulation`, `setSwitchConvention`, `setMode`, `setEev`, `setAdcEdgeTrigger`, `setDeadTime`; `shield.power.setDeadTime` | S12 |
| `spin.pwm.startDualOutput`, `stopDualOutput`, `startSingleOutput`, `stopSingleOutput`; `shield.power.start/stop` | S10 (output enable on HRTIM pins), S12 |
| `spin.pwm.setAdcTrigger`, `enableAdcTrigger`, `disableAdcTrigger`, `setAdcDecimation`, `setAdcTriggerPostScaler`, `setAdcTriggerInstant`; `shield.power.setAdcDecim`, `setTriggerValue` | S4, S1 (CMP3) |
| `spin.pwm.configurePeriodEvnt`, `enablePeriodEvnt`, `disablePeriodEvnt`, `setPeriodEvntRep` | S2 (MSTR), B4 (units) |
| `spin.pwm.initBurstMode`, `setBurstMode`, `startBurstMode`, `stopBurstMode`, `deInitBurstMode` | S15 |
| `task.createCritical`, `startCritical`, `stopCritical` | S1, S2, S3, S7, S8 |
| `task.createBackground`, `startBackground`, `stopBackground` | B2, B9 |
| `spin.data.enableAcquisition`; `shield.sensors.enableSensor`, `enableDefault*Sensors` | S5, S4 |
| `spin.data.configureTriggerSource`, `configureDiscontinuousMode`, `triggerAcquisition`; `shield.sensors.triggerTwistTempMeas` | S4 |
| `spin.data.start`, `stop` | S7, S14, B1 |
| `spin.data.setConversionParameters*`, `retrieveConversionParametersFromMemory`; `shield.sensors.setConversionParameters*`, `retrieveParametersFromMemory`, `setTwistSensorsUserCalibrationFactors` | S6 |
| `spin.data.storeConversionParametersInMemory`; `shield.sensors.storeParametersInMemory`; `spin.metaData.set*`, `clearAllMetaData`; `safety.storeThreshold`, `retrieveThreshold` | S16 (NVS), B8 |
| `spin.dac.initConstValue`, `setConstValue`, `currentModeInit`, `slopeCompensation`; `shield.power.setSlopeCompensation`; `communication.analog.init`, `setAnalogCommValue` | S11, S1 (sawtooth) |
| `spin.comp.initialize` | S16, S10 |
| `spin.gpio.configurePin`, `setPin`, `resetPin`, `togglePin`, `writePin`; `spin.led.*`; `shield.ngnd.*`; `shield.power.connect/disconnectDriver`, `connect/disconnectCapacitor`; `shield.sensors.setOwnverterTempMeas` | S10 |
| `spin.timer.startLogIncrementalEncoder` | S16 |
| `spin.uart.usart1Init`, `usart1WriteChar`, `usart1SwapRxTx` | S16, S10 |
| `communication.rs485.configure`, `configureCustom`, `startTransmission`, `turnOn/OffCommunication` | S7, S8, S16, B4 |
| `communication.sync.initMaster`, `initSlave` | S9, S10, B3 |
| `communication.can.set*` | S16 |
| `safety.initShield`, `setChannelWatch`, `setChannelThreshold*`, `setChannelReaction`, `enable/disableSafetyApi` (software settings; the trip drives pins) | S10 (trip), B3 |

## Uncertainties

- **S1, current-mode CMP1 going to 0** after `setFrequency`. The code path is clear (`hrtim.c:1683-1710`). Whether the
  output then really stops needs the bench.
- **S11, DAC2 at 2048 at boot** is called "relied-on" by the test plan. The code does not name the module that relies on
  it, so the 3 DAC2 pairs are counted on that basis alone.
- **B1 heap figures** are estimates. Zephyr's `sys_heap` chunk overhead per `k_malloc` was not measured. The direction
  is not in doubt: the repo's own test firmwares raise the heap 4–6×.
- **B7, the micro-verter scope buffer**: the ticket cites it, but the application is not in this repository. If it
  overflowed at runtime rather than at link time, B7 should count as at risk, giving 7 of 9.
- **Counting choices**:
  - Pins count one writer × 11 peripheral readers (11 pairs). Counting only pin conflicts that exist in the tree would
    give 2 static constraints and 0 pairs.
  - The 14 torn-update pairs (S6) are not in N. Adding them gives 58.
- **Not read in depth**: ThingSet CAN internals (`thingset_can.c`), `MetaDataAPI.cpp`, `nvs_storage.c` and the Zephyr
  DMA driver's priority defaults.

## Side findings (outside the inventory)

- `Rs485Communication::configure` calls `init_usrBaudrate(10625000)` after the speed `switch`, so the speed argument is
  overridden (`owntech_communication/zephyr/src/Rs485Communication.cpp:38-53`). L0-COM-03 should show it.
- `adc_remove_channel` shifts with index `i` instead of `j` (`adc.c:103-105`). Only the private `DataAPI::disableChannel`
  reaches it.
- `hrtim_change_frequency` computes `(f_hrtim % f) * (32 / f)`, where `32 / f` is 0, so the remainder term is dropped
  (`hrtim.c:1669-1672`; `_period_ckpsc` does it right at `hrtim.c:287`). The error is up to 31 counts.
