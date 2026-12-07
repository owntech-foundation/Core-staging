# Configuration constraints inventory (docs and code)

Question (#99): which **configuration constraints** does Core have, and how many are **silent**? A configuration choice is made at build time (shield overlay, `app.overlay`, Kconfig) or at init time (a mode passed to an init call). A constraint is a limit that one choice puts on another (GLOSSARY: *Configuration constraint*). Its state is **refused** (a build error, a runtime assert, or an error return), **documented**, **tested**, or **silent**.

Date: 2026-12-07. Repository state: Core-staging `main` at `b2f580dd`.

**How to read the citations.** A `path:line` citation points to this repository at `b2f580dd`. Paths are short:
- `hrtim.c` = `zephyr/modules/owntech_hrtim_driver/zephyr/src/hrtim.c`
- `PwmHAL.*`, `DataAPI.*`, `DacHAL.cpp` = `zephyr/modules/owntech_spin_api/zephyr/src/`
- `data_dispatch.cpp`, `dma.cpp` = `zephyr/modules/owntech_spin_api/zephyr/src/data/`
- `Power.*`, `power_init.*`, `Sensors.*` = `zephyr/modules/owntech_shield_api/zephyr/src/`
- `usync.cpp` = `zephyr/modules/owntech_task_api/zephyr/src/uninterruptible_synchronous_task.cpp`
- `TaskAPI.*` = `zephyr/modules/owntech_task_api/zephyr/public_api/`
- `adc.c` = `zephyr/modules/owntech_adc_driver/zephyr/public_api/adc.c`
- `safety_setting.cpp` = `zephyr/modules/owntech_safety_api/zephyr/src/safety_setting.cpp`
- `power-leg.yaml`, `shield-sensors.yaml` = `zephyr/dts/bindings/`
- `comparator_driver.c` = `zephyr/modules/owntech_comparator_driver/zephyr/src/comparator_driver.c`; `SyncCommunication.*` = `zephyr/modules/owntech_communication/zephyr/src/`; `spin_header.dtsi` = `zephyr/boards/owntech/spin/spin_header.dtsi`
- `ll_hrtim.h` = `stm32g4xx_ll_hrtim.h` in the hal_stm32 module of the PlatformIO package `framework-zephyr` 3.40402.0.

Tests are cited by catalogue id (`tests/catalogue.json`).

**Inference** marks a conclusion drawn from reading the code that no test or measurement confirms. **Estimate** marks a number computed here. Nothing in this document was built, flashed or measured.

**How a state is chosen.** Each constraint gets one state, the strongest that applies, in this order: refused > tested > documented > silent. "Documented" means that a user doc (`docs/*.md`), the API header or the binding description states the limit. A comment inside a `.c`/`.cpp` file does not count. "Tested" means that a catalogue criterion checks the limit itself, not only the nominal path.

---

## 0. Key conclusions

1. **66 constraints in total: 12 refused, 7 tested, 9 documented, 38 silent.** More than half are silent. Most of the silent ones are in the HRTIM driver (current mode, phase shift, frequency change), in the ADC trigger path between `spin.pwm` and `spin.data`, and in the shield-sensor overlay (`default-adc`, `default-order`).
2. **The ADC trigger routing has three silent defects that the shipped overlays happen to avoid** (inference):
   - `setAdcTrigger(…, ADC_3/4/5)` writes a source code meant for triggers 1–4 into the field of triggers 5/7/9. The hardware then masks it to *Master compare 1* (C24).
   - Two units given the same ADC overwrite each other's trigger source (C25).
   - The decimation is stored per HRTIM ADC trigger, not per unit. `PowerAPI::initMode` sets the decimation *before* it moves the unit to its ADC, so on Twist each leg's `default-adc-decim` lands on the other leg's ADC (C27). All shipped overlays use `default-adc-decim = <1>`, which hides it.
3. **Current mode is the least protected mode.** It silently forces left-aligned modulation (C01, the known `hrtim.c:683`). Only EEV4/EEV5 have a source, but `setEev` accepts EEV1–9 and four units default to EEV1 (C03). `setDutyCycle` overwrites the duty-max comparator (C04). `setFrequency` rewrites CMP1 from a duty that current mode never sets, and leaves the DAC step stale (C05).
4. **A frequency change re-scales the duty and the phase, but nothing else.** The ADC trigger compare is not re-scaled (C19). A `source_hrtim` critical task changes period with the PWM (C20). `PowerAPI::getFrequency()` reports a value that was refused (C21). No upper limit is checked (C17).
5. **The data dispatch is safe as configured by `enableDefaultSensors()` (discontinuous mode, one conversion per trigger), and only then.** The DMA buffer used by the critical task holds 4 × *repetitions* samples, whatever the channel count. With more than 4 conversions per PWM period on one ADC, samples are lost at every dispatch, silently (C37). The "opposition method" (moving sensors between ADC_1 and ADC_2 in `app.overlay`) does not break the dispatch arithmetic itself. It breaks `enableDefaultSensors()`: colliding or missing `default-order` values drop sensors without an error (C50, C51). It also breaks the ADC_1/ADC_2 pairing that a code comment assumes (C51).
6. **19 places where the docs and the code disagree** (§3). Four of them were already filed as catalogue known failures (#39, #42). The others are new. The most consequential:
   - the binding's current-pin table swaps PA1 and PC1 (C49);
   - `spin_pwm.md` says dead time "can be changed before/after init", and its 400 ns example is clamped to about 375 ns (C22);
   - `spin_dataAPI.md` miscounts the post-scaler by one (C29);
   - `sensor-conv-type` and `min-frequency` are "optional" in the bindings but required by the code (C45, C54).
7. **About 20 of the silent constraints can simply become refused** (a build assert or an error return; §4.1). **12 option groups need pairwise L0 builds**, because both choices are legal and the constraint is about how they behave together (§4.2).

---

## 1. Constraint table

Columns:
- **Options**: the configuration choices involved.
- **What breaks or is assumed**: the effect, with the code that causes it.
- **State**: refused, documented, tested or silent.
- **Evidence**: the doc and test that support the state.
- **D**: ✗ marks a doc/code disagreement, listed in §3.

### 1.1 PWM (HRTIM driver, `spin.pwm`, `PwmHAL`)

| ID | Options | What breaks or is assumed | State | Evidence | D |
|---|---|---|---|---|---|
| C01 | `setMode(CURRENT_MODE)` × `setModulation(UpDwn)` / overlay `default-modulation = "UpDwn"` | `hrtim_tu_init` overwrites the modulation with `Lft_aligned` (`hrtim.c:681-685`). `getModulation()` then returns `Lft_aligned`, and the binding's default `UpDwn` has no effect. | silent | `PwmHAL.h:105-112`, `:216-224` say nothing. L0-PWM-17 checks SET/RST sources, not UDM. | |
| C02 | `CURRENT_MODE` × switch convention `PWMx2` (boost) | Current mode is wired for buck only (`Power.cpp:116`). The Spin API accepts `setSwitchConvention(PWMx2)` with current mode. `initBuck(…, CURRENT_MODE)` on a leg with `pwm-x1-high = <0>` (Twist v1.2.0 LEG1) passes `PWMx2` (`Power.cpp:848-852`). | documented | `shield_introduction.md:67`; `Power.h:337-354` (`initBoost` has no mode argument). Spin API: not documented. | |
| C03 | `CURRENT_MODE` × `setEev(EEV1…EEV9)` / default EEV | Only EEV4 (COMP1) and EEV5 (COMP3) get a source (`hrtim.c:448-480`). The default EEV is EEV1 for PWMB, PWMD, PWME, PWMF (`hrtim.c:115-116`). Current mode on those units without `setEev(EEV4/5)` has no comparator reset: only the CMP1 duty limit ends the pulse (inference). | silent | `PwmHAL.h:238-246` lists EEV1–EEV9 as valid. L0-PWM-17 uses PWMD + EEV5 only. | ✗ |
| C04 | `CURRENT_MODE` × `setDutyCycle` / `setDutyCycleRaw` / `PowerAPI::setDutyCycle` | In current mode CMP1 holds the duty maximum (`hrtim.c:732-737`). `hrtim_tu_cmp_set` silently refuses CMP1 in current mode (`hrtim.c:966-980`), but `hrtim_duty_cycle_set` writes CMP1 directly (`hrtim.c:1148`). A duty call therefore moves the current-mode duty limit. A near-full duty also swaps the outputs (`hrtim.c:1149-1151`). | silent | No doc says which duty calls are allowed in current mode. | |
| C05 | `CURRENT_MODE` × `setFrequency` | `hrtim_change_frequency` rewrites CMP1 from `pwm_conf.duty_cycle` (`hrtim.c:1709-1710`). Current mode never sets that field (it is 0 after `hrtim_init_default_all`, `hrtim.c:578`), so the duty limit becomes 0 (inference). The DAC step compare CMP2 = period/100 (`hrtim.c:741-747`) is not re-scaled. | silent | Not documented. Not tested. | |
| C06 | PWMB phase shift × PWMA modulation / PWMA mode | PWMB is shifted with TIMA CMP2. When PWMA is `UpDwn`, or PWMA's CMP2 is in use (current mode), PWMB silently falls back to the master-period reset, i.e. 0° (`hrtim.c:1181-1197`). The code comment at `hrtim.c:1189-1190` says the opposite condition ("not center-aligned"). | silent | `PwmHAL.h:199-212` gives no restriction. L0-PWM-09 shifts PWMB with PWMA left-aligned only. | ✗ |
| C07 | `setPhaseShift(PWMA, …)` / overlay `default-phase-shift` on a PWMA leg | TIMA is the phase reference. The call is ignored (`hrtim.c:1157-1163`). | tested | `PwmHAL.h:210-211`, `spin_pwm.md:199`; L0-PWM-10. The binding (`power-leg.yaml:148`) does not mention the exception. | |
| C08 | `setAdcEdgeTrigger` × modulation, × init order | The roll-over mode is written only in `hrtim_tu_init`, and only for `UpDwn` (`hrtim.c:686-694`). In left-aligned mode, or after `initUnit`, the call only updates the struct. | documented | `PwmHAL.h:373-382`, `spin_dataAPI.md:289`, `power-leg.yaml:114`. L0-PWM-14 checks the getter only. | |
| C09 | `setModulation`, `setSwitchConvention`, `setMode`, `setEev`, `setAdcEdgeTrigger` × called after `initUnit` | The setters write the struct only (`PwmHAL.cpp:163-182`, `:352-362`, `:430-458`; `hrtim.c:861-864`, `:1046-1059`). Nothing changes until `initUnit` runs again. | documented | "must be called BEFORE" in `PwmHAL.h:110`, `:126`, `:222`, `:244`, `:380`. Re-init: L0-HRI-02…05. | |
| C10 | `UpDwn` × period, frequency, re-init | An up-down counter runs at twice the switching frequency. The unit period is half the master period (`hrtim.c:795-808`), and `getPeriod()` returns that half period, so raw duty values do not mean the same thing in the two modulations. The frequency used to double at each re-init (Core#172, fixed). | tested | L0-HRI-02…05, L0-PWM-14 (UDM, PERAR). | |
| C11 | `UpDwn` × `setAdcTriggerInstant(f)` | CMP3 = f × (counter period) (`PwmHAL.cpp:304-312`). In `UpDwn`, f = 0.5 is reached at 25 % (counting up) or 75 % (counting down) of the switching period, not at half of it (inference). | silent | `spin_dataAPI.md:244` says 0.5 is "halfway through the switching period". | ✗ |
| C12 | `enableAdcTrigger` × `setAdcTriggerInstant` (order) | `enableAdcTrigger` writes its own CMP3 (6 % of the period in `UpDwn`, 100 counts in left-aligned; `PwmHAL.cpp:287-302`). An instant set earlier is overwritten. | silent | `PwmHAL.h:347-370` gives no order. L0-PWM-11 uses enable-then-instant only. | |
| C13 | Modulation × duty endpoints | In `UpDwn`, a compare closer to the period than the hardware minimum reverses the outputs, so it is rounded up to full duty (`hrtim.c:1137-1145`). | tested | L0-PWM-15, L0-PWM-16 (Core#166/#167). | |
| C14 | `initFixedFrequency` / `initVariableFrequency` / overlay `default-frequency`, `min-frequency` × hardware range | A period or prescaler out of range trips `assert` (`hrtim.c:326-328`). `CONFIG_ASSERT=y` (`zephyr/prj.conf:35`), so the board stops (k_panic). | refused | Prescaler table `PwmHAL.h:508-529`. `spin_pwm.md:17` claims "650 Hz to 1 GHz". *Estimate*: the left-aligned maximum is 5.44 GHz / 96 ≈ 57 MHz. | ✗ |
| C15 | `initFixedFrequency(f)` × `setFrequency(< f)` | Refused: `printk` only, no return code, frequency unchanged (`hrtim.c:1643`, `:1714-1716`). | tested | `PwmHAL.h:474-479`; L0-PWM-19 (40 kHz refused). | |
| C16 | `initVariableFrequency(f, f_min)` × resolution | The prescaler is fixed at init from `f_min` and shared by all units (`hrtim.c:289-302`). A lower `f_min` means a coarser resolution. | tested | `PwmHAL.h:148-167`; L0-PWM-19 (CKPSC 1, 368 ps). | |
| C17 | `setFrequency` × upper limit, × `UpDwn` | Only the lower bound is checked (`hrtim.c:1643`). A frequency above `getFrequencyMax()` writes a period below the legal minimum, and this path has no assert. `UpDwn` units have half the maximum frequency (`hrtim.c:349-352`; their period is master/2, `hrtim.c:1687-1688`). | silent | `PwmHAL.h:494-500` documents the getter but not that `setFrequency` ignores it. | |
| C18 | `min-frequency` > `default-frequency` / `initVariableFrequency(f, f_min > f)` | Accepted. The minimum stored is above the running frequency, so every later `setFrequency` below `f_min` is refused (`hrtim.c:914-933`, `:1643`). | silent | The binding does not relate the two properties (`power-leg.yaml:6-17`). | |
| C19 | `setFrequency` × ADC trigger instant (CMP3) | Duty and phase are re-scaled, CMP3 is not (`hrtim.c:1679-1711`). The trigger moves as a fraction of the period. At a higher frequency CMP3 can exceed the new period, and the ADC is then never triggered (inference). | silent | L0-PWM-08 checks MPER, PERAR and CMP1 only. | |
| C20 | `setFrequency` × critical task on `source_hrtim` | The repetition count is fixed when the task is created (`usync.cpp:190-208`), so the task period scales with the PWM period. | silent | `task_introduction.md:37` and `TaskAPI.h:87-92` describe the period as fixed. | |
| C21 | `PowerAPI::setFrequency(< min)` × `getFrequency()` | The PWM refuses the change (C15), but `timer_frequency` is set to the minimum (`Power.cpp:607-615`): the comment there says the PWM "clamps". `getFrequency()` then reports a frequency that is not running. | silent | `Power.h:224-240`. | ✗ |
| C22 | Dead time at init (default 100 ns, or the overlay `default-dead-time`) × `setDeadTime` after init | `hrtim_dt_init` picks the dead-time prescaler once (`hrtim.c:1249-1347`). `hrtim_dt_set` reuses it and clamps at 511 steps (`hrtim.c:1092-1107`). From 100 ns the maximum is about 375 ns (*estimate*: 511 × 735 ps at 170 MHz). `PowerAPI::initMode` always applies the overlay dead time *after* `initUnit` (`Power.cpp:138`, `:145-147`), so an overlay value above ~375 ns is clamped. | silent | `PwmHAL.h:177` says "BEFORE initializing". `spin_pwm.md:58`, `:64` say "before/after init". The `spin_pwm.md:238` example (400 ns after init) would give ~375 ns. L0-PWM-20 goes up to 200 ns only. | ✗ |
| C23 | `initBurstMode` × several active units | Burst mode sets idle-on-burst on the outputs of all six units (`hrtim.c:1360-1378`). There is no unit parameter, so burst mode stops every running leg. | silent | `PwmHAL.h:532-561` does not say. L0-PWM-13 observes PA8 only. | |

### 1.2 ADC trigger routing (`spin.pwm` ↔ `spin.data`)

| ID | Options | What breaks or is assumed | State | Evidence | D |
|---|---|---|---|---|---|
| C24 | `setAdcTrigger(PWMx, ADC_3/ADC_4/ADC_5)` / overlay `default-adc = "ADC_3…5"` | The ADCs map to HRTIM triggers 5/7/9 (`PwmHAL.cpp:368-400`). The source is `LL_HRTIM_ADCTRIG_SRC13_TIMxCMP3` (`hrtim.c:110-112`; `hrtim_enum.h:230-235`), a bit mask for the ADC1R–ADC4R registers (bits 11–29). For triggers 5–10, `LL_HRTIM_SetADCTrigSrc` shifts it into a 5-bit field and masks it (`ll_hrtim.h:3215-3219`, masks `:112-124`). The result is 0 = `SRC579_MCMP1`, master compare 1 (`ll_hrtim.h:865`). The ADC follows master CMP1 (used by PWMF's phase shift), not the unit's CMP3, and `setAdcTriggerInstant` has no effect (inference). | silent | `PwmHAL.h:318-326` offers ADC_1…ADC_5. `spin_pwm.md:21` and `spin_dataAPI.md:248` say two ADCs. `power-leg.yaml:101` says "only two leg can support it". L0-PWM-11 covers PWMA→ADC_2 only. | ✗ |
| C25 | Two units × the same ADC | Triggers 1–4 are written with a full-register mask (`ll_hrtim.h:114-117`), so the last `enableAdcTrigger` replaces the source of the first (`hrtim.c:1441-1452`). `getAdcTrigger` still returns that ADC for both units. | silent | Not documented. | |
| C26 | `enableAdcTrigger(PWMB/D/E/F)` without `setAdcTrigger` | The default routing is PWMA→trigger 3 (ADC_2), PWMC→trigger 1 (ADC_1), and trigger 2 for the other units (`hrtim.c:103-104`). No ADC listens to trigger 2 (`DataAPI.cpp:430-444`), so nothing is sampled. | documented | `PwmHAL.h:336-342`. | |
| C27 | `setAdcDecimation` / overlay `default-adc-decim` × `setAdcTrigger` (order) | The post-scaler belongs to the HRTIM ADC trigger, not to the unit (`hrtim.c:1433-1438`). Set before `setAdcTrigger`, it lands on the unit's default trigger. `PowerAPI::initMode` sets decimation first, then the trigger (`Power.cpp:154-158`). On Twist (LEG1 = PWMA, default trigger 3, moved to ADC_1; LEG2 = PWMC, default trigger 1, moved to ADC_2), LEG1's decimation lands on ADC_2's trigger and LEG2's on ADC_1's (inference). Hidden today because every shipped overlay uses 1. | silent | `PwmHAL.h:412-413` says call it after `initUnit`. `spin_pwm.md:49`, `:90` and `spin_dataAPI.md:426` call it before `initUnit` and before `setAdcTrigger`. | ✗ |
| C28 | `setAdcDecimation(n)` × range | Clamped to 1…32 without an error (`PwmHAL.cpp:468-472`). | documented | `PwmHAL.h:410`; `power-leg.yaml:127`. | |
| C29 | `setAdcTriggerPostScaler(r)` vs `setAdcDecimation(n)` | The post-scaler call takes the register value (one trigger every r + 1 periods, `PwmHAL.cpp:284`). The decimation call takes the ratio (n − 1 is written, `PwmHAL.cpp:472`). | silent | `spin_dataAPI.md:333-351` says post-scaler 2 = "2 periods", 4 = "4 periods", 1 = "without interruptions": the code gives 3, 5 and 2. L0-PWM-11 checks the register value. | ✗ |
| C30 | `EdgeTrigger_Both` × decimation, × dispatch buffer | Both counter directions trigger, which doubles the conversions per period (inference). This changes the meaning of `default-adc-decim` ("divide the switching frequency", `power-leg.yaml:122-128`) and the buffer limit of C37. | silent | Not documented. | |
| C31 | `configureTriggerSource(ADC_n, TRIG_PWM)` × no unit routed to ADC_n | The ADC waits for an HRTIM event that never comes. No error is raised (`DataAPI.cpp:425-451`; `adc.c:196-258`). | documented | `spin_dataAPI.md:226-239` (the two steps). | |
| C32 | Default ADC trigger source | The code sets all five ADCs to software (`DataAPI.cpp:456-468`). `DataAPI.h:550-555` says ADC_1/ADC_2 default to `TRIG_PWM`. | tested | L0-TKD-12.b known failure (#39). `spin_dataAPI.md:50` agrees with the code. | ✗ |
| C33 | `enableDefaultSensors()` × earlier ADC configuration, × legs initialised | It forces ADC_1/ADC_2 to `TRIG_PWM` + discontinuous mode 1 and ADC_3…5 to software (`Sensors.cpp:327-334`), silently replacing any earlier `configureTriggerSource` / `configureDiscontinuousMode`. ADC_1/ADC_2 data needs the legs whose `default-adc` covers them to be initialised. `powerAPI.md:43-44` and `shield_introduction.md` ("only LEG1") initialise LEG1 only, so on Twist V2_LOW, I2_LOW and I_HIGH (ADC_2) are never sampled (inference). | silent | `shield_sensors.md` ("just call this function then start the API"). | |
| C34 | ADC configuration × after `start()` | `enableAcquisition` after `start()` is refused with −1 (`DataAPI.cpp:473-474`). Trigger and discontinuous changes are stored for the next start. | refused | `DataAPI.h:119`, `:164-172`, `:536-563`; L0-TKD-11. | |
| C35 | One pin × two ADCs / the same channel twice | Both enables append to the sequence (`adc.c:78-90`). `DataAPI` keeps the last ADC for the pin (`DataAPI.cpp:84`) and the last rank for the channel (`DataAPI.cpp:499-501`). | tested | L0-PAD-05…07. | |

### 1.3 Data dispatch and critical task

| ID | Options | What breaks or is assumed | State | Evidence | D |
|---|---|---|---|---|---|
| C36 | Dispatch method: `startCritical(true)` with data not started → per-task dispatch; otherwise DMA-interrupt dispatch | Selected implicitly (`usync.cpp:228-258`; `DataAPI.cpp:99-111`). `setDispatchMethod` is private. | documented | `DataAPI.h:144-187`; `TaskAPI.h:112-131`. `spin_dataAPI.md:214` says synchronous measurement *requires* a control task, but the interrupt dispatch works without one. | ✗ |
| C37 | Per-task dispatch × channels per ADC × continuous/discontinuous × edges × decimation | The DMA buffer is `4 × repetitions` samples, rounded up to a multiple of the channel count (`data_dispatch.cpp:308-337`), whatever the channel count. Conversions per dispatch ≈ repetitions × channels × edges / decimation (continuous mode). `dma_get_retrieved_data_count` counts modulo the buffer (`dma.cpp:212-232`). Above 4 conversions per period per ADC, samples are lost at every dispatch, silently (inference). The comment "room for 4 dispatch periods" (`data_dispatch.cpp:308-315`) holds only for 1 conversion per period, which is what `enableDefaultSensors()` sets up (discontinuous mode 1). | silent | L0-ADD-02 uses one channel in discontinuous mode. No test with ≥ 5 channels in continuous mode. | |
| C38 | `source_tim6` × `startCritical(true)` × PWM state | The repetition count is `task_period / hrtim_period_us`, truncated (`usync.cpp:244-253`). If the HRTIM is not initialised (period 0), `startCritical` returns without starting the task or the data, and reports nothing (`usync.cpp:246-250`). | silent | L0-TKD-24 covers the case with the PWM initialised. | |
| C39 | `source_hrtim` × HRTIM not configured | `createCritical` returns −1 when the master period is 0 (`usync.cpp:182-185`). | refused | `TaskAPI.h:81-83`. | |
| C40 | `source_hrtim` × period not a multiple of the PWM period / > 256 periods / shorter than one period | Refused: −1 with a message (`usync.cpp:187-204`). | refused | `TaskAPI.h:87-92`, `task_introduction.md:37-38`; L0-CTK-02/03, L0-TKD-02. | |
| C41 | `source_hrtim` × PWM period not a whole µs | `hrtim_period_Master_get_us` returns period × 184 ps × 2^CKPSC truncated to whole µs (`hrtim.c:44`, `:945-950`). At 400 kHz (2.5 µs) it returns 2 µs, so `createCritical(100)` gives 50 repetitions = 125 µs (*estimate*). At 150 kHz (6.67 µs) it returns 6 µs. | silent | Tests run at 200 kHz (5 µs) only. | |
| C42 | `source_tim6` × period | 1…6553 µs, otherwise −1 with a message (`usync.cpp:153-162`). | refused | `TaskAPI.h:89-92`; L0-CTK-02/03. `task_introduction.md:50` says "any value in µs". | ✗ |
| C43 | `createCritical(…, source)` × a task already running on the other source | The source is changed before the running check (`TaskAPI.cpp:53`, `usync.cpp:141-143`). The refused call still switches `interrupt_source`, and `stopCritical` then stops the wrong timer (`usync.cpp:280-300`) (inference). | silent | L0-TKD-02 checks the −1 only. | |
| C44 | Safety API × critical task | `safety_task()` runs only inside the critical task (`usync.cpp:107-113`). | documented | `safety_introduction.md:15`. | |

### 1.4 Shield overlay: `power-leg` properties read by `PowerAPI` and the Safety API

| ID | Options | What breaks or is assumed | State | Evidence | D |
|---|---|---|---|---|---|
| C45 | `min-frequency` absent | `DT_PROP(…, min_frequency)` (`power_init.cpp:32`) fails the build. | refused | `power-leg.yaml:13-15` says `required : false`. | ✗ |
| C46 | `default-dead-time` with fewer than 2 cells; `leg-name` not unique or not a C identifier; a required property missing | Build error (`power_init.h:90-97`; `Power.h:37-51` makes `leg-name` an enum token). | refused | Binding descriptions. | |
| C47 | `pwm-pin-num[0]` not in {12, 14, 15, 2, 4, 5, 6, 10, 11, 7, 9} | `spinNumberToTu` silently returns PWMA (`Power.cpp:33-63`). Two legs can then drive the same unit. | silent | The binding table (`power-leg.yaml:42-57`) lists PA11 with no pin number. | |
| C48 | `pwm-x1-high = <0>` × Safety reaction | The Safety API treats `pwm-pin-num[0]` as the high-side switch and `[1]` as the low side (`safety_setting.cpp:63-64`, `:114-144`), whatever `pwm-x1-high` says. `Short_Circuit` on Twist v1.2.0 LEG1 (`pwm-x1-high = <0>`) would close the physical high-side switch (inference). `PowerAPI` honours the property (`Power.cpp:848-889`). | silent | `power-leg.yaml:60-67`; `power_init.h:41-44` says the low-side pin "will be configured automatically". | |
| C49 | `current-pin-num` × `CURRENT_MODE` | Only 25 (PC1 → COMP3/DAC1/EEV5) and 30 (PA1 → COMP1/DAC3/EEV4) set up the comparator, DAC and EEV (`Power.cpp:118-131`, `:168-188`; `power_init.h:163-167`). Any other value (Ownverter LEG3 `current-pin-num = <1>`) gives `CURRENT_MODE` with the default EEV and no DAC or comparator (see C03). The binding's table says PA1 = 25 and PC1 = 30 (`power-leg.yaml:69-84`). The board nexus says the reverse (`spin_header.dtsi:32`, `:36`), and so do the ADC map (`DataAPI.cpp:753-757`: pin 30 = ADC1 IN2 = PA1) and the comparator driver (`comparator_driver.c:41-51`, `:68-78`). | silent | `Power.h:342-344` ("CURRENT_MODE only available to LEG1 and LEG2 for the Twist"). | ✗ |

`default-adc`, `default-adc-decim`, `default-edge-trigger`, `default-modulation` and `default-phase-shift` are covered by C24/C25, C27, C08, C01 and C06/C07. `default-frequency` and `min-frequency` are covered by C14, C18 and C45.

### 1.5 Shield overlay: `shield-sensors` properties read by `SensorsAPI`

| ID | Options | What breaks or is assumed | State | Evidence | D |
|---|---|---|---|---|---|
| C50 | `default-adc` set × `default-order` absent (255) or ≥ the sensor count | `enableDefaultSensors` only enables slots 0…n−1 (`Sensors.cpp:339-349`), so such a sensor is never enabled. On O2 no sensor has a `default-adc` (`o2_v1_1_2.overlay`), so `enableDefaultSensors()` enables nothing there. | silent | `shield-sensors.yaml:71-78` says sensors without the property "are not ordered", not that they are left out. | ✗ |
| C51 | Two sensors with the same `default-order` on the same ADC ("opposition method": moving a sensor from ADC_1 to ADC_2 in `app.overlay`) | Only the first match is enabled (`Sensors.cpp:343-346`, `break`). The comment `Sensors.cpp:336-338` assumes ADC_1 and ADC_2 fire together, so sensors with the same slot are sampled at the same instant. That holds only with equal channel counts on both ADCs, both legs initialised, the same decimation and trigger instant, and the legs in phase. `shield_introduction.md:77`, `:100` show `setPhaseShift(ALL, 180)`. | silent | Not documented. | |
| C52 | `default-adc = "ADC_3…5"` | `enableDefaultSensors` leaves these ADCs on software trigger (`Sensors.cpp:329-331`). A sensor moved there in `app.overlay` is no longer sampled with the PWM unless the code calls `triggerAcquisition` (Twist has `triggerTwistTempMeas`, `Sensors.cpp:387-394`). | silent | Not documented. | |
| C53 | `default-adc` × the sensor's `io-channels` | If the default ADC is not among the sensor's channels, `enableSensor` returns an error that `enableDefaultSensors` ignores (`Sensors.cpp:189`, `:344`). | silent | Not documented. | |
| C54 | `sensor-conv-type` absent, or not `LINEAR`/`THERMISTANCE` | `DT_STRING_TOKEN` (`Sensors.cpp:59-60`) into `enum {LINEAR, THERMISTANCE}` (`Sensors.h:104-108`) fails the build. | refused | `shield-sensors.yaml:80-83` says `required: false`, "Typically LINEAR or LOG". | ✗ |
| C55 | `default-r0`, `default-b`, `default-rdiv`, `default-t0` | Read as IEEE-754 bit patterns (`Sensors.cpp:62-79`, `int2float` in `Sensors.h:97-102`). A plain integer such as `<10000>` becomes a denormal float (inference). | silent | `shield-sensors.yaml:23-45`: only gain and offset say "IEEE754"; the `default-t0` text is a copy of the offset text. | ✗ |
| C56 | Sensor conversion type × `setConversionParametersLinear` / `…NtcThermistor` | A setter of the other type is ignored (`Sensors.cpp:251-284`). | documented | `Sensors.h:324-355` ("for any linear sensor", "for any NTC"). | |
| C57 | `default-adc` changed × stored calibration | Calibration is stored per (ADC, channel), not per sensor (`Sensors.cpp:651-655`, `:774-797`). Moving a sensor to its other ADC silently goes back to the device-tree defaults. | silent | Not documented. | |
| C58 | `enableSensor(sensor, DEFAULT_ADC / UNKNOWN_ADC)` | Only `adc_num > ADC_COUNT` is checked (`Sensors.cpp:169`). `adc_num - 1` underflows to 255/254 and indexes `available_sensors_count` out of bounds (`Sensors.cpp:173-177`). | silent | `Sensors.h:131-146`. | |

### 1.6 Build-time (Kconfig, CMake) and communication

| ID | Options | What breaks or is assumed | State | Evidence | D |
|---|---|---|---|---|---|
| C59 | `CONFIG_OWNTECH_UART_API` × usart1 disabled | CMake `FATAL_ERROR` (`owntech_spin_api/zephyr/CMakeLists.txt:39-42`). | refused | Kconfig help (`owntech_spin_api/zephyr/Kconfig`). | |
| C60 | `CONFIG_OWNTECH_COMMUNICATION_ENABLE_CAN` × no `thingset,can` chosen node | CMake `FATAL_ERROR` (`owntech_communication/zephyr/CMakeLists.txt:21-24`). | refused | Kconfig help. | |
| C61 | O2 `CONFIG_OWNTECH_NGND_DRIVER=y` × `depends on SHIELD_TWIST` | Kconfig only prints a warning for an assignment with unmet dependencies (`kconfig.py` `check_assigned_sym_values` → `warn()`, which is not added to `kconf.warnings`). The driver is then off on O2, and so is `shield.ngnd` (`ShieldAPI.h`) (inference; needs an O2 build to confirm). | silent | `zephyr/boards/shields/o2/o2_v1_1_2.conf`; `owntech_ngnd_driver/zephyr/Kconfig`. | |
| C62 | `CONFIG_OWNTECH_TASK_MAX_ASYNCHRONOUS_TASKS` × count | Kconfig `range 1 5`; `createBackground` refuses beyond it. | refused | L0-TKD-06. | |
| C63 | Shield, Communication and Safety APIs × no power shield | `depends on HAS_POWER_SHIELD` / `OWNTECH_SHIELD_API`, so they are not built, and code that uses them fails to compile. | refused | Kconfig files. | |
| C64 | `sync.initSlave()` × shield version | SCIN is PB2 only with `CONFIG_SHIELD_TWIST_V1_4_1`. Every other shield, Twist v1.4.2 included, gets PB6 (`SyncCommunication.cpp:74-92`). PB6 is also USART1 TX (UART API). Whether Twist v1.4.2 routes SCIN to PB2 like v1.4.1 is **not found** here. | silent | L0-COM-10 checks registers; L0-COM-31 (slave behaviour) is blocked. | |
| C65 | `sync.initSlave()` × critical task on `source_hrtim` | When the sync input is external, `hrtim_PeriodicEvent_en` enables the SYNC interrupt instead of the repetition interrupt (`hrtim.c:1575-1586`). The task then runs on each sync pulse, whatever its period, and only if `initSlave` ran before `startCritical` (inference). | silent | Not documented. | |
| C66 | `sync.initMaster()` × PWMA not running | The sync output is "timer A start" (`SyncCommunication.cpp:40-42`). Without PWMA initialised, no pulse is sent (inference). | silent | `SyncCommunication.h:48-56`. | |

---

## 2. Counts per state

| State | Count | IDs |
|---|---|---|
| refused | 12 | C14, C34, C39, C40, C42, C45, C46, C54, C59, C60, C62, C63 |
| tested | 7 | C07, C10, C13, C15, C16, C32, C35 |
| documented | 9 | C02, C08, C09, C26, C28, C31, C36, C44, C56 |
| silent | 38 | C01, C03–C06, C11, C12, C17–C25, C27, C29, C30, C33, C37, C38, C41, C43, C47–C53, C55, C57, C58, C61, C64–C66 |
| **total** | **66** | |

By area:

| Area | refused | tested | documented | silent |
|---|---|---|---|---|
| PWM / HRTIM (C01–C23) | 1 | 4 | 3 | 15 |
| ADC trigger routing (C24–C35) | 1 | 2 | 3 | 6 |
| Dispatch and critical task (C36–C44) | 3 | 0 | 2 | 4 |
| `power-leg` overlay (C45–C49) | 2 | 0 | 0 | 3 |
| `shield-sensors` overlay (C50–C58) | 1 | 0 | 1 | 7 |
| Build and communication (C59–C66) | 4 | 0 | 0 | 4 |

Three of the "tested" constraints are tested because a bug was fixed (C10 Core#172, C13 Core#166/#167, C07 Core-staging#61), and one is a known failure (C32). Only C15 and C16 are limits that were tested from the start.

---

## 3. Doc/code disagreements (findings)

New:
1. **C03**: `PwmHAL.h:238-246` offers EEV1–EEV9 for current mode. Only EEV4/EEV5 have a source (`hrtim.c:448-480`).
2. **C06**: the comment at `hrtim.c:1189-1190` ("timA is not center-aligned") states the opposite of the code (`pwma_lft_al` is required). `PwmHAL.h:199-212` does not mention the PWMB/PWMA dependency.
3. **C11**: `spin_dataAPI.md:244` ("0.5 = halfway through the switching period") holds only for left-aligned modulation.
4. **C14**: `spin_pwm.md:17` "650 Hz to 1 GHz" (the maximum is about 57 MHz). `PwmHAL.h:514-528` gives F334 clock values ("fHRTIM x 32 = 4.608 GHz") next to G474 resolutions (184 ps = 5.44 GHz).
5. **C21**: `Power.cpp:607-609` says `spin.pwm.setFrequency()` clamps. It refuses (`hrtim.c:1643`, `:1714-1716`).
6. **C22**: `spin_pwm.md:58`, `:64` "can be changed before/after init" versus `PwmHAL.h:177` "BEFORE initializing". `PowerAPI::initMode` does it after. The 400 ns example (`spin_pwm.md:238`) is clamped to about 375 ns.
7. `spin_pwm.md:23` "positive and negative dead time": the API takes `uint16_t` (`PwmHAL.h:179`).
8. **C24**: `PwmHAL.h:318-326` offers ADC_1–ADC_5, while `spin_pwm.md:21`, `spin_dataAPI.md:248` and `power-leg.yaml:101` say two ADCs. In the code, ADC_3–ADC_5 get the wrong trigger source.
9. **C27**: `spin_pwm.md:49`, `:90` and `spin_dataAPI.md:426` set the decimation before `initUnit` and before `setAdcTrigger`. `PwmHAL.h:412-413` says after `initUnit`. Done in the documented order, it applies to the wrong trigger.
10. **C29**: `spin_dataAPI.md:333-351`: the post-scaler examples are off by one period.
11. **C36**: `spin_dataAPI.md:214` "Synchronous measurement require having a controlTask running", while `DataAPI.h:144-162` and the code also support DMA-interrupt dispatch.
12. **C42**: `task_introduction.md:50` "any value in µs" for TIM6 (the limit is 6553 µs).
13. **C45**: `power-leg.yaml:13-15` makes `min-frequency` optional; `power_init.cpp:32` requires it.
14. **C49**: `power-leg.yaml:69-84` swaps PA1/PC1 (25 is PC1, 30 is PA1).
15. **C50**: `shield-sensors.yaml:71-78` "not ordered", while the code never enables such a sensor.
16. **C54**: `shield-sensors.yaml:80-83` `required: false`, "LINEAR or LOG", while the code requires `LINEAR` or `THERMISTANCE`.
17. **C55**: `shield-sensors.yaml:23-45` does not say that r0/b/rdiv/t0 are IEEE-754 bit patterns; the `default-t0` description is the offset's text.
18. `DataAPI.h:421-427` and `:439-445` say conversion parameters must be set before `start()`. The code accepts them at any time (`DataAPI.cpp:271-317`), and `data_conversion` allocates with `k_malloc`, so a call from the critical task would be a kernel call. The code is more permissive than the doc.

Already known (catalogue `known_failure`):

19. **C32**: `DataAPI.h:550-555` says ADC_1/ADC_2 default to `TRIG_PWM` (#39, L0-TKD-12.b). The error codes −5000 vs −2 (#39 L0-TKD-18/19/21, #42 L0-NVS-12) are not configuration constraints and are not counted here.

---

## 4. What to do with the silent constraints

### 4.1 Silent constraints that can simply be refused

These have one legal side and need no pairwise test once refused. Each takes a return code, a build assert or a Kconfig dependency:

| ID | Proposed refusal |
|---|---|
| C01 | `initUnit` returns an error (or `setModulation(UpDwn)` does) when the mode is `CURRENT_MODE`; `BUILD_ASSERT` on the overlay when a current-mode leg is not `Lft_aligned` (inference: the overlay cannot express current mode today, so this applies only to the Spin API) |
| C03 | `setEev` / `initUnit` refuses an EEV other than 4/5 in current mode |
| C04 | Duty calls refused (or documented as setting the duty limit) in current mode |
| C06 | `setPhaseShift(PWMB, ≠0)` returns an error when PWMA is `UpDwn` or uses CMP2 |
| C17 | `setFrequency` refuses above `getFrequencyMax()` of any initialised unit |
| C18 | `BUILD_ASSERT(min-frequency <= default-frequency)`; same check in `initVariableFrequency` |
| C21 | `PowerAPI::setFrequency` leaves `timer_frequency` unchanged when the PWM refuses |
| C22 | `setDeadTime` re-computes the prescaler, or returns an error above the reachable maximum |
| C24 | Fix the source encoding for triggers 5/7/9, or refuse ADC_3–ADC_5 in `setAdcTrigger` |
| C25 | `enableAdcTrigger` refuses an ADC already driven by another unit |
| C27 | Store the decimation per unit and apply it in `enableAdcTrigger` (or refuse it before `setAdcTrigger`); swap the order in `PowerAPI::initMode` |
| C38 | `startCritical(true)` reports an error when the HRTIM is not initialised |
| C43 | Check the running state before changing the source |
| C47 | `BUILD_ASSERT` that `pwm-pin-num[0]` is a PWM pin |
| C49 | `BUILD_ASSERT(current-pin-num ∈ {0, 25, 30})`; `initMode(…, CURRENT_MODE)` refuses a leg with no current pin |
| C50, C51, C53 | `BUILD_ASSERT`s in `Sensors.cpp`: every sensor with a `default-adc` has a unique `default-order` < n on that ADC, and the ADC is among its `io-channels` |
| C58 | Argument check in `enableSensor` |
| C61 | Remove the line from the O2 `.conf`, or let NGND depend on `SHIELD_O2` too |

### 4.2 Options that need pairwise L0 builds

These cannot be refused: both choices are legal and the constraint is about how they behave together. Each group needs one L0 build per pair, checked on the registers and, where it matters, on the ADC samples or the scope.

| # | Option pair (or small group) | Constraints | What the L0 build checks |
|---|---|---|---|
| 1 | modulation {Lft, UpDwn} × edge trigger {up, down, both} × trigger instant | C08, C11, C12, C30 | ADC sample instant relative to the PWM edge; samples per period |
| 2 | channels per ADC × continuous/discontinuous × decimation × edges × dispatch {task, interrupt} | C37, C30 | No sample lost (extend L0-ADD-02 to ≥ 5 channels in continuous mode, and to `EdgeTrigger_Both`) |
| 3 | modulation of PWMA × phase shift of PWMB…F (and PWMA in current mode) | C06, C07 | Phase on the scope; reset sources (RSTxR) |
| 4 | mode {voltage, current} × `setFrequency` / variable frequency / duty calls | C04, C05 | CMP1, CMP2 and DAC step after each call |
| 5 | {fixed, variable(min)} frequency × `setFrequency` target × modulation × ADC trigger instant | C15–C19 | PER, CMP3 re-scaled or not, ADC still triggered |
| 6 | critical-task source {hrtim, tim6} × PWM frequency (whole µs or not) × `startCritical(manage)` × later `setFrequency` | C20, C38, C41 | Actual task period; dispatch repetitions |
| 7 | unit → ADC_n (n = 1…5) × trigger source {software, PWM} × units per ADC | C24, C25, C26, C31 | ADC1R…ADCER source fields; samples arrive at the right instant |
| 8 | dead time at init × `setDeadTime` after init | C22 | DTxR versus the requested ns (extend L0-PWM-20 beyond 375 ns) |
| 9 | Overlay: `default-adc` / `default-order` permutations (opposition method) × legs initialised × leg phase shift | C33, C50–C52, C57 | Every enabled sensor gives values; ADC_1/ADC_2 slot pairing (overlay scope, Track B #103) |
| 10 | `pwm-x1-high` {0, 1} × switch convention × Safety reaction × current mode | C02, C48 | Which physical switch each reaction closes |
| 11 | switch convention {PWMx1, PWMx2} × modulation × duty endpoints | C13 | Extends L0-PWM-15/16 to PWMx2 and `UpDwn` |
| 12 | burst mode × number of active units; sync {master, slave} × critical-task source | C23, C64–C66 | Outputs of the other units during a burst; task period on a sync slave |

Groups 2, 5 and 6 also share a setting with the shared-resource inventory (#98): the HRTIM master period and the dispatch period. They feed criterion C10 together with it.

---

## 5. Coverage checklist (done criterion)

Every init-time option of the public API and every overlay property the API reads, with the constraints found on it. "none" means checked, no cross-option constraint found.

**`spin.pwm` (PwmHAL)**:
- `initUnit`: C01, C09
- `setModulation`: C01, C06, C08, C10, C11, C13, C17
- `setSwitchConvention`: C02, C09, C13
- `initFixedFrequency`: C14, C15
- `initVariableFrequency`: C14, C16, C18
- `setFrequency`: C05, C15, C17, C19, C20
- `setDeadTime`: C22
- `setPhaseShift`: C06, C07
- `setMode`: C01–C05
- `setEev`: C03
- `setAdcTrigger`: C24–C26
- `enableAdcTrigger`: C12, C25, C26
- `setAdcTriggerInstant`: C11, C12, C19
- `setAdcEdgeTrigger`: C08, C30
- `setAdcDecimation`: C27, C28
- `setAdcTriggerPostScaler`: C27, C29
- `configurePeriodEvnt` / `setPeriodEvntRep`: none (per-unit IRQs since L0-PWM-12)
- `initBurstMode` / `setBurstMode`: C23

**`spin.data` (DataAPI)**:
- `enableAcquisition(pin, adc)`: C34, C35
- `configureTriggerSource`: C31, C32, C33
- `configureDiscontinuousMode`: C33, C37
- `setConversionParameters*`: disagreement 18
- `start`: C34, C36

**`task` (TaskAPI)**:
- `createCritical(period, source)`: C39–C43
- `startCritical(manage)`: C36, C38
- `createBackground`: C62

**`spin.dac` / `spin.comp`**:
- `currentModeInit`, `slopeCompensation`, `initialize`: through C49 (only DAC1/DAC3 and COMP1/COMP3 are wired for current mode; `DacHAL.cpp:100-190`)

**`shield.power` (PowerAPI)**:
- `initBuck` / `initBoost` / `initMode`: C01, C02, C22, C27, C47–C49
- `setAdcDecim`: C27
- `setDeadTime`: C22
- `setPhaseShift`: C06, C07
- `setFrequency`: C17, C21
- `setTriggerValue` (clamp 0.05–0.95, documented `Power.h:175-187`): C11, C19
- `setDutyCycle*` / `setDutyCycleMin/Max*`: C04
- `setSlopeCompensation` (`set > reset` documented `Power.h:207`, not checked): C49

**`shield.sensors` (SensorsAPI)**:
- `enableSensor`: C53, C58
- `enableDefaultSensors`: C33, C50–C52
- `setConversionParameters*`: C56, C57

**`safety`**:
- `initShield` / thresholds / `setChannelReaction`: C44, C48

**`communication.sync`**:
- `initMaster` / `initSlave`: C64–C66. RS485/CAN/analog are left to the shared-resource inventory #98 (RS485 speed is the known #43).

**`power-leg` overlay**:
- `default-frequency`, `min-frequency`: C14, C18, C45
- `leg-name`: C46
- `pwms`: read by no code (binding only)
- `pwm-pin-num`: C47, C48
- `pwm-x1-high`: C02, C48
- `current-pin-num`: C49
- `capa-pin-num`, `driver-pin-num`: none (but see §6)
- `default-adc`: C24, C25, C27
- `default-edge-trigger`: C08
- `default-adc-decim`: C27, C28
- `default-dead-time`: C22, C46
- `default-modulation`: C01
- `default-phase-shift`: C06, C07
- `output1-inactive`, `output2-inactive`: none

**`shield-sensors` overlay**:
- `sensor-name`: refused at build (token)
- `default-gain`, `default-offset`: none
- `default-r0`, `default-b`, `default-rdiv`, `default-t0`: C55
- `default-adc`: C50–C53, C57
- `default-order`: C50, C51
- `sensor-conv-type`: C54
- `io-channels`, `spin-pin`: C53
- `differential`: read into the struct but never applied (`Sensors.cpp:71`; `adc.c:139-146` "Nothing here for now"); silent but no second option involved, so not counted
- `mux-spin-pin-1/2` (Ownverter): none

**`safety-thresholds` overlay**:
- `sensor-name`, `threshold-name`, `threshold-high`, `threshold-low`: all required (`DT_PROP`, `safety_shield.cpp:33-45`), refused at build when absent; no cross-option constraint found

**Kconfig**:
- `OWNTECH_UART_API`: C59
- `OWNTECH_COMMUNICATION_ENABLE_CAN`: C60
- `OWNTECH_NGND_DRIVER`: C61
- `OWNTECH_TASK_*`: C62
- `OWNTECH_SHIELD_API`, `OWNTECH_SAFETY_API`, `OWNTECH_COMMUNICATION`: C63

---

## 6. Other observations (not configuration constraints)

Found while reading. Listed so that they are not lost:
- `PowerAPI::disconnectDriver` calls `setPin`, exactly like `connectDriver` (`Power.cpp:437-439` vs `:465-467`), so "disconnect" turns the driver on. `stop()` uses `resetPin` (`Power.cpp:347-350`).
- `hrtim_change_frequency` computes `(f_hrtim % f) * (32 / f)` (`hrtim.c:1670-1672`). `32 / f` is 0 for any f > 32 Hz, so the remainder term `_period_ckpsc` keeps (`hrtim.c:287`) is dropped. Frequencies that do not divide 170 MHz then land slightly off (*estimate*: 150 kHz gives a period of 36256 counts instead of 36266).
- `adc_remove_channel` shifts with `[i] = [i+1]` inside a `j` loop (`adc.c:100-106`), so removing a channel corrupts the sequence. The function is reachable only through the private `DataAPI::disableChannel`.
- The board nexus maps Spin pin 12 to `gpioc 8`, the same as pin 10 (`spin_header.dtsi:20`, `:22`). `GpioHAL` and `PowerAPI` use their own tables (pin 12 = PA8), so only overlays that use `&spin_header 12` would be affected (*inference*).
- `ADCTRIG_NONE` is `LL_HRTIM_ADCTRIG_9 + 1` = trigger 10 (`hrtim_enum.h:194-203`; `ll_hrtim.h:719`). No public call sets it today.

## 7. Uncertain or not checked

- Every "inference" above comes from reading the code and the LL header, with no build and no measurement. The highest-stakes ones to confirm on the bench: C24 (ADC_3–ADC_5 source), C27 (decimation swap on Twist), C37 (loss above 4 conversions per period), C05 (CMP1 after `setFrequency` in current mode), C48 (Safety on a `pwm-x1-high = <0>` leg).
- C61 depends on how the PlatformIO build passes the shield `.conf` to Zephyr's `kconfig.py` (as a forced input or not). An O2 build would settle it.
- C64: whether Twist v1.4.2 routes SCIN to PB2 like v1.4.1 needs the schematic.
- The meaning of the ADROM roll-over values (`EdgeTrigger_up = ROLLOVER_MODE_PER`, `hrtim_enum.h:330-332`) was not checked against RM0440. C08 and C11 assume that "up" means the counting-up phase, as `spin_dataAPI.md:286-306` says.
- Communication (RS485, CAN, analog bus) was checked only for build-time refusals. Its runtime couplings (DMA channels, DAC2, ADC pins) are shared resources and belong to #98.
