# L0-IOM: the IO module of the API regression suite

IO module of the API regression suite ([Regression suite module: IO](https://github.com/owntech-foundation/Core-staging/issues/40);
tiers, depth and coverage fields decided in [#35](https://github.com/owntech-foundation/Core-staging/issues/35#issuecomment-7196951762)).
It checks the 20 calls of `spin.gpio` (6), `spin.led` (3), `spin.dac` (4), `spin.comp` (1), `spin.timer` (2) and
`spin.uart` (4), and folds in **L0-DAC** (`communication.analog`, Core#168) under its IDs. It copies the layout of
[L0-PWM](../target_pwm/README.md):

- **One firmware for the module.** env `IO` ([`tests/firmware/io/`](../../firmware/io/main.cpp)) is a step executor. The
  host writes a step's arguments into `g_io_args`, then `(sequence << 8) | step` into `g_io_cmd`, over SWD. The firmware
  calls the API, puts return values in `g_io_report` and acknowledges. Shield config twist (inherited, for the analog
  bus) and usart1 on PB6 (TX) / PB7 (RX) from its `app.overlay` (the O2 wiring; RX pulled up so it idles high on a bare
  CUT).
- **Many checks per flash.** The host ([`run.py`](run.py)) judges each step from what it reads itself over SWD (GPIO
  A–D, DAC1–3, COMP, TIM3/TIM4, USART1, LPUART1, VREFBUF) and from the scope through the SPOC MUX (CH1). Each profile
  starts from a reset, not a new flash. One step (`S_GPIO_SWEEP`) snapshots the GPIO registers on the chip, so that the
  58 Spin pin numbers cost one step.
- **Expected values from an independent source**: RM0440 (register encodings: COMP INMSEL/INPSEL, TIM encoder mode,
  DAC MODE/WAVE, VREFBUF scale 0 = 2.048 V), the Spin pinout (Spin pin → MCU pin, the table of L0-PAD), the HAL headers
  (`'x'` when no character waits, comparator inputs, LED on led0 = PA5), 9600 baud and 170 MHz from `UartHAL`/`spin.dts`.

**A bare Spin only** (the SPOC CUT): it drives GPIO outputs on most pins, the DACs on PA4/PA6 and USART1.

## Checks

| Profile (fresh boot) | IDs | Calls | Depth, tier |
|---|---|---|---|
| P0 boot state | 02 | VREFBUF 2.048 V (R1), DAC2 at 2048 at boot (R2) | effect, per-PR |
| P1 GPIO | 03, 04, 05 | every Spin pin number through `configurePin/setPin/resetPin` (right MCU pin, no other, non-GPIO numbers do nothing); STM32 names on one pin per port with all six calls; INPUT/INPUT_PULLUP; `readPin` on an output and on a pulled-up unconnected input; levels on the scope | effect + signal, per-PR |
| P2 LED | 06, 07 | `turnOn/turnOff/toggle` (PA5 register and level) | effect + signal, per-PR |
| P3 spin.dac | 08, 09 | `initConstValue/setConstValue` on DAC1/2/3; PA4 voltage at 1024/2048/3072 | effect + signal, per-PR |
| P3b current mode | 10 | `currentModeInit/slopeCompensation` sawtooth registers, DAC1/DAC3 still disabled (MCR.MODE is writable only then) | effect, per-PR |
| P4 analog bus (L0-DAC) | L0-DAC-03..06 | `communication.analog.init/setAnalogCommValue`: DAC2 DOR1 and PA6 voltage at 512…3584, ±(30 mV + 3 %) | effect + signal, per-PR |
| P5 comparator | 11 | `initialize(1)`, `(3)`, `(2)` (CSR) | effect, per-PR |
| P6 encoder timers | 12 | `startLogIncrementalEncoder/getIncrementalEncoderValue` on TIMER4, TIMER3 | effect, per-PR |
| P7 UART | 13, 14, 15 | `usart1Init` registers, `usart1ReadChar` = `'x'`; `usart1WriteChar` frame on PB6 (4800 Hz square of `'U'`); `usart1SwapRxTx` (SWAP bit, TX leaves PB6) | effect + signal, per-PR |
| P8 loopbacks (MUX) | 20–23 | `readPin`, UART TX→RX, encoder count, comparator output | signal, **nightly** |

L0-DAC-00/01/02 (flash and report of the old env `DAC`) are gone: the module flashes once, so L0-IOM-00/01 cover them.
L0-DAC-03..06 keep their IDs and criteria, so their history continues.

## Scope through the MUX

CH1 only.
Pins checked on the scope: **PA7, PB2, PC12, PD2** (GPIO, one per port), **PA5** (LED), **PA4** (DAC1), **PA6** (DAC2,
L0-DAC), **PB6** (UART TX, and flat after `usart1SwapRxTx`). Logic levels: high ≥ 2.8 V, low ≤ 0.4 V (VAVG).

**PB7**: routed alone it is flat during a burst. An earlier note here (PB7 showing PB6's signal, a suspected stuck select line)
was a stale scope record, fixed in `rigol_mho.single()` ([#74](https://github.com/owntech-foundation/Core-staging/issues/74));
the MUX routes PB7 correctly.

### Gaps (catalogue rows L0-IOM-30..35, status Blocked)

| Row | What | Why |
|---|---|---|
| 30 | PA13/PA14 (Spin 46/47) as GPIO | SWD: driving them cuts the ST-Link the test reads through |
| 31 | PA11, PA12, PC14, PC15, PD0, PD1, PD3 | USB lines / not on the Spin header / not on the STM32G474RE, and no MUX input |
| 32 | DAC3 on a pin | DAC3 has no pin: registers only, its level through COMP1 in the loopback |
| 33 | Comparator output on a pin | the driver sets no COMPx_OUT alternate function: CSR VALUE only |
| 34 | Slope-compensation ramp on PA4 | moves only on HRTIM triggers (a PWM unit in current mode): belongs with the PWM/Twist current-mode checks, nightly |
| 35 | Inputs (readPin, UART RX, encoder, comparator inputs) | show nothing by themselves: the loopbacks below |

## Loopbacks (nightly)

Two CUT pins are joined through two MUX channels that a soldered wire connects: ch1–ch2 (TP1–TP3) or ch3–ch4 (TP5–TP7), the
injector off. No hand-held wire is needed. At most one of the two pins is a driven output; the routes are set on a fresh boot.

| Row | Pins | Route |
|---|---|---|
| L0-IOM-20 | PC12 → PC13 | ch1, ch2 |
| L0-IOM-21 | PB6 (TX) → PB7 (RX) | ch1, ch2 |
| L0-IOM-22 | PB4 → PC6 (A), PA15 → PC7 (B) | ch1, ch2 and ch3, ch4 |
| L0-IOM-23 | PA4 → PA1 (COMP1); PA6 → PC1 (COMP3) | ch1, ch2; ch3, ch4 |

Two rows need a register write over SWD to be repeatable, and record the result without it as INFO:

- **21**: the bootloader leaves PC4 and PC5 on USART1's alternate function (seen at the app's entry). PC5 floats: while it is
  high, USART1 hears nothing on PB7; while it is low, PB7 works (PC5 pulled each way, 2026-12-01). `.a` releases PC5; `.b` is as
  Core leaves the pins. `.c` receives three characters without reading: the newest must come back
  ([#77](https://github.com/owntech-foundation/Core-staging/issues/77); before its fix the second one stopped the firmware).
- **22**: Core enables the encoder index with a pull-up on PD2, active high, so an unconnected index resets the count every
  cycle. `.a` pulls PD2 down; `.b` leaves it unconnected.

```sh
tests/run_all.sh --l0 --target                 # in a campaign (after the SPOC tests: it reflashes the CUT)
tests/run_all.sh --l0 --target --nightly       # also L0-IOM-20..23 (loopbacks)
```

`known_failure` in [`catalogue.json`](../../catalogue.json) marks the checks that fail on `main` today, with the issue
that tracks them. Afterwards the CUT runs the IO firmware: `SPOC_CUT_DIR=<Core-CUT checkout> bash tests/common/bench_restore.sh`.

**Duration**: about 3.5 min per campaign (216 s in the campaign of 2026-11-28: build and flash ~75 s, nine profiles, 122 steps); the
nightly loopbacks add about 1 min.
