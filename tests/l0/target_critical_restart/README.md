# L0-CTR: critical task stopped, defined again and restarted

`task.stopCritical()` then `task.createCritical()` must define the critical task again. On TIM6 it ended in a kernel
panic: each definition connects TIM6's interrupt line with `irq_connect_dynamic()`, `stopCritical()` stops the timer
but leaves the line enabled, and Zephyr asserts (`CONFIG_ASSERT=y` in `zephyr/prj.conf`) that a line is disabled
before it is connected (`arch/common/dynamic_isr.c`: "IRQ %d is enabled"). The board halted. Found on a development
branch by a test that stops and recreates the task (luizvilla/Core L0-SUP-03).

The CUT is flashed with env `CTR` ([`tests/firmware/critical_restart/`](../../firmware/critical_restart/main.cpp)):
HRTIM at 200 kHz with unit A initialised (no output started). The host sends `createCritical()`, `startCritical()`
and `stopCritical()` over SWD, one boot per source:

| Source | First definition | After `stopCritical()` |
|---|---|---|
| TIM6 (the case that panicked) | 1000 µs | 500 µs |
| HRTIM (control: static interrupt) | 100 µs (20 periods) | 200 µs (40 periods) |

Every measurement is on-chip: the critical task counts its runs and the background task stamps runs and uptime every
10 ms. No scope or MUX is needed, only the ST-Link; no pin is driven.

| ID | Criterion |
|---|---|
| L0-CTR-01 | `pio run -e CTR -t upload` exits 0 |
| L0-CTR-02 | First `createCritical()` returns 0 (.a TIM6 1000 µs, .b HRTIM 100 µs) |
| L0-CTR-03 | The first task runs at its period on-chip, ±1 % over 2 s |
| L0-CTR-04 | After `stopCritical()`, 0 runs in 1 s |
| L0-CTR-05 | `createCritical()` after `stopCritical()` is acknowledged and returns 0 (.a TIM6 500 µs, .b HRTIM 200 µs) |
| L0-CTR-06 | The restarted task runs at its new period on-chip, ±1 % over 2 s |
| L0-CTR-07 | The board still runs at the end: the uptime stamp advances by at least 1 s in 1.5 s |

Before the fix, .a fails at 05 (no acknowledgement: the background task stopped in the panic), 06 and 07 (the uptime
stamp freezes); .b passes.

```sh
tests/run_all.sh --l0 --target     # in a campaign (after the SPOC tests: it reflashes the CUT)
bash tests/l0/target_critical_restart/run.sh --run   # alone (results only from a campaign: see tests/README.md)
```
