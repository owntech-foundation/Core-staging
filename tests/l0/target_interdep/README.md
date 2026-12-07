# L0-IDP: setFrequency() while a critical task runs

First test of the **L0 interdependency** scope ([GLOSSARY.md](../../../GLOSSARY.md): modules that share a resource,
checked while one of them changes). It is the characterization test of
[Characterization test: setFrequency() with a critical task defined (HRTIM and TIM6)](https://github.com/owntech-foundation/Core-staging/issues/100):
it records today's behaviour before the maintainers decide what it should be
([Pilot interdependency: what should setFrequency() do while a critical task is defined?](https://github.com/owntech-foundation/Core-staging/issues/101)).

## What is shared

The HRTIM master period is a **setting** that two modules keep a copy of when the critical task starts:

- `task.createCritical()` with `source_hrtim` turns the task period into a master **repetition count**
  (period / master period) and programs the repetition counter once.
- `task.startCritical(true)` sizes the data dispatch's **DMA buffer** once, for 4 runs of the conversions one task
  period holds at the PWM frequency then.

`spin.pwm.setFrequency()` changes the master period later, and recomputes neither.

## Cases

Env `IDP` ([`tests/firmware/interdep/`](../../firmware/interdep/main.cpp)): HRTIM at 200 kHz, PWMA running, ADC2
converting pin 35 once per PWM period. One boot per case: `createCritical` + `startCritical(true)`, measure,
`setFrequency` while the task runs, measure again.

| Case | Source | Task period | New PWM frequency | What it probes |
|---|---|---|---|---|
| .a | HRTIM | 100 µs | 100 kHz | the new period divides the task period |
| .b | HRTIM | 100 µs | 300 kHz | it does not (3.33 µs) |
| .c | HRTIM | 1000 µs | 400 kHz | the task would need 400 periods, beyond the counter's 256 |
| .d | TIM6 | 100 µs | 100 kHz | fewer conversions per run |
| .e | TIM6 | 20 µs | 1 MHz | 5× more conversions per run than at start, more than the DMA buffer holds |

Measured on the chip over SWD: runs and pin 35 values fetched against uptime (task period, values per run), and the
HRTIM `MPER` / `MREP` registers. No scope, no MUX.

## Criteria

The criteria encode the contract *"a frequency change never silently changes a running critical task"*:

- **L0-IDP-03**: the task period stays at what `createCritical()` was given. Options R1 (refuse) and R2 (recompute
  when exact, refuse otherwise) of #101 meet it; R3 (period counted in PWM periods) would not.
- **L0-IDP-04**: every conversion still reaches the task (values per run = measured period × new frequency). Not
  judged for .c: one run holds more values than a channel buffer (32).
- **L0-IDP-02** checks the same before the change; **L0-IDP-05** records `MPER` and `MREP` (INFO).

Expected values come from the period given to `createCritical()` and from one conversion per PWM period, never from
the driver's arithmetic. When #101 is decided, the criteria follow the decision and this test becomes the fix's
FAIL-before test.

## Today (2026-12-07, main b2f580dd)

| Case | Before | After `setFrequency` |
|---|---|---|
| .a | 100.0 µs, 20 values | **200.0 µs**, 20 values (MREP 19: repetition 20 × 10 µs) |
| .b | 100.0 µs, 20 values | **66.6 µs**, 20 values; `MPER` 18112 where 32 × 170 MHz / 300 kHz = 18133 |
| .c | 999.7 µs | **500.0 µs** (repetition 200 × 2.5 µs) |
| .d | 100.0 µs, 20 values | 100.0 µs, 10 values: fine |
| .e | 20.0 µs, 4 values | 20.0 µs, **3 values of 20 conversions**: 17 lost per run, silently |

So with `source_hrtim` the task follows the PWM frequency; with `source_tim6` the period holds but a frequency more
than 4× higher loses conversions. L0-IDP-03.a/.b/.c and L0-IDP-04.e are known failures pointing to #101.

## Run

```bash
tests/run_all.sh --l0 --target              # with every on-target test
bash tests/l0/target_interdep/run.sh --run  # alone (results only reach the control center from a campaign)
```

A bare Spin only (the SPOC CUT): it starts PWMA's outputs. Reflashes the CUT: put it back on Core-CUT afterwards.
