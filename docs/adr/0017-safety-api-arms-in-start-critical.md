---
status: proposed
date: 2026-12-11
---

# The Safety API arms its trips in `task.startCritical()`, and CPU supervision at the first PWM output

ADR 0009 armed the Safety API at the first PWM output enable: `hrtim_safety_output_enable_allowed()` started CPU supervision, then armed the comparator and ADC-watchdog trips. Arming prints to the console, reads the trip calibration from NVS, may start data acquisition and busy-waits (`k_busy_wait()`). It therefore ran in the context of whoever enabled the first output:

- **In the critical task.** 20 of the 38 programs of `owntech-foundation/examples` that have a critical task start their PWM inside it (every TWIST DC/DC and inverter example). Arming then ran in an interrupt, and after ADR 0010 in a zero-latency interrupt, where a kernel call can fault the board.
- **In a background task.** Its stack is `CONFIG_OWNTECH_TASK_ASYNCHRONOUS_TASKS_STACK_SIZE`, 1024 B by default. Arming overflowed it: the CUT stopped on `fatal error 2` (stack check) in `crc8_ccitt()`, the NVS checksum (L0-SHD, Core-staging#149, 2026-12-11). The Safety API then latched the fault across resets.

We split arming in two parts:

- **The trips** (comparators, ADC watchdogs: the NVS read, the prints, the waits) arm in `task.startCritical()`, in the calling thread (usually `setup_routine()` in the main thread), after data acquisition starts and before the task's interrupt is enabled.
- **CPU supervision** (independent watchdog, HRTIM system fault, kernel liveness and interrupt-rate checks) arms at the first PWM output enable, as before. It is only register writes when the critical task feeds the watchdog, so it can run in the critical task, also as a zero-latency interrupt.

With no critical task, the first output enable arms both, from a thread only. From an interrupt, an output enable before the trips are armed is refused, and the reason is printed by the next call from a thread.

Decided by Luiz Villa on 2026-12-11, after Core-staging#149. The split was decided on 2026-12-12, after the SPOC bench: with all of arming in `startCritical()`, a program with a critical task and no PWM output got the watchdog, and the task-data test firmware reset when it held `irq_lock()` for 20 ms (L0-TKD-02, campaign `2026-12-12_18c4f9e-dirty_001151_nf1R23`).

## Considered options

- **Arm at boot, in the main thread.** Rejected: arming needs the application's data acquisition and sensors (the ADC watchdogs are set up when the ADCs start, `adc_safety_before_start()`), and the application configures them in `setup_routine()`, after boot. Arming at boot would start acquisition with the Safety API's own settings first.
- **Raise the default background stack** (2048 B, for example). Rejected as the fix: it costs RAM per background task, it does not help an application that starts its PWM in the critical task, and the cost of arming would still depend on the caller.
- **Make arming use less stack.** Rejected as the fix for the same reason: arming would still print and read NVS from an interrupt.
- **Arm everything in `task.startCritical()`**, CPU supervision included. Rejected: a program that only acquires data has no power stage to protect, and it would get a watchdog reset when its threads stop for 20 ms (L0-TKD-02).

## Consequences

- An application that calls `task.startCritical()` has its trips armed before its critical task runs, whatever stack its tasks have and wherever it enables its PWM. A failed arming is printed at `startCritical()`, and every output enable is then refused.
- CPU supervision starts at the first output enable. Before it, the kernel-liveness and interrupt-rate checks do not act: before this ADR they latched a fault silently in a program with a critical task and no PWM.
- An output enabled from an interrupt other than the critical task, with no critical task, is refused: the watchdog would need a kernel timer there.
- An application with no critical task arms at its first output enable, from a thread, as before.
- CPU supervision does not wait for the independent watchdog to accept its prescaler and reload (`IWDG_SR`, a few LSI cycles, about 0.75 ms). Until it does, the watchdog runs on its reset values (about 0.5 s), which can only delay a reset. So the first output enable costs a few register writes (39 µs measured in build B1, `L0-TOV-07.a`, campaign `2026-12-12_92c4e33-dirty_110152_zEgxZ3`; 751 µs with the wait), also in the critical task. A feeder attached later from a thread still waits.
- A test firmware that runs on the bare CUT, with no power stage, and does not test the Safety API, builds in development mode and calls `safety_disarm()` before `task.startCritical()` (the shield firmware, `L0-SHD`, Core-staging#149). The Safety API is tested by its own modules.
- An application that enables an output from an interrupt with no `startCritical()` before (a `spin.pwm` callback, for example) gets no PWM, and the console says why. Before, arming ran in that interrupt.
- **Development mode:** `safety.disarm()` must be called before `task.startCritical()`. After it, the trips are armed and locked, and `disarm()` returns -1, as it already did after the first output enable.
- If arming starts data acquisition itself (`startUnattended()`, the application did not start it), the critical task dispatches it, as when the first output came first.
