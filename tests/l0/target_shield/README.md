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

So the assumption holds for Twist 1.4.2, with the MUX off.

**Ownverter 1.1.0 (#110), checked the same way.**

- It drives three legs: PWM pins 12, 14, 2, 4, 10, 11 (PA8, PA9, PB12, PB13, PC8, PC9) and driver pins 19, 22, 56
  (PC12, PC13, PB7). It declares no capacitor pin.
- `enableDefaultOwnverterSensors()` also drives the temperature mux pins 15 and 21 (PA10, PB9).
- The overlay's CAN transceiver standby pin (PB4) stays untouched: the test build has no `CONFIG_CAN`.
- L0-SHD-02 reads every pin above, except PB4, at boot.
- The only joins on the SPOC are again MUX routes over the loopback wires: PC12–PC13, PB6–PB7, PB4–PC6. The test turns
  the MUX off before each flash.

So the assumption also holds for Ownverter 1.1.0, with the MUX off.

## Overlays

Per-PR, the module runs once per overlay, in one campaign (`ENVS` in `run.py`):

| Env | Overlay | IDs |
|---|---|---|
| `SHD` | Twist 1.4.2 | `L0-SHD-nn[.x]` |
| `SHD_OWN` | Ownverter 1.1.0 | `L0-SHD-nn.own[-x]` |

`SHD_ENVS=SHD` (comma-separated) restricts a manual run to some envs.

## Criteria

| ID | Step | Judged from | Covers |
|---|---|---|---|
| L0-SHD-01 | build with the overlay, flash, first report | `pio` exit code, report magic | |
| L0-SHD-02 | boot | modes of the overlay's pins, `OENR` = 0 | |
| L0-SHD-03.a/.b | `initBuck(ALL)`, then `setDutyCycle(ALL, 0.5)` | driver and capacitor pins outputs at 0; PWM pins alternate; their HRTIM outputs off | `initBuck` |
| L0-SHD-04.a/.b | `start(leg)` | driver pin at 1; the leg's HRTIM outputs on, the other leg's off; on a probe pin, `default-frequency` ±0.5 % | `start` |
| L0-SHD-05.a/.b | `stop(leg)` | driver pin at 0; outputs off; probe flat | `stop` |
| L0-SHD-06.01… | `enableSensor(name, ADC)`, then `retrieveStored*` and `convertRawValue` at three raw values, every sensor | return code 0; the overlay's conversion type and `default-*` values in use; linear: raw × `default-gain` + `default-offset` (float32); NTC: the Beta model with `default-r0/b/rdiv/t0` (±0.01 °C) | `enableSensor`, `convertRawValue`, `retrieveStoredConversionType`, `retrieveStoredParameterValue` |
| L0-SHD-10.01… | `setConversionParametersLinear(0.25, 3.5)` / `setConversionParametersNtcThermistor(4700, 3435, 4700, 300)`, every sensor | read back by `retrieveStoredParameterValue`; used by `convertRawValue` (same formulas) | `setConversionParametersLinear`, `setConversionParametersNtcThermistor` |
| L0-SHD-07 | `shield.ngnd` | INFO: Twist 1.4.2 declares no NGND switch (1.2.0 and 1.3.0 do: nightly, #111) | |
| L0-SHD-09.a/.b | new boot; `enableDefaultTwistSensors()` (.a) or `enableDefaultSensors()` (.b), then `spin.data.start()` | each ADC's regular sequence (`SQR1`/`SQR2`) holds the channels of the sensors with that `default-adc`, in `default-order`; each channel is its `spin-pin`'s ADC channel in the datasheet | `enableDefaultTwistSensors`, `enableDefaultSensors` |
| L0-SHD-11 | new boot; `initBuck(ALL)`, then the getters | `getFrequency` = `default-frequency`, `getFrequencyMin` = `min-frequency`; `getPeriod` = `PERxR` = fHRTIM × 32 / 2^CKPSC / f (÷ 2 in UpDwn); duty limits 0.1..0.9 (docs), raw = limit × period | the 7 getters |
| L0-SHD-12 | `setDutyCycle(leg, 0.3)`, `setDutyCycleRaw` | `CMP1xR` = 0.3 × period; on the probes, output 1 duty 0.3 and output 2 duty 0.7, each minus the overlay dead time | `setDutyCycle`, `setDutyCycleRaw` |
| L0-SHD-13 | `setDutyCycleMax/Min/MaxRaw/MinRaw` on LEG1 | read back as float and raw; a duty beyond a limit writes the limit | the 4 limit setters |
| L0-SHD-14 | `setTriggerValue(leg, 0.25)` | `CMP3xR` = 0.25 × period | `setTriggerValue` |
| L0-SHD-15 | `setAdcDecim(LEG1, 4)` | `ADC1R.AD1TAC3` 1, `ADCPS1.AD1PSC` 3 | `setAdcDecim` |
| L0-SHD-16 | `setPhaseShift(LEG2, 180)` | timer C reset on `MSTCMP2`, `MCMP2R` = `MPER` / 2 | `setPhaseShift` |
| L0-SHD-17 | `setFrequency(100 kHz)` | getter, period, duty kept, 100 kHz on the probes | `setFrequency` |
| L0-SHD-18 | `connectCapacitor` / `disconnectCapacitor` | capacitor pin low / high | both |
| L0-SHD-19 | `connectDriver` / `disconnectDriver` | driver pin high / low ("OFF", `Power.h`). **Known failure #118**: `disconnectDriver()` leaves the pin high | both |
| L0-SHD-20 | `initBoost`, `initMode(PWMx1/PWMx2)`, `initBuck` with duty 0.3 | PA9 (TA2) duty 0.7 or 0.3, minus the dead time, by convention | `initBoost`, `initMode` |
| L0-SHD-21 | `setDeadTime(LEG1, 200, 300)` | `DTAR` in ticks of tHRTIM / 8 × 2^DTPRSC (the probes check dead time nightly, L0-PWM-20) | `setDeadTime` |
| L0-SHD-22.01… | new boot per group; one sensor per ADC, ADC triggers decimated by 10; CUT DAC1 (PA4) injected on the sensor's pin at codes 1024 and 3072 | `getRawValues` mean = the code ±(30 mV + 3 %); `getValues`, `peekLatestValue`, `getLatestValue` within that band converted with the overlay's parameters; `dataValid` `DATA_IS_OK` | the 4 read paths, `triggerTwistTempMeas` |
| L0-SHD-23 | Ownverter: `enableDefaultOwnverterSensors()`, then `setOwnverterTempMeas(TEMP_1/2/3)` | `mux-spin-pin-1/2` at (1, 0), (0, 1), (1, 1) (`Sensors.h`); INFO on other overlays | `setOwnverterTempMeas` |
| L0-SHD-08 | | INFO: module duration | |

`shield.power.setSlopeCompensation` stays a gap: it acts only in current mode (nightly, with the PWM current-mode
checks).

Expected values come from the compiled devicetree of the build (`.pio/build/SHD/zephyr/zephyr.dts`, read with Zephyr's
`dtlib`), from the Spin pinout (the table of L0-PAD and L0-IOM), and from the STM32G474 datasheet (pin → HRTIM output,
AF13; pin → ADC channel, the table of L0-PAD), RM0440 (`OENR`, `SQR1`/`SQR2`) and the NTC's Beta model (the formula of
L0-TKD). Never from the driver's own arithmetic. The overrides of L0-SHD-10 run before `spin.data.start()`, as
`Sensors.h` requires; L0-SHD-09 needs a new boot per call, since enabling the sensors twice would list them twice.

The sensor's ADC is its `default-adc`, or the ADC of its first channel when the overlay sets none (ANALOG_COMM). If NVS
holds calibration for a sensor's channel, the API uses it instead of the overlay's values: the result line then gives
the parameters in use.

## Injection paths (L0-SHD-22)

The CUT DAC1 output (PA4) goes to MUX channel 1. The soldered TP1–TP3 wire joins channel 1 to channel 2, and channel 2
is routed to the sensor's pin. DAC and ADC share the 2.048 V VREFBUF, so the expected raw value is the DAC code. With
Twist 1.4.2, the MUX reaches every sensor pin:

| Sensor | Spin pin | MCU pin | ADC (default) | Path |
|---|---|---|---|---|
| V1_LOW | 29 | PA0 | ADC1 | DAC1 → ch1 → TP1–TP3 → ch2 |
| V2_LOW | 24 | PC0 | ADC2 | same |
| V_HIGH | 27 | PC3 | ADC1 | same |
| I1_LOW | 30 | PA1 | ADC1 | same |
| I2_LOW | 25 | PC1 | ADC2 | same |
| I_HIGH | 26 | PC2 | ADC2 | same |
| TEMP_SENSOR_1 | 6 | PB15 | ADC4 | same |
| TEMP_SENSOR_2 | 31 | PB0 | ADC3 | same |
| ANALOG_COMM | 35 | PC4 | none | not read (no `default-adc`; L0-TKD reads pin 35 through the Spin API) |

A pin the MUX cannot reach reports INFO `no-injection-path`, and its calls get that gap reason. The MUX injector
(TP5–TP7) is not used: the framework has no call for it yet, and with one sensor per ADC no current pin floats in a
reading.

Two bench limits, measured on 2026-12-08:

- **One sensor per ADC per boot.** With the default sets (three channels per ADC, one conversion per trigger), an
  injected level reads about 40 % of the code on ADC1 and ADC2. The MUX path's source impedance does not recharge the
  sample capacitor in the driver's 12.5-cycle sampling time, after a conversion of a floating neighbour channel. Alone
  on its ADC, a channel reads the code. In that run, `getValues` also returned no value for the ADC2 sensors.
- **ADC triggers decimated by 10.** With one channel on ADC1 and one on ADC2, both triggered every PWM period
  (200 kHz), the CUT stays in the DMA interrupt (`dma_stm32_is_ht_active`) and the background task never runs. This
  is a CPU and interrupt budget interdependency (the shared-resource inventory, #98). The test decimates the triggers
  by 10 (20 kHz).

## Next tickets

Every Twist and Ownverter overlay nightly (#111).

## Run

```bash
tests/run_all.sh --l0 --target            # with every on-target test
bash tests/l0/target_shield/run.sh --run  # alone (results reach the control center only from a campaign)
```

A bare Spin only (the SPOC CUT), MUX off: it starts the legs' PWM outputs and drives the driver pins. It reflashes the
CUT: put it back on Core-CUT afterwards.
