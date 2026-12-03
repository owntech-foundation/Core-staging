# L0-COM: the Communication module of the API regression suite

Communication module of the API regression suite ([#43](https://github.com/owntech-foundation/Core-staging/issues/43); tiers and
depth: [#35](https://github.com/owntech-foundation/Core-staging/issues/35#issuecomment-7196951762)), on the pattern of
[L0-PWM](../target_pwm/README.md) and [L0-IOM](../target_io/README.md): one firmware (env `COM`,
[`tests/firmware/communication/`](../../firmware/communication/main.cpp)) that only executes steps, and a host that judges from
the registers it reads over SWD, the return values and the scope. **A bare Spin only.** First run: 2026-12-02, 220 s including the loopbacks.

| Profile (fresh boot) | IDs | Calls | Depth, tier |
|---|---|---|---|
| P1 `rs485.configure` | 02, 03 | USART3, driver enable, DMA; one boot per speed | effect, per-PR |
| P2 `rs485.configureCustom` | 04, 05, 06 | baud, oversampling, `turnOff/turnOnCommunication`; `startTransmission`: frame on PC10, driver enable on PB14 | effect + signal, per-PR |
| P3 analog bus | 07 | `analog.init`, `getAnalogCommValue` before start (DAC levels on PA6: L0-DAC-03/04) | effect, per-PR |
| P4 sync master | 08, 09 | `sync.initMaster`: HRTIM SCOUT, pulse on PB1 | effect + signal, per-PR |
| P5 sync slave | 10 | `sync.initSlave`: registers only | effect, per-PR |
| P6 loopbacks | 20–22 | RS485 PC10 → PC11, analog PA6 → PC4 | signal, **nightly** |

- **Analog bus**: `analog` drives **PA6** (DAC2) and reads **PC4** (ADC2). They are two pins, joined on the Twist; on a bare Spin
  they are separate, so `getAnalogCommValue` needs the loopback (20–22 use MUX ch1–ch2 and the TP1–TP3 wire). The route is closed
  after `analog.init()`: the bootloader leaves PC4 as USART1 TX
  ([#79](https://github.com/owntech-foundation/Core-staging/issues/79)).
- **RS485** is looped at 1 Mbit/s; the default 10.625 Mbit/s is too fast for the MUX path. 2.656 Mbit/s is recorded (20.b).
- **Known failure** (L0-COM-03.a/.b): `configure()` ignores `SPEED_2M` and `SPEED_5M` and runs at 10.625 Mbit/s: it
  sets the baud rate from the speed, then sets 10.625 Mbit/s again ([#88](https://github.com/owntech-foundation/Core-staging/issues/88)).
- **Sync master**: `initMaster()` leaves PB1 in its previous mode (the user's task enables it); the test does the same before
  looking for the pulse.

## Gaps (catalogue rows L0-COM-30, 31)

| Row | What | Why |
|---|---|---|
| 30 | `communication.can` (15 calls) | needs a second Spin on the bus; CAN is also off by default (`CONFIG_OWNTECH_COMMUNICATION_ENABLE_CAN=n`) |
| 31 | sync slave behaviour | needs a second Spin sending the pulse |

```sh
tests/run_all.sh --l0 --target                 # in a campaign (it reflashes the CUT)
tests/run_all.sh --l0 --target --nightly       # also L0-COM-20..22
```
