---
status: accepted
date: 2026-12-03
---

# Every change reaches Core by graduation, through a gate per change class

Decided by Luiz Villa in a grilling session on 2026-12-03 ([Core-staging#13](https://github.com/owntech-foundation/Core-staging/issues/13#issuecomment-7379820451)). It folds in earlier decisions from #35 (2026-11-26), #74 (2026-12-01) and #17 (2026-11-26), and one from the iteration 4 framing (2026-12-07). Recorded as an ADR on 2026-12-11.

Every change merges on Staging first and reaches Core only through a graduation PR. This includes small fixes. The PR's author declares its **change class** with a label (`class:*`), and the reviewer checks it. Each class has its own gate, so the evidence matches what the change can break:

| Change class | To merge on Staging | To graduate to Core |
|---|---|---|
| Docs-only | build tier | build tier |
| Small fix | build + whole per-PR tier; its own test FAIL before, PASS after | the same records |
| Feature | build + whole per-PR tier, with its own new tests | + a nightly PASS on a `main` commit that contains it |
| Platform change (Zephyr, HAL, toolchain) | build + whole per-PR tier | + the per-PR tier against the `pre-*` tag: pass→fail blocks, fail→fail is a known failure |
| Calibration change | build + `zephyr.dts` check | data from 3 or more boards and a sign-off; a declared exception to the bench-test rule |

**Rules that come with the gate:**
- Graduation is refused while a public call has no row in the coverage matrix.
- A failed or blocked L0-CAL fails the campaign.
- **When the bench is at fault**, a maintainer reruns the campaign once, with no code change. A second bench failure opens a bench ticket, and the PR waits. **There is no manual override and no maintainer waiver**, not even for the Zephyr bump.
- **When the code is at fault** (pass→fail), the author fixes it, or shows that it also fails on the baseline. It then becomes a known failure with its own ticket.
- The test behind a change is in the catalogue and is added in the same Staging PR. A test that ran only on someone's computer is not evidence.
- There is one graduation PR per original Core PR. The Staging records are enough, unless the graduation diff differs from the Staging change outside `tests/`. The test framework stays on Staging until the maintainers approve the pipeline.

## Considered options

- **Small fixes go straight to Core** (the first glossary entry for *Small fix*). Rejected: then Core would get changes that no campaign ran on, and the two trees would drift apart.
- **Select tests by the paths a PR touches.** Rejected: interdependencies between modules are exactly what path selection misses (#14). Every firmware PR runs the whole per-PR tier (30–50 min). Revisit only if a run goes past its 60-minute budget.
- **A small fix waits for the full regression suite.** Rejected (#35): a fix touches one function, and its own before/after test is the right evidence. The suite is for platform changes.

## Consequences

- The gate is revised per change class at the end of iteration 4.
- A calibration change never needs a SPOC run: the bare CUT cannot measure a shield's sensors.
