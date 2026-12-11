# L0-INV · Sensor whose counts fall as the value rises, on the Spin

Checks the Safety API on a sensor with a negative gain (ADR 0009, amended 2026-11-26; issue luizvilla/Core#43): the build swaps its bounds, its comparator trips on the right side, and run-time tightening follows the count direction, not the bound.

```bash
bash tests/common/target_preflight.sh --env=SAFETY_INV   # what the test needs
bash tests/l0/safety_inverted/run.sh --run                # REFLASHES the Spin on the ST-Link: a campaign of its own
```

Without `--run` (or `tests/run_all.sh --l0 --target`) every criterion reports BLOCKED. Afterwards the board holds the test firmware: flash env USB before a bench session.

## Set-up

Bare Spin, env `SAFETY_INV`: the Twist 1.4.1 devicetree with [`app.overlay`](../../firmware/safety_inverted/app.overlay).

| Sensor | Scaling | Limits | Paths |
|---|---|---|---|
| I1_LOW (PA1) | gain −0.005, offset +10: 0 counts = +10 A, 4095 = −10.475 A | low −7 A = 3400 counts; high 11 A = −200, clamped to 0 | low: COMP1/DAC3_CH1 → FLT4, non-inverted (`comparator-bound = "low"`); high: ADC1 AWD1 window 0..3400 |
| I2_LOW (PC1) | Twist (0.005, −10) | low −11 A (a floating pin reads −10 A), high 7 A | high: COMP3/DAC1_CH1 → FLT5 |

The floating PA1 sits near 0 counts, the highest value of an inverted sensor. A comparator on its high bound (inverted polarity) would trip at arming on a bare Spin, so here the comparator watches the low bound. The high-bound comparator of an inverted sensor runs on the SPOC bench, where the pin is driven: L0-TRP with `--board=inverted` (`SAFETY_L0_INVERTED`).

## Criteria

| ID | What | Expected |
|---|---|---|
| L0-INV-00 | Harness failure before a criterion (reported only on failure) | |
| L0-INV-01.a | Build manifest: I1_LOW's low bound | comparator COMP1, non-inverted, DAC 3400 |
| L0-INV-01.b | Build manifest: I1_LOW's high bound | ADC watchdog, window 0..3400 |
| L0-INV-01.c | Build manifest marks I1_LOW inverted | `inverted: true` |
| L0-INV-02.a | Armed after the first PWM start | FLT4 + FLT5, 2 comparator trips |
| L0-INV-02.b | COMP1 and its DAC | EN, LOCK, INPSEL 0, INMSEL 4, POL 0, DAC 3400 |
| L0-INV-02.c | FLT4 set-up | E=1, P=1 (active high: the low bound of an inverted sensor trips on rising counts), SRC=01, F=1000, LCK=1 |
| L0-INV-03 | PA1 stepped to 3.3 V (−10.5 A, below −7 A) | FLT4 trips, TRIP latched, PWM refused, clear refused while beyond, accepted once back, PWM back |
| L0-INV-04 | `setTripThreshold(I1_LOW, -5, 11)` then `(-6, 11)` | rc 0 with DAC 3000 (a higher low limit is a lower code), then rc −1 with DAC still 3000 |

Expected counts are worked by hand from `value = counts × gain + offset`: −7 A → (10 + 7) / 0.005 = 3400, −5 A → 3000, −6 A → 3200.

Before the fix in `safety_trips_set_threshold()` (commit after the test), L0-INV-04 fails: the tighten-only rule used the bound (a low bound must rise in counts) instead of the trip's count direction, so −5 A (3000 < 3400) was refused as looser.
