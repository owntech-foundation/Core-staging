---
status: proposed
date: 2026-12-11
---

# The critical task is a zero-latency interrupt on both sources

The critical task can be started by the HRTIM (the default) or by TIM6. On TIM6 it was already a zero-latency interrupt. On the HRTIM it was a kernel interrupt, so the kernel's critical sections delayed its start. On the SPOC bench, a 50 µs task jittered by 21 µs on `main` (Zephyr 4.4.2) and sometimes skipped a period (#127). We make the HRTIM interrupt that starts the critical task zero-latency too. As a result, one rule now holds on both sources: **the critical task makes no kernel call**. `TaskAPI.h` already states this rule, and it is the reason the critical task exists. With the change, the jitter is 1.4–2.3 µs (Core-staging#151).

Proposed in Core-staging#151. Merging that PR accepts it.

## Considered options

- **Keep the kernel interrupt by default and make zero-latency a choice.** Rejected: the default would keep the 21 µs jitter, and the rule would depend on the source.
- **Keep the kernel interrupt and find the kernel critical section that grew in Zephyr 4.4.2** (Zephyr 4.0 gave 12.6–13.3 µs). Rejected as the fix: the jitter would still be some µs, and it would come back with any later kernel change.

## Consequences

- An application that calls the kernel (`k_uptime_get_32()`, `printk`, semaphores...) in an HRTIM critical task worked until now. It can now fault the board, as it already did on TIM6. The L0-ADD test firmware was such an application, and #151 moves its call to the background task.
- The other HRTIM interrupts, which run the `spin.pwm` user callbacks, stay kernel interrupts.
- Open: `k_busy_wait()` reads the system timer without the kernel's lock. It is still called in `_hrtim_callback()` (master synchronization mode) and in L0-ADD's critical task. Whether it must become a loop on the cycle counter is not decided.
