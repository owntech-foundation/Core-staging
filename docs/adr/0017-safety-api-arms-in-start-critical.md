---
status: proposed
date: 2026-12-11
---

# The Safety API arms in `task.startCritical()`, not at the first PWM output

ADR 0009 armed the Safety API at the first PWM output enable: `hrtim_safety_output_enable_allowed()` started CPU supervision, then armed the comparator and ADC-watchdog trips. Arming prints to the console, reads the trip calibration from NVS, may start data acquisition and busy-waits (`k_busy_wait()`). It therefore ran in the context of whoever enabled the first output:

- **In the critical task.** 20 of the 38 programs of `owntech-foundation/examples` that have a critical task start their PWM inside it (every TWIST DC/DC and inverter example). Arming then ran in an interrupt, and after ADR 0010 in a zero-latency interrupt, where a kernel call can fault the board.
- **In a background task.** Its stack is `CONFIG_OWNTECH_TASK_ASYNCHRONOUS_TASKS_STACK_SIZE`, 1024 B by default. Arming overflowed it: the CUT stopped on `fatal error 2` (stack check) in `crc8_ccitt()`, the NVS checksum (L0-SHD, Core-staging#149, 2026-12-11). The Safety API then latched the fault across resets.

We arm in `task.startCritical()` instead, in the calling thread (usually `setup_routine()` in the main thread), after data acquisition starts and before the task's interrupt is enabled. The first output enable keeps arming as a fallback, from a thread only. From an interrupt, an output enable before arming is refused, and the reason is printed by the next call from a thread.

Decided by Luiz Villa on 2026-12-11, after Core-staging#149.

## Considered options

- **Arm at boot, in the main thread.** Rejected: arming needs the application's data acquisition and sensors (the ADC watchdogs are set up when the ADCs start, `adc_safety_before_start()`), and the application configures them in `setup_routine()`, after boot. Arming at boot would start acquisition with the Safety API's own settings first.
- **Raise the default background stack** (2048 B, for example). Rejected as the fix: it costs RAM per background task, it does not help an application that starts its PWM in the critical task, and the cost of arming would still depend on the caller.
- **Make arming use less stack.** Rejected as the fix for the same reason: arming would still print and read NVS from an interrupt.

## Consequences

- An application that calls `task.startCritical()` is armed before its critical task runs, whatever stack its tasks have and wherever it enables its PWM. A failed arming is printed at `startCritical()`, and every output enable is then refused.
- An application with no critical task arms at its first output enable, from a thread, as before.
- An application that enables an output from an interrupt with no `startCritical()` before (a `spin.pwm` callback, for example) gets no PWM, and the console says why. Before, arming ran in that interrupt.
- **Development mode:** `safety.disarm()` must be called before `task.startCritical()`. After it, the trips are armed and locked, and `disarm()` returns -1, as it already did after the first output enable.
- If arming starts data acquisition itself (`startUnattended()`, the application did not start it), the critical task dispatches it, as when the first output came first.
