---
status: accepted
date: 2026-12-11
---

# A failed library clone is BLOCKED, not FAIL, and the library cache is not kept

Each on-target module builds its firmware on the runner, and PlatformIO clones the libraries (`control_library`, `examples`, `scopemimicry`) from GitHub for each build. When GitHub or DNS fails for a moment, the build fails. The test then reported a new `FAIL`, but nothing was wrong with the firmware (runs `48172072440`, `48182105267`, `48452026630`, `48642729012`). The harness now builds once more after 30 s. If the clone fails again, the build criterion is `BLOCKED` (the bench failed, not the code), with the reason. A compile error is still `FAIL`. A `BLOCKED` build does not fail the campaign. The record lists the modules that did not run, and the graduation report counts them as not run.

Decided by Luiz Villa on 2026-12-11, in Core-staging#147.

## Considered options

- **Keep the PlatformIO library cache between runs, so that no clone is needed.** Rejected for now: the libraries are git URLs without a fixed version, so a kept cache would build every later run with the copy from its first day. This becomes possible once each library is pinned to a commit in `lib_deps`.
- **Count a failed clone as `FAIL`.** Rejected: a network fault would read as a regression, and the PR's author would have to read the build log to tell the two apart.

## Consequences

- A labelled run that lost the network can pass with modules not run. A reviewer must read the `BLOCKED` count, not only the verdict.
