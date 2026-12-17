!!! Note ""
    Safety API is designed to provide safety features when working with the Spin board.

To work with Safety API, include the following file in your code:
!!! note
    ```
    #include <SafetyAPI.h>
    ```


## How the protection works

The shield's devicetree declares the **limits** of each sensor: the board's absolute maximum. At build time, each limit gets the strongest path the board offers:

- a **comparator**, which trips in less than 0.5 µs;
- an **ADC watchdog**, which trips within 3 switching periods;
- the **software check**, which trips within 5 control periods.

The comparator and ADC-watchdog paths act on the PWM in hardware, even if the CPU stops. The build prints the path given to each limit. Each board's table is in `docs/safety/boards/`.

**The limits follow the board's calibration.** The build turns each limit into ADC counts with the devicetree's gain and offset. At boot, before arming, the Safety API reads each protected sensor's calibration in NVS (the one `storeParametersInMemory()` writes, for the sensor's default ADC). If there is one, the limits are converted again with it, so a trip comes at the same physical value as the reading. The boot prints one line per path, for example `safety: I1_LOW limits from NVS (ADC1 ch2), gain 0.005500: COMP1 high DAC 3091 (devicetree 3400)`.

- A calibration whose gain has the other sign than the devicetree's, or is more than 25 % away from it, is taken as corrupt: the Safety API refuses to arm and the PWM stays off. In development mode it prints a warning and uses the devicetree.
- A calibration that your code sets or stores while the PWM runs takes effect at the **next boot**. The Safety API prints a warning once.

Your code does not need any safety call. To make a limit stricter, use:

```cpp
safety.setTripThreshold(I1_LOW, -5.0, 5.0);   // can only tighten a limit
```

## What it costs the control task

Measured on a bare Spin at 170 MHz (L0-TOV, [timing_overhead.md](safety/timing_overhead.md)), with no safety call in your code:

- **at most 5 µs per control period**, whatever the period (4.65 µs worst case, 4.5 µs on average): plausibility checks, threshold read-back, watchdog feed;
- **interrupts off for at most 2 µs** at a time (one RAM self-test block, 1.88 µs);
- against Core without the Safety API: about +7 points of CPU load and +4 µs of task-start jitter with a 50 µs task; nothing measurable with a 100 µs task. The CPU load is the cost per period over the period. The jitter the Safety API can add is bounded by its interrupts-off window: your control task runs at zero latency, and nothing else in the Safety API masks it;
- a run-time self-test slice every 10 ms in the system work queue (up to about 0.6 ms, outside the control task);
- a threshold changed behind the API (a register fault) is detected within N control periods, N being the number of armed trip paths (6 on Twist);
- `task.startCritical()` arms the hardware trips, in the calling thread: about 1.5 ms, once. CPU supervision (watchdog, system fault, kernel liveness) starts at the first PWM output enable, so a program with a critical task and no PWM gets no watchdog reset. With no critical task, the first PWM output enable arms everything, from a thread only (ADR 0017). Start your critical task before you enable PWM from inside it: an output enabled from an interrupt before arming is refused.

The old software check (`safety.setChannelWatch()`) adds about 10 µs per period when it watches the six Twist sensors. Watch only the sensors that need it.

## When a trip happens

On any trip, hardware or software:

- every leg takes its **safe state**: open by default, or `safe-state` in the devicetree;
- safe outputs such as relays take their safe level;
- the fault stays **latched**, even across a reset.

The PWM stays refused until you call `safety.clearFault()` with the PWM off. `safety.getFaultDescription()` tells you what happened and how to clear it, for example:

```
software trip: V_HIGH 52.3 above high limit; clear: PWM off, clearFault()
```

### From a computer, over ThingSet

When your firmware has ThingSet on, Core publishes the latched fault in the `Safety` group, so a tool on the computer (OwnStudio, a terminal) can show it and clear it without a power cycle:

| Item | What it is |
|---|---|
| `rFault` | the text above, or `no fault` |
| `rClearRefusedUntilReboot` | `true` when only a reboot clears the fault (`safety.rebootRequired()`) |
| `xClearFault` | calls `safety.clearFault()`; answers 0 (cleared), -1 (refused) or -2 (reboot only) |
| `rClearResult` | why the last clear was refused, for example `refused: a PWM output is still enabled; turn the PWM off, then clear` |

```
?Safety
!Safety/xClearFault
```

Turn it off with `CONFIG_OWNTECH_SAFETY_THINGSET=n` in `prj.conf`.

The older functions still work:

- `setChannelReaction()` sets the safe state of every leg. Call it before the PWM is initialised.
- `setChannelThresholdMax()` / `Min()` and the thresholds stored in flash can only be **tighter** than the board's limits. A looser value is refused.

## Development mode

For bench bring-up only, add this to `app.overlay`:

```
/ {
    safety-config {
        compatible = "safety-config";
        safety-mode = "development";
    };
};
```

Only in this mode:

- `safety.disarm()` compiles: it leaves the hardware trips unarmed;
- software limits may be loosened;
- `disableSafetyApi()` stops the software check.

The firmware prints a banner at boot. CPU supervision stays on.

!!! warning
    Never flash a development build on a deployed converter. In any other build, `safety.disarm()` does not compile.

## API Reference
::: doxy.powerAPI.class
name: SafetyAPI
