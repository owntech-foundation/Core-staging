# L0-CAL · SPOC bench calibration

Checks the SPOC bench (wires, probes, ground springs, then each channel) before any L0 case is judged on it, and records the channels' gain and the CH1 → CH4 skew for the campaign (`calibration.json` in the test-case folder).

```bash
bash tests/common/spoc_preflight.sh                       # CUT, MUX and scope answer
.venv/bin/python tests/l0/spoc_cal/trim.py                # compensation of each channel, alone
.venv/bin/python tests/l0/spoc_cal/trim.py --live --ch 3  # live reading while turning CH3's trimmer
bash tests/l0/spoc_cal/run.sh --run                       # the calibration, as a campaign of its own
```

## Bench

| Item | Setting |
|---|---|
| CUT Spin | Core-CUT (SPOC_Software `Core-CUT`, `3a5df78`), USB 2fe3:0100; drives PA8, PA9 and PB12 (Spin pins 12, 14, 2) at 1 kHz, 0.5 over `/Cut/PwmOut`. The ST-Link is on this Spin. |
| MUX Spin | Core-MUX with the injector (SPOC_Software `mux-injector`, `fe04fe3`), USB 2fe3:0100. L0-CAL routes only: `Core-MUX` `295a3f6` is enough. |
| Scope | Rigol MHO984 on USB, ×10 on all four channels. Since 2026-12-01: CH1 = BNC1, CH2 and CH3 = direct probes, CH4 = BNC4 ([below](#direct-probes-since-2026-12-01)) |
| Cables | **30 cm BNC.** With 1 m cables the scope's own FREQuency and PDUTy missed edges |
| Injection wiring | TP1–TP3 (self-injection) and TP5–TP7, both soldered; MUX Spin pins 2 and 4 to TP5 through their resistors |

![SPOC board as wired for L0](images/spoc_board.jpg)

*The SPOC board (2026-11-19).* Top: BNC1–BNC4 to the scope's CH1–CH4, each with its trimmer below it and its signal/ground test points beside it (TP1/TP2 marked CH1/GND, and so on). Short red wire: TP1 to TP3 (wire 1, self-injection). Long red wire: TP5 (CH3's signal test point) down to the two resistors on MUX Spin pins 2 (PB12, DAC level) and 4 (PB13, GPIO step) (wires 2 and 3). Bottom left: MUX Spin; bottom right: CUT Spin; each on its own USB cable. The "0x0102" written on the MUX Spin is the product ID of the firmware first found on it; Core-MUX from the branch reports 0x0100.

![SPOC bench with the MHO984](images/spoc_bench.jpg)

*The bench (2026-11-19, before the direct probes).* MHO984 CH1–CH4 to SPOC BNC1–BNC4. Use 30 cm BNC cables (CH2 here is longer and still passes L0-CAL).

## Direct probes (since 2026-12-01)

Two permanent probes on the CUT ([#16](https://github.com/owntech-foundation/Core-staging/issues/16)):

| Scope | Connection | What it shows |
|---|---|---|
| CH1 | SPOC BNC1 | any pin, through the MUX |
| CH2 | ×10 passive probe on CUT PA9 (Spin pin 14; GND on pin 13) | PWMA low side |
| CH3 | ×10 passive probe on CUT PB12 (Spin pin 2; GND on pin 3) | PWMC high side |
| CH4 | SPOC BNC4 | any pin, through the MUX |

Probes: Rigol RP3500A (500 MHz, 10:1; about 13 pF at the tip, per distributor listings). BNC2 and BNC3 are not connected to the scope. With the TP wires in, they show the same nodes as BNC1 and BNC4. PWMB is not probed: PA11 is USB.

![SPOC board with the two direct probes](images/spoc_board_probes.jpg)

*The board (2026-12-01).* Blue ring: CH2 on PA9. Magenta ring: CH3 on PB12. BNC2 and BNC3 are empty. The TP5–TP7 wire does not show in this view; the check below found it in.

![Probe tips and ground springs on the CUT](images/spoc_probe_contacts.jpg)

*Probe contacts (2026-12-01).* Left: CH2, tip on pin 14, ground spring on pin 13 (GND). Right: CH3, tip on pin 2, ground spring on pin 3 (GND). Tips and springs press on the pads; they are not soldered, so check them after the bench is moved.

![SPOC bench with the two direct probes](images/spoc_bench_probes.jpg)

*The bench (2026-12-01).* Flexible arms hold the probes; the ST-Link is on the CUT.

Measured on 2026-12-01 (Core-CUT `3a5df78`):

| Check | Result |
|---|---|
| Each probe shows only its own pin (1 kHz on one output at a time) | yes; 0.04–3.30 V (CH2), 0.02–3.28 V (CH3) |
| Compensation | CH2 98.5 %, CH3 99.0 % |
| Edge on a probe, MUX off | 10–90 % in 2.7–2.9 ns |
| Same edge, the pin also routed by the MUX | 9–16 ns |
| Dead time 100 ns on both legs: PA9 fall → PB12 rise, PB12 fall → PA9 rise | 100.11 ns, 100.34 ns |
| Dead time 200 ns on both legs, same edges | 200.19 ns, 200.36 ns |

Rules:
- **Do not route a probed pin through the MUX while timing it**: the MUX path slows the pin's own edge. PA8 and PB13, the other pins of the two legs, can be watched on CH1 and CH4.
- The dead times above are read across two legs: they are the rise dead time of PWMC and the fall dead time of PWMA, and they hold with the legs in phase. Half their difference is the skew of legs and probes together, if the dead times set are equal.
- **Wire check**: route PA8 (1 kHz) to MUX ch2 alone and it must show on CH1 (TP1–TP3 in); to MUX ch3 alone, injector off, and it must show on CH4 (TP5–TP7 in). Both were in.

**Bench state check** ([#74](https://github.com/owntech-foundation/Core-staging/issues/74)): L0-CAL checks the wires (09), the probe pins (10) and the ground springs (11) before judging anything. A mismatch is BLOCKED with its reason, and nothing else is judged. A failed or blocked L0-CAL fails the campaign and stops it there: its bench data is not trustworthy.

Ground-spring limit, per probe, between the seated and the lifted case (tip on the pin, spring lifted by hand, 2026-12-01, medians of 8):

| Probe | Spring | Peak beyond settled, rising / falling | 10–90 %, rising / falling |
|---|---|---|---|
| CH2 PA9 | seated | 0.18 / 0.24 V | 2.78 / 2.68 ns |
| CH2 PA9 | lifted | 1.25 / 1.28 V | 6.3 / 6.5 ns |
| CH3 PB12 | seated | 0.29 / 0.31 V | 2.88 / 2.85 ns |
| CH3 PB12 | lifted | 1.02 / 0.89 V | 6.5 / 10.6 ns |
| **Limit** | | **0.60 V (CH2), 0.55 V (CH3)** | **4.0 ns** |

A lifted spring also moves the cross-leg 100 ns dead times by about 2 ns (CH2: 98.1 and 102.3 ns; CH3: 101.8 and 98.8 ns). A tip off its pin is caught by 10.

Same-leg check, once, with a hand-held probe on PA8 (CH1) and the CH2 probe on PA9, Core-CUT at 200 kHz: 101.06 / 99.99 ns at 100/100 ns, 201.05 / 49.96 ns at 200/50 ns (7 captures each, spread ≤ 0.12 ns; probes not deskewed).

**Scope rules** (MHO984 fw 00.01.00): change the timebase and the channels shown only while the scope runs: on a stopped scope the next records stay coarse (4 ns between points at 20 ns/div instead of 0.2 ns), which reads as slow edges and wrong dead times. `rigol_mho` does this. `single()` runs at least 0.9 s and refuses a record identical to the one on screen before.

## Routing rules

While TP1 and TP3 are wired, SPOC CH1 and CH2 share one node (CH3 and CH4 likewise, TP5–TP7). **Never route two different CUT outputs to CH1 and CH2 while the wire is in** (it would short them), except the intended self-injection source and target.

Keep both Spins powered together: a CUT output routed to CH3 while the MUX Spin is off could back-feed its injector pins through TP5.

`MuxController.route()` disables every other route first; use `route_pair()` for two channels at once, `route_many()` for up to four.

## Criteria

| ID | What | Limit |
|---|---|---|
| L0-CAL-01 | CUT, MUX and scope answer | — |
| L0-CAL-09.a, b | TP1–TP3 / TP5–TP7 wire in (PA8 on MUX ch2 → CH1, ch3 → CH4) | shown, and not with the MUX off; else BLOCKED |
| L0-CAL-10.a, b | CH2 probe on PA9, CH3 probe on PB12 (one pin at a time) | on that channel only; else BLOCKED |
| L0-CAL-11.a–d | edges on each probe, ground spring seated | peak ≤ 0.60 V (CH2) / 0.55 V (CH3), 10–90 % ≤ 4.0 ns; else BLOCKED |
| L0-CAL-02.a–d | compensation per channel (Core4 `compensation_pct`, from the waveform) | 95–105 % |
| L0-CAL-03.a–d | scope FREQuency, median and spread of 5 | 1000 Hz ±0.1 %, spread ≤ 0.1 % |
| L0-CAL-04.a–d | scope PDUTy, median and spread of 5 | 0.5 ±0.005, spread ≤ 0.005 |
| L0-CAL-05.a–d | VTOP − VBASe, level spreads | 3.3 V ±5 %, ≤ 50 mV |
| L0-CAL-06.a–d | gain against CH1 | INFO, recorded |
| L0-CAL-07/08.d | skew CH1 → CH4, rising / falling: 50 % crossings from 5 single captures at 20 ns/div | INFO, recorded |

The skew comes from the waveforms because the scope's RRDelay read invalid and FFDelay a constant −0.2 ns on this bench. Samples are 1 ns apart (1 GSa/s): sub-nanosecond skews are interpolated. Absolute gain against a reference instrument is not covered.

Firmware pins: `CUT_FW`, `MUX_FW` in [`tests/common/spoc/__init__.py`](../../common/spoc/__init__.py). `SPOC_Software` is private: ask the maintainers for a build.

**Restoring Core-CUT** after an on-target test reflashed the CUT: `git worktree add --detach /tmp/core-cut 3a5df78` in a `SPOC_Software` clone, then `mkdir -p .pio/build/STLink/Kconfig && pio run -e STLink -t upload` there.

History and findings: [SPOC bench notes](https://github.com/luizvilla/Core/blob/safety-hw/docs/safety/spoc_bench.md) (Core2, `safety-hw`).

Each scope measurement (FREQuency, PDUTy, VTOP, VBASe) is the median of 5 valid readings. The MHO984 now and then answers a single reading as invalid while the signal is fine, so invalid readings are skipped, up to 10 readings per series, and the count skipped is shown in the measured value. A series with fewer than 5 valid readings in 10 is `invalid`: the whole series is then measured again, up to 3 times (the compensation capture too), and the measured value says `retried n times`. Still invalid after 3 retries, the criterion is `BLOCKED` (`invalid after 3 retries`), and the campaign stops as after a FAIL ([#90](https://github.com/owntech-foundation/Core-staging/issues/90), decided in [#13](https://github.com/owntech-foundation/Core-staging/issues/13#issuecomment-7379820451)). Before this, one invalid reading failed the series, and so the campaign about once in three runs ([#13](https://github.com/owntech-foundation/Core-staging/issues/13)).
