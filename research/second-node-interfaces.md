# What a second Spin can test, interface by interface

Research for [Core-staging#164](https://github.com/owntech-foundation/Core-staging/issues/164). It feeds the choice between option 4 and option 6 in [#137](https://github.com/owntech-foundation/Core-staging/issues/137). Date: 2026-12-14.

Question: every interface the Spin (STM32G474RE) can expose, which Spin pins carry it, whether Core's API exposes it, how two Spins would test it over a SPOC net, at what speed, and which coupling option allows it. Then: what the two external multi-board branches change in Core, and which of their behaviours a two-Spin bench should check.

**How to read the citations.**
- `path:line` is Core-staging `main` at `0a910e87` (this branch's base).
- `options` is the options document `efforts/core-upstream/iterations/04/spoc-pair-137.md` (local, not in git).
- `dual` is `docs/research/dual-spoc-coupling.md` (local, untracked in the main checkout).
- `suitability@253c990b` is Core-staging branch `research/spoc-bench-suitability`, file `research/spoc-bench-suitability.md`.
- `SPOC_Software@fe04fe3` is the private MUX firmware, branch `mux-injector`.
- `lille@1e572d0` is `jalinei/Core` branch `lille_synchronous`. `ayoub@b90d9b9` is `Ayoub-Farah/CORE` branch `main_test_synchro_RS485`. Both fork from upstream Core `f08a7dc` (2025-05-06, "V1.0.0 rc2 HRTIM updates").
- **RM0440** is ST's STM32G4 reference manual, Rev 9 (March 2025). **DS12288** is the STM32G474 datasheet, Rev 6 (November 2021). Both were read from st.com.
- **Spin pinout** is `Images/pinout_spin_v1.1.0.png` and `KiCAD_files/spin.kicad_sch` in [owntech-foundation/SPIN](https://github.com/owntech-foundation/SPIN). The docs page [docs.owntech.org Spin 1.2.0](https://docs.owntech.org/latest/spin/1.2.0/getting_started/) has the pinout only as an image.
- **AF list** is Zephyr's `hal_stm32` file `dts/st/g4/stm32g474r(b-c-e)tx-pinctrl.dtsi` (generated from ST's pin database), spot-checked against DS12288 Table 13.

**Inference** marks a conclusion drawn here that no source states. **Estimate** marks a number computed here, not measured. **Not found** marks a fact the sources do not give.

---

## 0. Key conclusions

1. **Every Spin header pin can reach a net, except NRST.** The MUX reaches PA0–PA10, PA13–PA15, PB0–PB15, PC0–PC13 and PD2 (`tests/common/spoc/mux_controller.py:23-69`). That is every signal on the Spin header (`zephyr/boards/owntech/spin/spin_header.dtsi:324-369`) except pin 59 (PG10/NRST). The pins that cannot reach a net are **PA11/PA12 (USB)**, PC14 (button), PC15, PD0, PD1, PD3. So **USB, FDCAN1 on PA11/PA12, USART1 RTS/CTS and HRTIM FLT1 can never pass the mux path.** Everything else can, at some speed.
2. **Core's API exposes only a few of the interfaces.** Core has calls for: GPIO, LED, DAC (1–3), comparators 1 and 3, the HRTIM PWM, the ADC (`spin.data`), the TIM3/TIM4 encoder, USART1 (`spin.uart`), and in `communication`: RS485 on USART3, the analog bus, HRTIM sync and ThingSet-over-CAN. **SPI, I2C, LPUART1, USART2, UART4/5, OPAMP, input capture, pin external events and pin fault inputs have no Core call.** Only Zephyr reaches them, so a pair test there would test Zephyr, not Core (§2).
3. **What needs 3 or more independent nets (so the 4-net cabling of option 4, or options 5/6):** encoder index Z, Hall A/B/C, SPI full duplex (3 nets, 4 with hardware NSS), UART RTS/CTS flow control (4), RS485 with the DE pin watched in both directions (3), and the synchronised RS485 slots of the Lille branch (sync + 2 data lines = 3).
4. **What needs a bus with more than one pin per CUT on one net (only the 2-net cabling of option 4 gives that):** CAN as a wired-AND without transceivers (TX + RX of each node = 4 pins), a logic-level multi-drop "RS485" with full-duplex USARTs, and the Twist "shared SYNC line" where SCOUT and SCIN of each board sit on one wire. In options 5/6 these need extra wiring: a TX–RX jumper on each CUT header (open-drain TX), or two CAN transceivers. *Inference.*
5. **Open-drain is available on alternate-function pins** (RM0440 §9.3.11). So I2C, CAN wired-AND and USART single-wire half-duplex (RM0440 §40.5.15) can share a net. The CD74HC4067 is a bidirectional switch, so an open-drain low passes through it (*inference*). The limit is the **pull-up**: the internal 25–55 kΩ pull-ups (DS12288 Table 54) give rise times of about 10 µs on a net (*estimate*). That allows **I2C at ≈ 10 kHz, CAN at ≈ 10 kbit/s and a half-duplex UART at ≈ 10–20 kbit/s**. Faster needs an external ≈ 2.2 kΩ pull-up (+W). Do not go below ≈ 2.2 kΩ in option 4: the 150 Ω links lift the low level toward VIL = 0.3 × VDD (*estimate*).
6. **The ≈ 94 ns HRTIM sync pulse is the one signal that may not cross a net.** SCOUT is 16 tHRTIM = 94.1 ns. SCIN needs only 2 tHRTIM, but the pulse must reach VIH = 0.7 × VDD ≈ 2.31 V (DS12288 Tables 54 and 63). That needs a net time constant ≤ ≈ 78 ns. **Options 5/6 (τ ≈ 21–48 ns) probably pass. Option 4 (τ ≈ 77–109 ns in the 4-net cabling, 165–233 ns in the 2-net cabling) probably does not** (*estimates*, §1.3). A fake master on CUT B with a 1 µs pulse tests all the slave logic on any net. Only the real SCOUT→SCIN link stays a measurement.
7. **Speed classes per option** (*estimates*, §1.3): options 5/6 carry what today's loopback carries (RS485 1 Mbit/s PASS, 2.656 Mbit/s 20/20). Option 4 carries ≈ 1 Mbit/s in the 4-net cabling and ≈ 0.5 Mbit/s in the 2-net cabling. **So the #88 mismatch row (2 Mbit/s against 2.656 Mbit/s) needs options 5/6.** In option 4, RS485 and SPI tests need reduced-speed variants. Core's calls take a baud rate, so the same code is still tested.
8. **Totals for the main table (§3, 45 rows; "runs" includes reduced speed and supervised):** option 4 single-bench cabling: 1 row runs (CAN external loopback; it has no link between the CUTs). Option 4 2-net: 29 run, 7 ?, 9 ✘. Option 4 4-net: 33 run, 6 ?, 1 +W, 5 ✘. Options 5 and 6: 33 run, 6 ?, 1 +W, 5 ✘. **The 4-net cabling and options 5/6 cover the same rows; they differ in speed** (option 4 runs RS485 and SPI only at reduced rates, and the sync link and the #88 mismatch are likely only in 5/6) **and in the scope view.** The 2-net cabling loses the 3+-net rows (SPI, RTS/CTS, index Z, Hall) and is the only one that holds the bus-shaped rows (multi-drop USART runs; CAN wired-AND and the shared SYNC line are ?). The sync link is **?** everywhere.
9. **The two external branches are the same work.** `lille_synchronous` (Jean Alinei, latest 2026-10-09) adds HRTIM-synchronised, interrupt-free RS485 slots for a modular multilevel converter (MMC) stack of up to 11 Twist boards. `main_test_synchro_RS485` (Ayoub Farah) is an earlier merge of the same commits plus one SCOUT change that `lille_synchronous` also has. They were tested by hand on a powered MMC stack with RJ45 cables and a PicoScope. They have no automated tests (§4).
10. **The branches point at likely bugs on Staging `main` that a pair (or even one bench) can show** (*inference*, §4.3):
    - On Twist 1.4.2 and Ownverter 1.x, `initSlave()` puts SCIN on **PB6**, while the overlays declare **PB2** (`SyncCommunication.cpp:74-93`; `twist_v1_4_2.overlay:361-366`). PB6 is FDCAN2 TX on those shields. The branch fixes it. L0-COM-10.b checks the PB6 behaviour today (`tests/l0/target_communication/run.py:339`).
    - On `main`, the master opens PB1 for SCOUT only for about 1 µs, *after* the repetition interrupt (`hrtim.c:435-443`). The branch says the interrupt reaches PB1 about 1.44 µs late and opens it 3 µs *before* the boundary. On `main` the pulse may never leave the chip while a critical task runs. L0-COM-09 does not see this, because it enables PB1 itself.
    - Also, `spin_header.dtsi:333` maps Spin pin 12 to PC8. The Spin pinout and `GpioHAL` say pin 12 is PA8 (`GpioHAL.cpp:121,187-188`).

---

## 1. Facts that drive the answer

### 1.1 What a net is in each option (from `options`)

| Cabling | Nets between CUT A and CUT B | Pins per CUT on one net | Path between two pins | Nets the scope sees |
|---|---|---|---|---|
| Option 4, single-bench | 0 (each bench loops on itself) | 2, own CUT only | pin → mux → node → 150 Ω → BNC → coax → BNC → 150 Ω → node → mux → pin | 2 + probes |
| Option 4, 2-net (default) | 2 (X = ch1/ch2, Y = ch3/ch4 of both benches) | **up to 2** (4 pins per net) | as above, with 4 nodes and about 3 coax on the net | 2 + probes |
| Option 4, 4-net | 4 | 1 | as above, 2 nodes, 1 coax | all 4 without probes, or 2 + probes |
| Option 5 | 4 | 1 | pin → mux → node → short TP wire → node → mux → pin | nets 1 and 4 + probes |
| Option 6 | 4 | 1 | as option 5; bench A's injector on net 3 | nets 1 and 4 + probes |

- A channel connects **at most one CUT pin** at a time (`SPOC_Software@fe04fe3 src/main.cpp:138-155`). So "pins per CUT on one net" equals the number of that bench's channels on the net. *Sourced.*
- There is **one scope**, the MHO984 with 4 channels, for both benches (`options`, "What does not change"). `dual` §3.1 and §6 wrongly assume a scope per bench.
- The direct probes stay on CUT A's PA9 and PB12 (`options`).

### 1.2 Pin limits that apply to every net

| Fact | Value | Source |
|---|---|---|
| Max current sunk or sourced per I/O | 20 mA | DS12288 Table 15 |
| VIL / VIH (FT pins, 3.3 V) | ≤ 0.3 × VDD ≈ 0.99 V / ≥ 0.7 × VDD ≈ 2.31 V | DS12288 Table 54 |
| Internal pull-up / pull-down | 25–55 kΩ (40 typ) | DS12288 Table 54 |
| Open-drain on alternate-function pins | allowed: "the output buffer can be configured in open-drain or push-pull mode" | RM0440 §9.3.11 |
| PB8 is BOOT0 | the option bytes decide its mode at reset; routing PB8 during a reset can change the boot | RM0440 §9.3.15 |
| SCOUT pulse / SCIN minimum pulse | 16 tHRTIM = 94.1 ns / 2 tHRTIM ≈ 11.8 ns | DS12288 Table 63; RM0440 §28.3.19 |
| EXTI minimum pulse | 20 ns | DS12288 Table 64 |
| SPI clock | up to 75 MHz master, 41–50 MHz slave | DS12288 Table 89 |
| I2C modes | Sm 100 kbit/s, Fm 400 kbit/s, Fm+ 1 Mbit/s, on all four I2C | DS12288 Table 8 |
| USART baud | up to fCK/8 = 21.25 Mbit/s at 170 MHz (the Lille branch uses it) | RM0440 §40.5.7; `lille@1e572d0 src/main.cpp:509-516` |
| CAN transceiver on the Spin | none: the Spin schematic has no transceiver symbol | `SPIN KiCAD_files/spin.kicad_sch` (symbol list) |
| RS485 transceiver on the Spin | none (same) | same |
| Contention between two push-pull pins | options 5/6: 2 × RON = 140–320 Ω, 10–24 mA, above 20 mA at the low end. Option 4: + 300 Ω, ≤ ≈ 8 mA | `dual` §2.4 (*estimate*); `options` |

### 1.3 What a net carries (estimates)

Inputs: CD74HC4067 RON 70–160 Ω (TI gives it at 4.5 V, not 3.3 V); node capacitance ≥ 150 pF (suitability@253c990b:33-40). Assumed here: coax ≈ 100 pF/m, 0.5 m per cable (*not measured*). Single-pole Elmore approximation, 10–90 % rise ≈ 2.2 τ.

| Net | τ to the far pin | 10–90 % rise | Bit rate that keeps ≥ 4 rise times per bit | Sync pulse (94 ns) reaches VIH? |
|---|---|---|---|---|
| Today's single-bench loop (measured reference) | 21–48 ns | 46–105 ns | ≈ 2.4 Mbit/s; **measured** 1 Mbit/s PASS, 2.656 Mbit/s 20/20 frames (`dual` §1.3) | — |
| Options 5/6 (same topology as today's loop) | 21–48 ns | 46–105 ns | ≈ 2.4 Mbit/s | probably yes (reaches 86–99 %) |
| Option 4, 4-net (2 nodes, 2 × 150 Ω, 1 coax) | 77–109 ns | 170–240 ns | ≈ 1 Mbit/s | marginal to no (58–71 %) |
| Option 4, 2-net (4 nodes, 4 × 150 Ω, ≈ 3 coax) | 165–233 ns | 360–510 ns | ≈ 0.5 Mbit/s | no (33–43 %) |
| Open-drain, internal pull-ups (2–4 in parallel, ≈ 6–28 kΩ) | 4–10 µs | 8–22 µs | ≈ 10–20 kbit/s | — |
| Open-drain, external 2.2 kΩ pull-up | 0.7–1.7 µs | 1.5–3.6 µs | ≈ 70–150 kbit/s | — |

All of this is *estimate*. The measured MUX-path edges were faster than the suitability estimate (6–21 ns, #16). The pair self-check (L0-XBN.d, `dual` §5.4) must replace these numbers before any limit is set.

Low level with a stiff pull-up (*estimate*): with an external pull-up R_PU at the node and the driver low at the far end, the node sits at 3.3 V × R_path / (R_PU + R_path). In option 4, R_path ≈ RON + 150 Ω = 220–310 Ω. With 2.2 kΩ that gives 0.30–0.41 V (safe); with 1 kΩ, 0.60–0.78 V (close to VIL 0.99 V). Options 5/6 have R_path = RON only.

---

## 2. Core API coverage by interface

| Interface | Core calls (module) | Pins in Core's devicetree | Status |
|---|---|---|---|
| GPIO | `spin.gpio.configurePin/setPin/resetPin/togglePin/writePin/readPin` (`GpioHAL.h:154-226`) | all header pins | **Core**. `configurePin` passes Zephyr `gpio_flags_t`, so `GPIO_OPEN_DRAIN` works but has no Core name (`GpioHAL.cpp:46`). No interrupt call: EXTI is **Zephyr only** |
| LED | `spin.led` | PA5 (also DAC1 OUT2) | Core |
| DAC | `spin.dac.initConstValue/setConstValue/slopeCompensation/currentModeInit` (`DacHAL.h:55-99`) | DAC1 PA4, PA5; DAC2 PA6; DAC3 internal (`spin.dts:282-299`) | Core |
| Comparator | `spin.comp.initialize(1 or 3)` (`CompHAL.cpp:37-42`) | COMP1+ PA1, COMP3+ PC1; minus from DAC3/DAC1; outputs not put on pins (`comparator_driver.c:38-89`) | Core |
| ADC | `spin.data.enableAcquisition/start/getLatestValue/peekLatestValue/triggerAcquisition…` (`DataAPI.h:143-625`) | ADC1 PC0–PC3, ADC2 PA0, PA1, PA6, PC4, ADC3 PB1, ADC4 PB15, ADC5 PA8, PA9 (`spin.dts:238-276`) | Core |
| HRTIM PWM | `spin.pwm.*` (`PwmHAL.h:72-563`) | CHA PA8/PA9, CHB PA10/PA11, CHC PB12/PB13, CHD PB14/PB15, CHE PC8/PC9, CHF PC6/PC7 (`zephyr/dts/hrtim.dtsi:23-48`) | Core |
| HRTIM external events | `spin.pwm.setEev` only selects EEV4/EEV5, wired to COMP1/COMP3 (`hrtim.c:472-500`) | none from pins | **none** for pin EEVs |
| HRTIM fault inputs | Safety API uses COMP and ADC watchdog sources; FLT1 pin only as an idle sentinel (`safety_trips.c:250,540,828-841`) | FLT1 = PA12 (not routable) | **none** for pin faults |
| Encoder | `spin.timer.startLogIncrementalEncoder/getIncrementalEncoderValue` (`TimerHAL.h:59-75`) | TIM3 PC6/PC7 + ETR PD2; TIM4 PB6/PB7 + ETR PB3 (`spin.dts:195-211`; `pinctrl.dtsi`) | Core |
| Hall, index, Sin/Cos | position API on `luizvilla/Core` `positionAPI_corrected` (`dual` §4.2) | PC6, PC7, PD2; PC5, PA4 | **not on Staging** |
| Input capture, TIM PWM outputs, LPTIM | none (`timer.h`: TIM3/4 encoder, TIM6/7 interrupts) | — | **none** (Zephyr `counter`/`pwm` capture) |
| USART1 | `spin.uart.usart1Init/usart1ReadChar/usart1WriteChar/usart1SwapRxTx` (`UartHAL.h:41-69`), needs `CONFIG_OWNTECH_UART_API` and usart1 in DT (`Kconfig`) | only the O2 overlay or a test overlay: PB6/PB7 (`o2_v1_1_2.overlay:291-296`; `tests/firmware/io/app.overlay`) | Core |
| USART3 / RS485 | `communication.rs485.configure/configureCustom/startTransmission/turnOnCommunication/turnOffCommunication` (`Rs485Communication.h`) | PC10 TX, PC11 RX (shield overlays), DE PB14 AF7 set in code (`Rs485.cpp:203-224`) | Core (experimental module) |
| Analog bus | `communication.analog.init/setAnalogCommValue/getAnalogCommValue` | DAC2 PA6 → ADC2 PC4 (`AnalogCommunication.cpp:43-48`) | Core |
| HRTIM sync | `communication.sync.initMaster/initSlave` | SCOUT PB1 AF13; SCIN PB6 AF12, or PB2 AF13 on Twist 1.4.1 only (`SyncCommunication.cpp:35-96`) | Core |
| CAN | `communication.can.*` (15 calls, ThingSet over CAN, `CanCommunication.h:45-144`) | FDCAN2 RX PB5, TX PB6 on Twist 1.4.x / Ownverter 1.x; FDCAN1 PB8/PB9 on older shields and O2 | Core |
| LPUART1 | none | PA2 TX / PA3 RX at 115200, enabled in `spin.dts:184-189` | **Zephyr only** |
| USART2, UART4, UART5 | none | none (overlay needed) | **Zephyr only** |
| SPI | none | SPI3 in the O2 overlay only: NSS PA4, SCK PC10, MISO PB4, MOSI PB5 (`o2_v1_1_2.overlay:300-304`) | **Zephyr only** |
| I2C | none | none | **Zephyr only** |
| OPAMP | none | — | **none** in Core; the local Zephyr 4.4.2 package has an STM32 OPAMP driver (*not checked against Core's pinned Zephyr*) |
| USB | CDC ACM console (`spin.dts:169-181`), boot-mode trick (`hardware_auto_configuration.cpp:160-183`) | PA11/PA12 | Zephyr; never on a net |

The coverage gaps on `main` already list the 15 CAN calls as `second-spin` (`tests/coverage_gaps.json`, `reasons.second-spin`). L0-COM-31 (sync slave) is blocked for the same reason (`tests/catalogue.json`, L0-COM-31).

---

## 3. The table: interface by interface

**Key** (the same as `options`): ✔ runs; ✔\* runs, but limits or baselines are recorded again; ⟳ runs after a rewrite with CUT B as the far end; ✘ not possible with this wiring; ? possible if a measurement first shows it works; +W needs extra wiring outside the SPOC. Here "✔ (≤ X)" means it runs at the reduced speed X (*estimate*, §1.3). "4-sb" = option 4 single-bench cabling, "4-2n" = 2-net cabling, "4-4n" = 4-net cabling. Spin pins are given as *Spin pin (MCU pin)*.

| # | Interface / test | Spin pins | In Core API? | Lines needed, pins per net | Speed needed vs what a net carries | 4-sb | 4-2n | 4-4n | 5 | 6 | Extra wiring | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Pair self-check: continuity, isolation, edge per net (L0-XBN) | any, e.g. 12 (PA8) | test infrastructure (`spin.gpio`) | 1 per net, 1 pin per CUT | it *measures* §1.3 | ✘ | ✔ | ✔ | ✔ | ✔ | none | Runs first. Its edge and pulse figures turn every **?** below into ✔ or ✘. |
| 2 | GPIO level A→B and B→A (`readPin`, `INPUT`, `INPUT_PULLUP`) | any header pin but 59; today's 19 (PC12) → 22 (PC13) | **Core**: `spin.gpio.*` | 1, 1 per CUT | DC–kHz; any net | ✘ | ✔ | ✔ | ✔ | ✔ | none | Migrates L0-IOM-20 (⟳). Closes gap L0-IOM-35 (input seen on the scope) on a scoped net. |
| 3 | GPIO open-drain + pull-up, wired-AND | any | **Core call, Zephyr flag** (`configurePin(pin, GPIO_OUTPUT \| GPIO_OPEN_DRAIN)`) | 1, ≥ 1 per CUT | slow; also measures pull-up rise | ✘ | ✔ | ✔ | ✔ | ✔ | none | Prerequisite for rows 11, 20, 21, 23. |
| 4 | GPIO edge interrupts (EXTI): count and latency | any (one pin per EXTI line number) | **Zephyr only** (`gpio_add_callback`) | 1 | pulses ≥ 20 ns (DS12288 Table 64) | ✘ | ✔ | ✔ | ✔ | ✔ | none | B sends N pulses, A counts. Latency on the scope only on a scoped net. |
| 5 | USART1 round trip (`spin.uart`) | TX 55 (PB6), RX 56 (PB7); alt. TX 35 (PC4)/14 (PA9), RX 43 (PC5)/15 (PA10) | **Core**: `usart1Init/WriteChar/ReadChar` | 2 (A.TX→B.RX, B.TX→A.RX), 1 per CUT | Core fixes 9600 baud: far below any net | ✘ | ✔ | ✔ | ✔ | ✔ | none | Migrates L0-IOM-21 (⟳). #79 (PC5 left on USART1 RX) must be handled on both CUTs. |
| 6 | `usart1SwapRxTx` seen from outside | 55 (PB6), 56 (PB7) | **Core** | 2 (B listens on both A pins) | 9600 | ✘ | ✔ | ✔ | ✔ | ✔ | none | B shows which A pin carries TX after the swap. Today the MUX path cannot judge PB7 (L0-IOM-15). |
| 7 | RS485 frames on USART3, round trip | TX 16 (PC10), RX 17 (PC11), DE 5 (PB14) | **Core**: `rs485.configure/configureCustom/startTransmission/turnOn/OffCommunication` | 2, 1 per CUT | default 10.625 Mbit/s: no net carries it. 1 Mbit/s via `configureCustom`: 5/6 ✔ (same topology as today's PASS); 4-4n ≈ 1 Mbit/s (?); 4-2n ≈ 0.5 Mbit/s | ✘ | ✔ (≤ 250 kbit/s) | ✔ (≤ 500 kbit/s); ? at 1 Mbit/s | ✔ | ✔ | none | Migrates L0-COM-20/21 (⟳). The far end has its own crystal: baud tolerance is real. |
| 8 | RS485 DE timing against the frame, seen on the scope | + DE 5 (PB14) | **Core** (`configure` sets DEAT/DEDT 31) | TX + DE (+ RX) = 2–3 | µs edges | ✘ | ✔ (one direction: TX and DE on the two nets) | ✔ | ✔ (DE on net 1 or 4) | ✔ | none | L0-COM-06 already checks DE on one CUT. The pair adds DE against B's receive. |
| 9 | #88 mismatch: A `configure(SPEED_2M)`, B `configureCustom(2656250)` | as row 7 | **Core** | 1–2 | needs ≥ 2.66 Mbit/s | ✘ | ✘ | ? (unlikely) | ? (likely: 20/20 on today's loop) | ? (likely) | none | The "fails before, passes after" row for #88. Only options 5/6 are likely to carry it. |
| 10 | RS485 electrical layer (A/B differential, termination, fail-safe) | — | **Core** sets the USART only | — | — | ✘ | ✘ | ✘ | ✘ | ✘ | +W: two transceivers, or test on Twist | The bare Spin has no transceiver (Spin schematic). The pair tests logic levels only. |
| 11 | USART single-wire half-duplex bus (HDSEL, TX open-drain) | any USART TX pin: 55 (PB6), 16 (PC10), 14 (PA9), 51 (PA2), 21 (PB9), 41 (PB10), 19 (PC12, UART5) | **Zephyr only** (`single-wire` DT property of `st,stm32-uart`) | 1, 1 per CUT | pull-up limited: ≈ 10–20 kbit/s internal, ≈ 100 kbit/s with 2.2 kΩ | ✘ | ✔ (reduced) | ✔ (reduced) | ✔ (reduced) | ✔ (reduced) | optional pull-up | RM0440 §40.5.15: TX must be "alternate function open-drain with an external pull-up". The only true multi-drop bus that fits one pin per CUT. |
| 12 | Multi-drop logic-level bus with full-duplex USARTs (each node hears the line on RX) | 16 (PC10) + 17 (PC11) on each CUT | **Core** rs485, TX made open-drain in a test overlay (`drive-open-drain`) | 1 net, **2 per CUT (4 pins)** | pull-up limited | ✘ | ✔ (reduced) | ✘ | ✘ | ✘ | 4-4n/5/6: +W TX–RX jumper on each CUT header | The Twist/MMC bus shape: every node also receives its own frame. |
| 13 | LPUART1 round trip | TX 51 (PA2), RX 52 (PA3); alt. TX 1 (PB11)/25 (PC1), RX 41 (PB10)/24 (PC0) | **Zephyr only** (enabled in `spin.dts`) | 2 | 115200 | ✘ | ✔ | ✔ | ✔ | ✔ | none | Tests Zephyr's driver and the board DT, not Core. Low value. |
| 14 | USART2, UART4, UART5 round trip | USART2 51/52 (PA2/PA3), 47/48 (PA14/PA15), 50/20 (PB3/PB4); UART4 16/17 (PC10/PC11); UART5 19 (PC12)/49 (PD2) | **Zephyr only** (overlay needed) | 2 | any | ✘ | ✔ | ✔ | ✔ | ✔ | none | Low value: no Core code. |
| 15 | UART RTS/CTS flow control | USART2 CTS 29 (PA0), RTS 30 (PA1); USART3 CTS 4 (PB13), RTS 5 (PB14). USART1 CTS/RTS are PA11/PA12: **no route** | **Zephyr only** | 4 (TX, RX, RTS→CTS both ways) | any | ✘ | ✘ | ✔ | ✔ | ✔ | none | USART1 flow control can never pass the mux. |
| 16 | SPI full duplex, A master, B slave, software NSS | SPI1 SCK 32 (PA5, LED)/50 (PB3), MISO 34 (PA6)/20 (PB4), MOSI 44 (PA7)/53 (PB5); SPI2 SCK 4 (PB13), MISO 5 (PB14)/15 (PA10), MOSI 6 (PB15); SPI3 SCK 50 (PB3)/16 (PC10), MISO 20 (PB4)/17 (PC11), MOSI 53 (PB5)/19 (PC12) | **Zephyr only** (SPI3 in the O2 overlay) | 3 (SCK, MOSI A→B; MISO B→A) | chip: 75 MHz; nets: ≈ 1 MHz (5/6), ≈ 250–500 kHz (option 4) | ✘ | ✘ | ✔ (≤ 500 kHz) | ✔ (≤ 1 MHz) | ✔ (≤ 1 MHz) | none | No Core code to test today. |
| 17 | SPI with hardware NSS | + NSS 2 (PB12, SPI2), 45 (PA4)/48 (PA15) (SPI1/3) | **Zephyr only** | 4 | as row 16 | ✘ | ✘ | ✔ (all 4 nets; scope loses 2 nets or the probes) | ✔ | ✔ | none | PB12 is a direct-probe pin on CUT A: use SPI1/SPI3 NSS there. |
| 18 | SPI 3-wire half duplex (BIDIMODE) | SCK + one data pin | **Zephyr only** (`SPI_HALF_DUPLEX`, present in Zephyr's `spi_stm32.c`) | 2 | as row 16 | ✘ | ✔ (≤ 250 kHz) | ✔ | ✔ | ✔ | none | The only SPI shape that fits the 2-net cabling. |
| 19 | I2C controller A ↔ target B | I2C3 SCL 10 (PC8), SDA 11 (PC9); I2C4 SCL 7 (PC6), SDA 9 (PC7); I2C2 SCL 35 (PC4)/14 (PA9), SDA 12 (PA8); I2C1 SCL 58 (PB8)/48 (PA15), SDA 21 (PB9)/56 (PB7) | **Zephyr only** (no Core call, no overlay enables I2C) | 2 (SCL, SDA), open-drain + pull-up, 1 per CUT | 100 kHz needs ≤ 1 µs rise: external ≈ 2.2 kΩ. Internal pull-ups: ≈ 10 kHz. Fm+ 1 MHz: no net | ✘ | ✔ (≈ 10 kHz; 100 kHz +W) | ✔ (same) | ✔ (same) | ✔ (same) | 100 kHz: pull-ups to 3.3 V (option 4: at a BNC T; 5/6: soldered at a TP, permanent on that net) | RM0440 §39.4.9: SCLH counts from the detected SCL high, so a slow rise stretches the clock instead of breaking it. Avoid PB8 (BOOT0) and PA13/PA14 (SWD). |
| 20 | I2C multi-controller arbitration and clock stretching | as row 19 | **Zephyr only** | 2, 1 per CUT | as row 19 | ✘ | ✔ (reduced) | ✔ (reduced) | ✔ (reduced) | ✔ (reduced) | as row 19 | Both CUTs act as controllers. |
| 21 | CAN between two nodes: ThingSet over CAN (`communication.can`, 15 calls) | FDCAN2 RX 53 (PB5), TX 55 (PB6) on Twist 1.4.x; alt. FDCAN2 2/4 (PB12/PB13), FDCAN1 58/21 (PB8/PB9), FDCAN3 12/48 (PA8/PA15), 50/20 (PB3/PB4) | **Core**: `can.get/setCanNodeAddr`, `get/setCtrlEnable`, `get/setCtrlReference`, `getStartStopState`, `get/setControlPeriod`, `start/stopSlaveDevice`, `get/setBroadcastEnable`, `get/setBroadcastPeriod` | wired-AND: TX (open-drain) + RX of each node on one line = **4 pins, 2 per CUT** | overlay: 500 kbit/s nominal, 2 Mbit/s data. Net: ≈ 10 kbit/s with internal pull-ups, ≈ 100–125 kbit/s with 2.2 kΩ. FD data phase: no | ✘ | ? (reduced rate, pull-up) | +W | +W | +W | 4-4n/5/6: TX–RX jumper on each CUT header, or two transceivers. Any option: pull-up for > 10 kbit/s | Closes L0-COM-30 and the 15 `second-spin` gaps. A jumper on PB5–PB6 blocks USART1, TIM4 and SCIN tests on that CUT: put it on FDCAN3 pins and change the test overlay. |
| 22 | CAN single node, external loopback | TX pin seen through the MUX | **Zephyr only** (`CAN_MODE_LOOPBACK`; FDCAN_TEST.LBCK, RM0440 §44.3.4) | 0 | — | ✔ | ✔ | ✔ | ✔ | ✔ | none | Runs on one bench today. It checks the controller and bit timing, not the ThingSet exchange with a peer. |
| 23 | Twist shared SYNC line: SCOUT and SCIN of each board on one wire, slave SCOUT high-Z | 37 (PB1) + 42 (PB2) on each CUT | **Core** `sync.initSlave` (main leaves PB1 alone; Lille sets it input) | 1 net, **2 per CUT** | 94 ns pulse over 4 nodes | ✘ | ? (unlikely, §1.3) | ✘ | ✘ | ✘ | +W | The only option with 2 pins per CUT is the 2-net cabling, and it is the slowest. Elsewhere, read the slave's PB1 mode over SWD instead. |
| 24 | HRTIM sync: SCOUT pulse reaches SCIN | SCOUT 37 (PB1) AF13 (alt. 50 (PB3) AF12); SCIN 55 (PB6) AF12 or 42 (PB2) AF13 | **Core**: `sync.initMaster/initSlave` | 1, 1 per CUT | 94.1 ns pulse must reach 2.31 V: τ ≤ ≈ 78 ns | ✘ | ? (unlikely) | ? (unlikely) | ? (likely) | ? (likely) | if it fails: +W a direct wire PB1→SCIN between the CUT headers | L0-COM-31. Watch SCIN on a scoped net (5/6: net 1 or 4). |
| 25 | Sync slave logic with a fake master (CUT B pulse, ≈ 1 µs wide, period P, pulses dropped on purpose) | B: any GPIO/timer pin → A SCIN | **Core** `sync.initSlave` on A | 1 | µs pulses: any net | ✘ | ✔ | ✔ | ✔ | ✔ | none | Tests reset-on-sync, lock, missed pulses and re-acquisition without the 94 ns link. SCIN is edge-sensitive (RM0440 §28.3.19). |
| 26 | Slave PWM locked to the master (period and phase) | A leg on a direct probe: 14 (PA9) or 2 (PB12); B leg (e.g. 12 (PA8)) on a scoped net | **Core**: `spin.pwm.*` + `sync` | sync + B's leg = 2 | phase to tens of ns; the MUX path is −3.3 to +1.9 ns against the probes (#16) | ✘ | ? (sync link) | ? | ? | ? | none (ns-level phase needs a probe moved to CUT B) | With row 25's fake master, the same checks become ✔. |
| 27 | Synchronised RS485 slots (Lille branch: `configureSynchronous`, `prepareSynchronizedTransmission`, `receivedSize`, `dispatchErrors`) | sync 37 (PB1) → 42 (PB2); USART3 16/17 (PC10/PC11) | **not on Staging** (branch only, §4) | sync + A.TX→B.RX + B.TX→A.RX = **3**; or sync + one bus net (row 12 shape) | branch: 21.25 Mbit/s and 12 µs slots. Nets: ≤ ≈ 2.4 Mbit/s → reduced baud and a longer control period | ✘ | ? (sync; bus shape, reduced) | ? (sync) | ? (sync) | ? (sync) | as row 24 | With row 25's fake master instead of SCOUT, the slot logic becomes ✔ in 4-4n/5/6. |
| 28 | Slot timing on the scope: TX starts `delay_us` after the boundary | sync net + TX net, both scoped | not on Staging | 2 scoped nets | µs | ✘ | ? | ? (4 scoped nets without probes) | ? (nets 1 and 4) | ? (nets 1 and 4) | none | One scope, one time base for both boards. |
| 29 | Encoder A/B count and direction (`spin.timer`) | TIM3: 7 (PC6), 9 (PC7); TIM4: 55 (PB6), 56 (PB7) | **Core**: `startLogIncrementalEncoder/getIncrementalEncoderValue` | 2, 1 per CUT | 20 µs states (measured on today's loop) | ✘ | ✔ | ✔ | ✔ | ✔ | none | Migrates L0-IOM-22 (⟳). CUT B bit-bangs or uses an HRTIM pair at ±90° (`dual` §4.2). |
| 30 | Encoder with no index connected (#78) | + ETR 49 (PD2) left open | **Core** | 2 | as row 29 | ✘ | ✔ | ✔ | ✔ | ✔ | none | Today needs a pull-down over SWD. |
| 31 | Encoder index Z: polarity × the 4 A/B states | + 49 (PD2) | **not on Staging** (position API branch) | **3** | as row 29 | ✘ | ✘ | ✔ (supervised) | ✔ | ✔ | none | |
| 32 | Hall A/B/C, 6 steps | 7 (PC6), 9 (PC7), 49 (PD2) | **not on Staging** (position API); on `main`, three GPIO reads | **3** | slow | ✘ | ✘ | ✔ (supervised) | ✔ | ✔ | none | |
| 33 | Glitch on an encoder line (CH1 filter fDTS/16 N=5, CH2 none) | as row 29 | **Core** (timer driver) | 2 | glitches 0.2–2 µs: 5/6 carry all; option 4 needs ≥ ≈ 0.5 µs | ✘ | ✔ (≥ 0.5 µs) | ✔ (≥ 0.3 µs) | ✔ | ✔ | none | CUT B inserts the glitch on the line it already drives. |
| 34 | Counter wrap with CPR not dividing 65536 | as row 29 | position API (not on Staging) | 2 | long count streams | ✘ | ✔ | ✔ | ✔ | ✔ | none | Candidate bug in `dual` §4.2. |
| 35 | Input capture: CUT B measures A's PWM frequency and duty (TIM2, 32 bits, 5.9 ns) | TIM2 CH1 29 (PA0)/48 (PA15), CH2 30 (PA1)/50 (PB3), CH3 14 (PA9)/41 (PB10), CH4 15 (PA10)/1 (PB11) | **none** in Core (Zephyr `counter`/`pwm` capture) | 1 per watched leg | edges degraded: ± tens of ns | ✘ | ✔ | ✔ | ✔ | ✔ | none | Test infrastructure: an observer on nets 2 and 3, which the scope cannot see in 5/6. |
| 36 | HRTIM external events from pins (EEV1–10) | EEV1 19 (PC12), EEV2 17 (PC11), EEV3 56 (PB7), EEV4 55 (PB6), EEV5 21 (PB9), EEV6 53 (PB5), EEV7 20 (PB4), EEV8 58 (PB8), EEV9 50 (PB3), EEV10 43 (PC5)/7 (PC6) | **none** (Core uses COMP1→EEV4, COMP3→EEV5 only) | 1 | ns–µs | ✘ | ✔ | ✔ | ✔ | ✔ | none | Worth a test only once Core exposes pin events. |
| 37 | HRTIM fault inputs from pins | FLT2 48 (PA15), FLT3 41 (PB10), FLT4 1 (PB11), FLT5 31 (PB0)/9 (PC7), FLT6 16 (PC10); FLT1 = PA12: no route | **none** (Safety API uses internal sources) | 1 | ns–µs | ✘ | ✔ | ✔ | ✔ | ✔ | none | An external trip from an independent board. Same remark as row 36. |
| 38 | Analog bus A→B (`communication.analog`) | DAC2 34 (PA6) → ADC2 35 (PC4) | **Core**: `analog.init/setAnalogCommValue/getAnalogCommValue` | 1 (point to point); or a 3-pin bus A.PA6 + A.PC4 + B.PC4 | DC | ✘ | ✔ (also the 3-pin bus) | ✔ | ✔ | ✔ | none | Migrates L0-COM-22 (⟳). Close the route after `analog.init()` (#79). |
| 39 | DAC of A read by the ADC of B (`spin.dac` + `spin.data`) | DAC 45 (PA4), 34 (PA6), 32 (PA5, LED) → ADC 24–27 (PC0–PC3), 29 (PA0), 30 (PA1), 37 (PB1), 6 (PB15), 12 (PA8), 14 (PA9), 35 (PC4) | **Core**: `dac.initConstValue/setConstValue`, `data.enableAcquisition/start/getLatestValue` | 1 | DC; DAC settling 1.6 µs typ (suitability) | ✘ | ✔\* (300 Ω in the path) | ✔\* | ✔ | ✔ | none | An independent reference for L0-ADC-02 (⟳). |
| 40 | Comparator input driven by B's DAC (`spin.comp`) | COMP1+ 30 (PA1), COMP3+ 25 (PC1) | **Core**: `comp.initialize` (+ `dac`) | 1 per comparator | DC steps | ✘ | ✔ | ✔ | ✔ | ✔ | none | Migrates L0-IOM-23 (⟳). Comparator output pins (gap L0-IOM-33) are not set by Core. |
| 41 | Safety hardware trips driven by an independent board (COMP→FLT, ADC watchdog→EEV→FLT), incl. two current pins at once | the shield's sensor pins (e.g. Twist I1_LOW, I2_LOW, V_HIGH) | **Core**: `safety.setTripThreshold/getFault/clearFault/…` | 1–2 | steps; latency on a direct probe | ✘ (injector only) | ✔ | ✔ | ✔ | ✔ (and A's injector on net 3) | none | Migrates L0-TRP/L0-EDG/L0-LAT (⟳). |
| 42 | ADC sampling aligned across boards (sync + `spin.data`) | sync pins + one ADC pin each | **Core** | sync + 1 | as row 24 | ✘ | ? | ? | ? | ? | as row 24 | Needs row 24 or row 25 first. |
| 43 | OPAMP follower/PGA between boards | OPAMP1 out 51 (PA2), OPAMP2 34 (PA6), OPAMP3 37 (PB1), OPAMP4 2 (PB12), OPAMP5 12 (PA8), OPAMP6 1 (PB11) | **none** | 1 | DC | ✘ | ✔ | ✔ | ✔ | ✔ | none | Nothing of Core to test until an API exists. |
| 44 | USB device | PA11/PA12 | Zephyr (CDC ACM console, used by Core) | — | — | ✘ | ✘ | ✘ | ✘ | ✘ | — | Not on the mux. The host already tests it over each Spin's own cable. |
| 45 | Other peripherals: QUADSPI, SAI/I2S, UCPD (PB4/PB6 CC), IrDA, LIN, USART synchronous/smartcard, SWD pins PA13/PA14 as I/O, NRST | various | **none** | — | — | ✘ | ✘ | ✘ | ✘ | ✘ | — | No Core code, no Spin use case. Not worth a pair test. PA13/PA14 carry SWD on the bench. |

**Counting the marks** (✔, ✔\*, ✔ at reduced speed and ✔ supervised count as runnable; ? and +W do not):

| | 4-sb | 4-2n | 4-4n | 5 | 6 |
|---|---|---|---|---|---|
| Runs | 1 (row 22) | 29 | 33 | 33 | 33 |
| ? | 0 | 7 | 6 | 6 | 6 |
| +W | 0 | 0 | 1 | 1 | 1 |
| ✘ | 44 | 9 | 5 | 5 | 5 |

Option 4's 4-net cabling and options 5/6 hold the same rows. They differ in **speed**: in option 4, row 7 runs only at ≤ 500 kbit/s, rows 16–18 at ≤ 500 kHz, and rows 9 and 24 are unlikely (*estimates*, §1.3). They also differ in **scope view** and in who recables (option 4's 4-net cabling is supervised). The 2-net cabling loses the 3+-net rows (15–17, 31, 32) and is the only one that holds the bus rows (12 runs; 21 and 23 are ?).

---

## 4. The two external branches

### 4.1 What they are

| | `jalinei/Core` `lille_synchronous` | `Ayoub-Farah/CORE` `main_test_synchro_RS485` |
|---|---|---|
| Head | `1e572d0` (2026-10-09) | `b90d9b9` (2026-10-09) |
| Fork point | upstream Core `f08a7dc` (2025-05-06) | the same |
| Commits on top | ≈ 50: MMC application work by Ana Luiza Haas Bezerra (2025-09 to 2026-06), then 13 Core commits by Jean Alinei (2026-10-07 to 10-09) and one by Ayoub Farah | the same commits merged up to 2026-10-07, plus "Update SCOUT GPIO mode" |
| Difference | 2 extra commits: the RS485 trigger moves from DMA2 ch1 to DMA1 ch8 with fixed priorities (`92cc12b`); TIM2 keeps running between triggers (`1e572d0`) | the older DMA2 ch1 trigger. Its "SCOUT GPIO mode" change is also on `lille_synchronous` as `df67ee6` |

So **`lille_synchronous` is the current version**. Ayoub's branch is an earlier snapshot of it. Everything below refers to `lille@1e572d0`.

### 4.2 What it changes in Core (diff against `f08a7dc`)

- **HRTIM sync, master** (`SyncCommunication.cpp`, `hrtim.c`, `stm32_timer_driver.c`): PB1 starts closed (GPIO output low). TIM2 CH2, a zero-latency interrupt, opens PB1 (SCOUT) and the ITR10 gate **3 µs before each control boundary**. The repetition interrupt closes them. The comment gives the reason: "The ZLI handler reaches PB1 about 1.44 us after CH2 on SPIN" (`stm32_timer_driver.c:35-36` on the branch). The old "open PB1 for 1 µs inside the interrupt" code is removed from `_hrtim_callback()`.
- **HRTIM sync, slave**: `initSlave()` also enables start-on-sync, stops and restarts Timer A, and sets SYNCOUT = Timer A start. Timer A resets on MASTER_PER, so each local master rollover reaches ITR10 (comment cites RM0440 §28.3.19). **PB1 becomes a high-impedance input on the slave**, "TWIST connects SCOUT and SCIN to the shared SYNC line. Leave SCOUT high impedance on the slave so it cannot clamp the master's pulses." **SCIN moves to PB2 for Twist 1.4.0/1.4.1/1.4.2 and Ownverter 1.0.0/1.1.0**; PB6 stays for older shields.
- **TIM2 becomes a Core timer** (`spin.dts`, `nucleo_g474re.overlay`: `&timers2 { status = "okay"; }`; `timer.h`: `timer2_master_sync_configure/event/stop`, `timer2_slave_sync_configure/event`, `timer2_sync_enabled/stop`, `timer2_compare_disarm`, and new `timer_config_t` fields `timer_compare_t_usec`, `timer_enable_compare_dma`). TIM2 timing is derived from the HRTIM registers (`_configure_sync_timing()` in `hrtim.c`). The first callback arms phase acquisition; a missed trigger re-acquires phase.
- **HRTIM periodic event calls now return errors**: `hrtim_PeriodicEvent_configure/_en/_SetRep` return `int` (−EINVAL for a repetition of 0 or > 256 or a bad Timer A setup, −EBUSY while a synchronised timer runs). `PwmHAL` prints the error. `task.createCritical` fails if the HRTIM rejects the timing.
- **Synchronous RS485** (`Rs485Communication.h`, `Rs485.cpp`, new `communication_dispatch.{h,cpp}`): `configureSynchronous(tx, tx_size, rx_ring, rx_snapshot, rx_size, delay_us, baudrate = 10625000, oversampling_8)`, `receivedSize()`, `dispatchErrors()`, `transmissionBusy()`, `configureSynchronizedTransmission(delay_us)`, `prepareSynchronizedTransmission()`, `stopSynchronizedTransmission()`, and the error enum `RS485_ERROR_RX_OVERRUN/FRAMING/NOISE/PARITY/RX_DMA/TX_DMA/TRIGGER_DMA`. TIM2 CH1 starts the DMA transmission `delay_us` after the boundary with no CPU interrupt. Reception has no interrupt: the task API calls `communication_dispatch()` before each critical task, which copies the new bytes from a DMA ring into a snapshot (`uninterruptible_synchronous_task.cpp`).
- **Resources taken**: TIM2 (CH1, CH2), DMA1 channel 8, a zero-latency interrupt. Comments warn that other zero-latency interrupts can delay CH2, and that the PWM period must exceed 3 µs.
- Not Core: `src/main.cpp` (the MMC application), `src/README.md`, `platformio.ini` (examples from `analuhaas/examples`), `zephyr/CMakeLists.txt` (default shield `twist_v1_4_2`).

### 4.3 How it was tested, and what it says about Staging `main`

- **How**: by hand, on a powered MMC stack: one lead board and up to 10 Twist submodules, linked by RJ45 cables (RS485 and sync), with a PicoScope and 6 V supplies. The application uses a 200 µs control period, 21.25 Mbit/s (10.625 Mbit/s with oversampling by 8), and slots at 60 µs + 12 µs × module ID (`lille@1e572d0 src/main.cpp:508-527,895-917`). The code still says "Verify these deadlines on hardware" (`main.cpp:509-512`). **The branch has no automated test and no `tests/` change.** *Sourced.*
- **Against Staging `main`** (`0a910e87`), *inference*:
  - The SCIN pin: `main` still uses PB2 only for `CONFIG_SHIELD_TWIST_V1_4_1` (`SyncCommunication.cpp:74`). With the test default shield (Twist 1.4.2), `initSlave()` configures PB6, which that overlay uses for FDCAN2 TX (`twist_v1_4_2.overlay:330-333`), while its `scin` node says PB2 (`:361-363`). L0-COM-10.b asserts the PB6 behaviour (`run.py:339`). **A real slave on a Twist 1.4.2 would listen on the wrong pin.** A pair test with SCIN wired to PB2 shows it; so does a one-line source check.
  - The SCOUT window: `main` opens PB1 for 1 µs *after* the repetition interrupt (`hrtim.c:435-443`). The SYNCOUT pulse comes from Timer A start, at the boundary. If Timer A restarts at the boundary, the pulse fires before PB1 opens, and the next one comes one PWM period later (5 µs at 200 kHz), after PB1 has closed. **On `main`, the master may emit no sync pulse at all while a critical task runs.** This can be checked on **one bench**: run `initMaster()` with a critical task, without enabling PB1 by hand, and count pulses on PB1. L0-COM-09 enables PB1 itself (`catalogue`: "PB1 enabled by the test as by a user's task"), so it cannot see this.
  - Staging `main` has moved on since `f08a7dc` (for example 326 changed lines in `hrtim.c`, communication Kconfig). Porting the branch is a merge, not a cherry-pick.

### 4.4 Behaviours a two-Spin bench should check (from the branch)

| # | Behaviour | Needs | Row in §3 |
|---|---|---|---|
| B1 | The master emits exactly one SCOUT pulse per control period, before the boundary | one bench (PB1 to the scope) | — (single CUT) |
| B2 | The slave's HRTIM master timer locks to SCIN: same period, constant phase | sync link (?) or fake master | 24, 25, 26 |
| B3 | The slave acquires phase on the first pulse and re-acquires after missed pulses | fake master that drops pulses | 25 |
| B4 | The slave leaves PB1 high-Z, so it cannot clamp a shared SYNC line | shared line (2-net) or SWD mode read | 23 |
| B5 | Each node starts TX `delay_us` after the boundary, in its slot, with bounded jitter | sync + TX on the scope | 27, 28 |
| B6 | `receivedSize()` equals the bytes since the last dispatch; a partial frame is visible | CUT B sends 1 to N bytes | 27 |
| B7 | `dispatchErrors()` flags framing (wrong baud), noise, overrun (ring overflow), and the ring resets | CUT B sends bad frames | 27 |
| B8 | `prepareSynchronizedTransmission()` returns −EBUSY while armed; `stopSynchronizedTransmission()` cancels without cutting an active frame | one bench | — |
| B9 | `hrtim_PeriodicEvent_SetRep` returns −EINVAL for 0 or > 256 and −EBUSY while synchronised; a bad Timer A setup makes `createCritical` fail | one bench | — |
| B10 | The 3 µs lead holds under load (other zero-latency interrupts) and with PWM periods near 3 µs | one bench, scope | — |

B1, B8, B9 and B10 need no second Spin. B2–B7 need the pair. At the net speeds of §1.3, B5–B7 run at a reduced baud rate (≤ 1 Mbit/s) with a longer control period (for example 500 µs and two slots). The code under test is the same, because `configureSynchronous` takes the baud rate. *Inference.*

---

## 5. Gaps and unknowns

1. **No measured edge on any coupled net.** Every speed in §1.3 is an estimate. RON at 3.3 V is not specified by TI (suitability@253c990b). The coax length and capacitance are assumed. L0-XBN.d/.e must measure them first.
2. **The sync pulse through a net** is the deciding unknown for L0-COM-31. If it fails in the chosen option, the fallback is a direct PB1→SCIN wire between the CUT headers (+W).
3. **Pull-ups**: where an external pull-up would live in options 5/6 is open. Soldered at a TP, it stays on that net for every test. A switched pull-up on a free MUX-Spin GPIO is one answer (*inference*). The low-level lift with a stiff pull-up through 150 Ω (§1.3) is an estimate.
4. **CAN wired-AND at logic level** is not shown to work with FDCAN on the G474: ACK and error frames through a slow pull-up have not been tried. The bit-time margins are estimates.
5. **Zephyr support details not checked in Core's pinned Zephyr**: USART `single-wire`, SPI half duplex, OPAMP driver. They were seen in the local `framework-zephyr` 4.4.2 package only. Core's `west.yml` and PlatformIO platform decide the real version.
6. **Spin 1.2.0 pinout**: the docs show it only as an image. This note used the 1.1.0 pinout from the SPIN repo. Not found: whether 1.2.0 changed any header pin.
7. **The position API** (rows 31, 32, 34) is not on Staging. Its pair tests wait for a Staging PR of `positionAPI_corrected`.
8. **The Lille branch is not on Staging.** Rows 27 and 28 and B5–B9 wait for a port. Its default 21.25 Mbit/s cannot be tested on any net. Only a reduced-baud variant can.
9. **Candidate bugs found here, not filed as issues**: the SCIN pin on Twist 1.4.2/Ownverter 1.x (§4.3); the SCOUT window on `main` (§4.3); Spin pin 12 → PC8 in `spin_header.dtsi:333` (should be PA8 per the Spin pinout; only pin 1 of the header map is used by shields today, so it is latent).
10. **Contention in options 5/6**: two push-pull pins in contention may pass 20 mA (DS12288 Table 15) with no series resistor. Rows that turn a pin around (I2C, half-duplex, CAN) must use open-drain, or the host must enforce one driver per net (`dual` §2.4).

---

## Sources consulted

- Core-staging `main` @ `0a910e87`: `zephyr/boards/owntech/spin/{spin.dts,spin_header.dtsi,gpio.dtsi}`, `zephyr/dts/{pinctrl.dtsi,hrtim.dtsi}`, `zephyr/boards/shields/{twist,ownverter,o2}/*.overlay`, `zephyr/modules/owntech_spin_api/zephyr/{Kconfig,public_api/SpinAPI.h,src/*HAL.{h,cpp},src/DataAPI.h,src/hardware_auto_configuration.cpp}`, `zephyr/modules/owntech_communication/zephyr/{public_api,src}/*`, `zephyr/modules/owntech_hrtim_driver/zephyr/src/hrtim.c`, `zephyr/modules/owntech_comparator_driver/zephyr/src/comparator_driver.c`, `zephyr/modules/owntech_timer_driver/zephyr/public_api/timer.h`, `zephyr/modules/owntech_safety_api/zephyr/src/safety_trips.c`, `tests/catalogue.json`, `tests/coverage_gaps.json`, `tests/common/spoc/mux_controller.py`, `tests/firmware/io/app.overlay`, `tests/l0/target_communication/run.py`.
- Local: `efforts/core-upstream/iterations/04/spoc-pair-137.md`, `docs/research/dual-spoc-coupling.md`; Core-staging `research/spoc-bench-suitability` @ `253c990b`.
- `SPOC_Software` @ `fe04fe3` (`mux-injector`): `src/main.cpp`, `README.md`, `MUX_FILES_OVERVIEW.md`. Read-only.
- `jalinei/Core` `lille_synchronous` @ `1e572d0` and `Ayoub-Farah/CORE` `main_test_synchro_RS485` @ `b90d9b9`, fetched into a scratch bare repository and compared with `git diff`/`git log` against upstream `f08a7dc` and Staging `0a910e87`. No code from them was run.
- [owntech-foundation/SPIN](https://github.com/owntech-foundation/SPIN): `Images/pinout_spin_v1.1.0.png`, `KiCAD_files/spin.kicad_sch`. [docs.owntech.org](https://docs.owntech.org/latest/spin/1.2.0/getting_started/) (Spin 1.2.0 page; GPIO API page).
- ST [RM0440 Rev 9](https://www.st.com/resource/en/reference_manual/rm0440-stm32g4-series-advanced-armbased-32bit-mcus-stmicroelectronics.pdf): §9.3.11, §9.3.15, §28.3.19, §39.4.9, §40.5.15, §40.5.20, §44.3.4. ST [DS12288 Rev 6](https://www.st.com/resource/en/datasheet/stm32g474re.pdf): Tables 8, 9, 13, 15, 54, 59, 63, 64, 89, 93.
- Zephyr `hal_stm32` `dts/st/g4/stm32g474r(b-c-e)tx-pinctrl.dtsi`; Zephyr `dts/bindings/serial/st,stm32-uart-base.yaml`, `drivers/spi/spi_stm32.c`, `drivers/opamp/` (local `framework-zephyr` 4.4.2 package).
