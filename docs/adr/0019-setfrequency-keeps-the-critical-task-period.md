---
status: accepted
date: 2026-12-14
---

# `setFrequency()` keeps the critical task's period, within half a PWM period, or refuses

The PWM frequency can be changed at run time with `spin.pwm.setFrequency()` or `shield.power.setFrequency()`. Users do this while a critical task runs, from a background task: the opposition test bench (`test_bench_code`, a serial command, 100 µs task), its ThingSet variant (a write callback, 100 µs task), and the `BRIAN_Lyon` branch of Core (a key menu, 100 to 200 kHz, 100 µs task). There is no variable-frequency control example yet.

Today `setFrequency()` returns `void` and rewrites only the HRTIM periods, the duty cycles and the phase shifts (`hrtim_change_frequency()`). Everything else attached to the critical task keeps its old setting. The characterization test L0-IDP (Core-staging#100, campaign `2026-12-07_bc7c4a3_235957_UzloGD`) measured it:
- with `source_hrtim`, the task period follows the frequency: 100 µs becomes 200 µs at 100 kHz;
- with `source_tim6`, the period holds, but the number of values per run changes, and at 5 × the frequency the DMA buffer overflows and values are lost;
- the data dispatch step never follows.

Reading the code adds (not measured):
- the ADC trigger points stay in clock ticks: the sample point moves, and when the new period is shorter than the trigger point the ADC stops;
- the Safety API (ADR 0017) sizes its watchdog and its "interrupt too fast" check from the task period once: with `source_hrtim`, a frequency × 2 trips the IRQ-rate fault, a frequency ÷ 3 resets the board through the watchdog;
- the user's control sampling time `Ts` and gains are wrong as soon as the period moves;
- in current mode, the sawtooth, the slope compensation and CMP1 are not recomputed;
- the master timer takes the new period only at its repetition event, and the timing units at their next period: for up to N − 1 PWM periods they run on different periods;
- below the minimum frequency the call does nothing, and the caller cannot see it.

A configuration constraint must be refused, documented or tested, never silent (Core-staging#99).

**Decision (Luiz Villa, 2026-12-14, Core-staging#101).** Staging fixes with this option now. It is the pilot of the interdependency tests: the maintainers review the decision, the fix and its before/after campaigns together, as one example of the process, when they validate the full pipeline (Core-staging#139). If they choose another option then, a new ADR supersedes this one. Option R2, with the nearest whole number of PWM periods: **the task period given to `createCritical()` is a contract. `setFrequency()` keeps it within half a PWM period, or refuses and changes nothing.**
- With `source_hrtim` the task runs every N PWM periods, so its real period is N × the new PWM period, with N = round(task period ÷ new PWM period), computed in HRTIM clock ticks, not in rounded µs (Core-staging#175). The real period is then at most half a PWM period from the requested one: ≤ 5 µs at 100 kHz, ≤ 5 % of a 100 µs task.
- A getter returns the real period, so a control loop can update its sampling time `Ts`.
- `setFrequency()` returns an `int8_t`: `0` when done, a negative code for each reason it refuses. The same on `spin.pwm.setFrequency()` and `shield.power.setFrequency()`. Code that ignores the result still compiles.
- It refuses when:
  - the frequency is below the minimum (today silent);
  - the real period would be further from the requested period than a tolerance (proposed: 5 %), for example a 20 µs task at 30 kHz;
  - with `source_hrtim`, the task would need more than 256 PWM periods (the repetition counter);
  - one run's samples would not fit the dispatch buffer sized at `startCritical()` (samples = PWM periods per run × conversions per ADC trigger, read from the ADC's sequencer: one with the default sensors, which set ADC1 and ADC2 to one rank per trigger);
  - the PWM is in current mode (until Core-staging#177).
- The same rule applies to both sources. With `source_tim6` the task period stays exact (TIM6 does not depend on the PWM), the dispatch takes N = round(task period ÷ new PWM period) values per run, and when the period is not a whole number of PWM periods a run can carry one value more or less; the getter gives N.
- `createCritical()` uses the same rule: N rounded to the nearest, computed in clock ticks, refused beyond the tolerance (the fix of Core-staging#175).
- A refusal also prints its reason and the limit, as `createCritical()` does. A getter gives the limits that the running task accepts, so an automatic test can ask before a sweep.
- When it accepts, it recomputes in the same call: the HRTIM repetition, the dispatch repetitions (both sources), the ADC trigger points (same ratio of the period), and the duty limits (both calls).
- All the new settings take effect together at the next task boundary. One task period runs fully on the old setting, the next fully on the new one. No PWM period mixes them. With `source_hrtim` the boundary is the master's repetition event. With `source_tim6`, which is not synchronised with the HRTIM, the change is written with the HRTIM updates suspended, the TIM6 interrupt releases it at the task boundary, and every unit switches at the first master period that starts after it (at most one PWM period later).
- It may be called from a background task or from the critical task itself.
- Because the period moves by at most half a PWM period, the Safety API's watchdog (3 × the period) and IRQ-rate check (period ÷ 2) stay valid, and so does the TIM6 timing. Nothing else needs resizing. A user who wants an exact `Ts` reads the getter.

## Considered options

- **R1: refuse while a critical task is defined.** Simple and safe, but it forbids the three uses above.
- **R2: recompute, refuse otherwise** (chosen). It keeps the meaning of `createCritical(period_us)` and turns every silent break into an explicit refusal. Two variants:
  - **exact only**: refuse unless the task period is a whole number of new PWM periods. The period never moves, but a sweep in 100 Hz steps between 100 and 200 kHz under a 100 µs task is refused at most steps (100.1 kHz is 10.01 periods);
  - **nearest within a tolerance** (chosen): the period moves by at most half a PWM period, a getter gives the real one, the three uses above keep working, and the large errors are still refused (L0-IDP-03 today: 100 µs becomes 200 µs; at 300 kHz a 99 µs task runs at 109.8 µs, Core-staging#175).
- **R3: the task period is counted in PWM periods** and follows the frequency; only the dispatch is recomputed; documented. No API change, but every change moves the period: Core would have to resize the Safety API checks on each call, and every control loop would need new gains. Kept as the fallback if the maintainers refuse a return value at the review.
- **R4: document today's behaviour.** Rejected: it leaves the ADC trigger, the buffers, the safety checks and the mixed periods silent.

For the dispatch buffer, three ways were compared: refuse with a code, a message and a getter (chosen); size the buffer for the timer's maximum frequency at start (always works, but every program pays the RAM); resize while running, with a warning (rejected: it moves the DMA buffers while the DMA writes to them).

## Consequences

- `setFrequency()` changes from `void` to `int8_t`. Source-compatible; the documentation and the examples show the check.
- L0-IDP-03 and L0-IDP-04 stop being known failures and become the proof of the fix: the measured period is within half a PWM period of the requested one and equal to the getter. New L0-IDP rows check each refusal and its message, the boundary with no mixed period (on the scope), the ADC sample point ratio after a change, no TIM6 overflow, and no trip of an armed Safety API.
- The fix is built on Staging now, with before/after campaigns on L0-IDP, and goes to the maintainers with the pilot (Core-staging#138, #139). If they choose R3 at the review, the rows of L0-IDP-03 change, and the Safety API needs a resize on each change.
- Current mode is refused until Core-staging#177 is done.
- The users above keep working: in their 100 to 200 kHz range a 100 µs task moves by at most 5 µs, and the getter gives the real value for their `Ts`. Only a change beyond the tolerance is refused.
- With `source_tim6`, a run can carry one value more or less after a change to a frequency that does not divide the period. Code that expects a fixed count reads N from the getter.
- `setFrequency()` itself loses up to 31 counts of the master period today (300 kHz runs at 300.35 kHz, Core-staging#178). The real period is computed from the register, so the getter stays right; the fix of #178 makes it match the request.
