# Core upstream workflow

How contributions reach owntech-foundation/Core: through Core-staging, the SPOC bench and graduation. Terms used on the map (Core-staging#1) and its tickets.

## Language

**Core**:
The owntech-foundation/Core repository: the released firmware base everyone builds on.

**Staging**:
This repository (owntech-foundation/Core-staging): a temporary home for experimental work and the map, archived once the gate runs on Core directly.
_Avoid_: dev fork, integration fork

**Contribution pipeline**:
The agreed route from a PR to Core: build checks, bench campaign, graduation report, sign-off, graduation PR.
_Avoid_: workflow (alone), CI

**Small fix**:
A change that corrects existing behaviour without new API; it is merged into Staging once a test exercising it fails before and passes after, and reaches Core by graduation like any other change.

**Experimental work**:
New features or reworks; land in Staging first and reach Core only by graduation.

**SPOC bench**:
The hardware test setup: a CUT Spin, a MUX Spin, an ST-Link and the MHO984 scope, driven by a host computer.
_Avoid_: test bench (alone), rig

**CUT**:
The Spin under test, running the test firmware.

**MUX**:
The Spin routing CUT pins to the scope channels and injecting test signals.

**Campaign**:
One run of the test runner on one commit, producing a record and a review page.
_Avoid_: test run, job

**Gate**:
The set of tests a change must pass, chosen by its change class.

**Change class**:
The kind of change a PR is, declared by its author and checked by the reviewer: docs-only, small fix, feature, platform change, calibration change, or test tooling. It decides the change's gate.

**Platform change**:
A change to what Core is built on (Zephyr, the HAL, the toolchain) rather than to Core's own code; it is compared against a tag of Core taken just before it.

**Test tooling**:
A change to the tools that run and report the tests (the test framework, the SPOC host code, the workflows) rather than to Core; it stays on Staging with the framework.

**Calibration change**:
A change to sensor scaling or calibration values, cleared by production data from several boards instead of a bench test.

**Graduation**:
Moving a feature from Staging into Core through one curated PR, after which the Staging PRs behind it are closed.
_Avoid_: upstreaming (for this step), promotion

**Graduation report**:
The campaign report a human reads to decide on graduation.

**Sign-off**:
A human's validation of a graduation report; may be the author's own, stated in the report.

**Bare CUT**:
The CUT with no power board under it, on the SPOC bench as wired.

**Regression suite**:
Every test that covers Core's API, each placed in a tier; a gate selects from it.
_Avoid_: test suite (alone)

**Shield binding**:
The schema of a shield's description: which properties a shield node has, their types, and which are required.
_Avoid_: overlay YAML

**Overlay structure**:
Whether a shield's overlay matches its bindings and declares everything the API reads (each leg, sensor and pin).
_Avoid_: overlay YAML, overlay schema

**Overlay contents**:
The values in a shield's overlay (gains, offsets, thermistor constants, dead times, frequency limits); they are proven only by data from the real board.
_Avoid_: calibration (alone)

**Test level**:
Where the code under test runs: L0 on the SPOC bench (real chip, no power stage), L1 in simulation, L2 on a real, powered converter on an automated power bench (supply, load, meters).
_Avoid_: level of evidence (for the scope)

**Test scope**:
What a test checks at its level, e.g. at L0 each API call on its own (API unit), modules that share a resource while one of them changes (interdependency), or a new overlay's structure against the API (overlay); at L1 an average model or a switched model; at L2 each part of a shield on its own or the converter's control against its design (function). A test is named by its level and its scope.
_Avoid_: design test, D test (for L1 average model)

**Shared resource**:
Something more than one module depends on: a setting (a hardware value or a quantity derived from it, such as the HRTIM master period or the dispatch period), a budget (a finite pool such as RAM, stack or CPU time per period), or a configuration choice (an overlay value or an init-time mode).

**Interdependency**:
A dependency of one module on a shared resource that another module or the user can change; it is at risk when the change can break the module silently.
_Avoid_: module pair, coupling

**Configuration constraint**:
A limit one configuration choice puts on another (e.g. current mode allows only left-aligned modulation); it is refused, documented, tested, or silent.

**Tier**:
When and where a test runs, set by what the test needs: build-only (compiles on GitHub's machines, no hardware), per-PR (on the bench for every labelled PR, unattended), nightly (on the bench once a night on Staging's main: too long or wearing for every PR), or supervised (with a person at the bench).

**Supervised campaign**:
A campaign run with a person present, for tests needing a power stage or hand-held wires or probes; its record names who supervised it.

**Coverage matrix**:
Each API call, the test that covers it and its tier, or the reason it is a gap.

**Known failure**:
A test that fails on the baseline as well as on the change: a bug that was already there, tracked by its own ticket.

**Reference run**:
A repeated timing measurement whose mean and spread later timing results are compared against.
