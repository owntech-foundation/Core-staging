---
status: accepted
date: 2026-12-07
---

# The Shield API on a bare Spin: check the chain, not the values

Decided by Luiz Villa in the iteration 4 framing, 2026-12-07 (questions 8 to 10; [Core-staging#41](https://github.com/owntech-foundation/Core-staging/issues/41#issuecomment-7497912955), [#103](https://github.com/owntech-foundation/Core-staging/issues/103)). Recorded as an ADR on 2026-12-11.

On the SPOC bench, the CUT is a Spin with no power board under it. A shield's measurements are not real there, but the maintainers asked that the Shield API still be tested as a unit (#14). So an L0 test checks that each link from the overlay to the API works, not that the values are right.
- **`shield.power`:** each leg the overlay declares drives its pins with the requested duty, frequency, phase and dead time. This is read on the MUX, the direct probes and the registers.
- **`shield.sensors`:** the test checks two things for every sensor.
  - Conversion: raw × the overlay's own gain + offset, or the values set with `setConversionParameters*`.
  - Mapping: name → pin → ADC.
  
  Where a pin can be reached, the injected raw value is checked too:
  - by the CUT DAC self-injection (TP1–TP3);
  - by the MUX injector, which holds two current pins (TP5–TP7).
  
  Other pins get a gap reason, such as `no-injection-path`.
- **`shield.ngnd`:** the level of the declared pin.

**Overlay structure** is checked by a blocking build-only check on every overlay: each node and property the Shield API reads must be present in `zephyr.dts`. This check is also the calibration row's `zephyr.dts` check (ADR 0012). Whether the overlay works with the API is the L0 overlay test on the SPOC. A new overlay needs both.

## Considered options

- **Check the values on the bare CUT.** Rejected: whether a gain matches the physical sensor is a question of **overlay contents**. Only L2 data from the real board can answer it, and on the SPOC it would pass or fail by accident.
- **Test the Shield API only at L2.** Rejected: the API's code paths (pins, legs, conversion) would have no per-PR test.

## Consequences

- A green L0 Shield test says nothing about a shield's calibration. That is the calibration change class (ADR 0012).
- Per-PR runs use the latest overlay of each family still made (`twist_v1_4_2`, `ownverter_v1_1_0`). Nightly and build-only runs use all of them.
