<!--
Change class: add exactly ONE label (the "Change class" check fails until you do). It decides the gate:
  class:docs         docs only                              build tier
  class:fix          corrects behaviour, no new API         own test FAIL before / PASS after + per-PR tier
  class:feature      new API or rework                      own new tests + per-PR tier; nightly PASS to graduate
  class:platform     Zephyr / HAL / toolchain               per-PR tier; compared with the pre-* tag to graduate
  class:calibration  sensor scaling or calibration values   production data from 3+ boards
  class:tooling      test framework, SPOC host code, CI      own CI checks; bench run only if it changes what runs there
Details: https://github.com/owntech-foundation/Core-staging/issues/13 and GLOSSARY.md.
-->

Fixes #<ticket>.

## In plain words

**Context.** <the part of Core, in glossary terms>
**Problem.** <what the user sees today>
**Fix.** <what changes for the user>
**Proof.** <the bench test that failed before and passes now, or what is still to run>

## Changes

## Evidence

- **Before:** <criterion, campaign ID, value>
- **After:** <criterion, campaign ID, value>

## Not covered
