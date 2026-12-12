# L0-SHD: the Shield API with a shield overlay on the bare CUT

Tracer bullet of the **L0 Shield module** of the API regression suite
([L0 Shield module tracer bullet: Twist 1.4.2 on the bare CUT](https://github.com/owntech-foundation/Core-staging/issues/106),
spec [L0 Shield API module and overlay completeness check (Track B)](https://github.com/owntech-foundation/Core-staging/issues/103)).
It follows the L0-PWM pattern: one step-executor firmware (env `SHD`, [`tests/firmware/shield/`](../../firmware/shield/main.cpp)),
commanded over SWD, judged by the host. The firmware is built with the shield of `platformio.ini` (Twist 1.4.2), and every
result line names the overlay (`[twist_v1_4_2]`).

It **checks the chain, not the values** ([GLOSSARY.md](../../../GLOSSARY.md): overlay structure, overlay contents): what
the overlay declares is what the API drives and converts with.

## What L0 proves, and what it does not

| Proves (on a real STM32G474) | Does not prove |
|---|---|
| Each leg the overlay declares drives its own pins: driver pin, PWM pins in alternate mode, the HRTIM outputs those pins carry, at the overlay's `default-frequency` | That the power stage switches: there is no power stage |
| Each sensor is enabled on its declared ADC and converts a raw value with the overlay's own `default-gain` and `default-offset` | **Overlay contents**: whether a gain or offset matches the physical sensor. That is L2 data from the real board (calibration change class) |
| A Twist firmware drives nothing at boot | Real measurements: on the bare CUT, the sensor pins float |

An L0 pass is never a calibration.

## The bare-CUT assumption (#41)

[Regression suite module: Twist Shield on the bare CUT](https://github.com/owntech-foundation/Core-staging/issues/41)
assumed that a Twist-config firmware is safe on the bare CUT. Checked for Twist 1.4.2:

- **What a Twist firmware drives.** `shield.power` drives only the pins the overlay names: the legs' PWM pins (12, 14,
  2, 4 = PA8, PA9, PB12, PB13), driver pins (19, 22 = PC12, PC13) and capacitor pins (7, 56 = PC6, PB7), and only after
  `initBuck` / `initBoost` / `initMode` and `start`. `shield.sensors` only configures ADC inputs. At boot nothing is
  driven: **L0-SHD-02** reads every one of these pins' mode and HRTIM `OENR` before the first step.
- **What those pins meet on the SPOC.** On the bare CUT they go to the MUX inputs and, for PA9 and PB12, to the direct
  probes (1 MΩ). [L0-IOM](../target_io/README.md) already drives every Spin pin as a GPIO output on this bench. The only
  way two of these pins can be joined is a MUX route over a soldered loopback wire (TP1–TP3: PC12 and PC13 are one of
  L0-IOM's loopback pairs). The test turns every MUX route off before it flashes the firmware, and again at the end.
- **No power stage.** The driver and capacitor pins drive optocouplers and relays on a Twist board. On the bare CUT
  they drive nothing.

So the assumption holds for Twist 1.4.2, with the MUX off. The Ownverter config must be checked the same way before its
module runs (#110).

## Criteria

| ID | Step | Judged from | Covers |
|---|---|---|---|
| L0-SHD-01 | build with the overlay, flash, first report | `pio` exit code, report magic | |
| L0-SHD-02 | boot | modes of the overlay's pins, `OENR` = 0 | |
| L0-SHD-03.a/.b | `initBuck(ALL)`, then `setDutyCycle(ALL, 0.5)` | driver and capacitor pins outputs at 0; PWM pins alternate; their HRTIM outputs off | `initBuck` |
| L0-SHD-04.a/.b | `start(leg)` | driver pin at 1; the leg's HRTIM outputs on, the other leg's off; on a probe pin, `default-frequency` ±0.5 % | `start` |
| L0-SHD-05.a/.b | `stop(leg)` | driver pin at 0; outputs off; probe flat | `stop` |
| L0-SHD-06.01… | `enableSensor(name, ADC)` + `convertRawValue(name, 1234)`, every sensor | return code 0; linear: type linear and 1234 × `default-gain` + `default-offset` (float32); NTC: recorded | `enableSensor`, `convertRawValue`, `retrieveStoredConversionType` |
| L0-SHD-07 | `shield.ngnd` | INFO: Twist 1.4.2 declares no NGND switch (1.2.0 and 1.3.0 do: nightly, #111) | |
| L0-SHD-08 | | INFO: module duration | |

Expected values come from the compiled devicetree of the build (`.pio/build/SHD/zephyr/zephyr.dts`, read with Zephyr's
`dtlib`), from the Spin pinout (the table of L0-PAD and L0-IOM), and from the STM32G474 datasheet (pin → HRTIM output,
AF13) and RM0440 (`OENR` bits). Never from the driver's own arithmetic.

The sensor's ADC is its `default-adc`, or the ADC of its first channel when the overlay sets none (ANALOG_COMM). If NVS
holds calibration for a sensor's channel, the API uses it instead of the overlay's values: the result line then gives
the parameters in use.

## Next tickets

`shield.power` in full (#107), sensor conversion, NTC and pin mapping (#108), injected reads (#109), Ownverter 1.1.0
per-PR (#110), every overlay nightly (#111). The research inventory of #99 found that `disconnectDriver()` sets the
driver pin instead of clearing it: #107 will check it.

## Run

```bash
tests/run_all.sh --l0 --target            # with every on-target test
bash tests/l0/target_shield/run.sh --run  # alone (results reach the control center only from a campaign)
```

A bare Spin only (the SPOC CUT), MUX off: it starts the legs' PWM outputs and drives the driver pins. It reflashes the
CUT: put it back on Core-CUT afterwards.
