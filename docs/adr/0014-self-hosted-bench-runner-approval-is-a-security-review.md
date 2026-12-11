---
status: accepted
date: 2026-11-25
---

# The SPOC bench runner is self-hosted, and approving a labelled run is a security review

Decided by Luiz Villa: the runner on 2026-11-25 ([Core-staging#4](https://github.com/owntech-foundation/Core-staging/issues/4) research, [#12](https://github.com/owntech-foundation/Core-staging/issues/12) build), the approvers on 2026-12-03 ([#13](https://github.com/owntech-foundation/Core-staging/issues/13#issuecomment-7379820451)). Recorded as an ADR on 2026-12-11.

A self-hosted GitHub runner on Luiz's laptop (user `spoc-runner`) runs the SPOC campaigns. The repository is public, so the bench never runs code from a plain `pull_request` trigger: a fork could rewrite the workflow.
- One trusted `spoc.yml` on `main` starts on the `spoc-run` label or on a dispatch.
- The job waits for approval in the `spoc-bench` environment.
- It runs the exact reviewed SHA, merged onto `main`, with read-only rights and no secrets.
- A hook refuses any other workflow.
- The write token stays on a GitHub-hosted job, which posts the verdict.

A labelled run executes the PR's host scripts on the bench computer, so **approving it is a security review**. The approver checks that the diff to `tests/`, `.github/` and `tests/runner/` does nothing outside the bench. The approvers are Luiz and the Core maintainers he names as reviewers of `spoc-bench`. Approving one's own PR is allowed.

## Considered options

- **Luiz runs `tests/run_all.sh` by hand.** Rejected: no verdict on the PR, and every run depends on Luiz's time.
- **A dedicated Raspberry Pi bench.** Better in the end: nothing personal on the host, and it can be re-imaged. It is not built yet, and the same YAML moves to it later.

## Consequences

- The laptop is shared with other work. The host-wide bench lock (`tests/common/bench_lock.sh`) protects a campaign from people and other sessions, which GitHub's concurrency group does not cover.
- The bench's tools are those installed on the laptop. For example, two OpenOCD versions are installed side by side (Core-staging#150).
