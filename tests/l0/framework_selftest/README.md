# L0-FWK: framework self-test

Proves the campaign pipeline (runner, record, review page, control center) without hardware. Run it with `tests/run_all.sh --l0`.

| ID | Criterion | Verdict |
|---|---|---|
| L0-FWK-01 | `tests/catalogue.json` loads and is consistent (`tests/common/catalogue.py`) | PASS or FAIL |
| L0-FWK-02 | Host Python version, for the record | INFO |
| L0-FWK-03 | The review page's dependencies (numpy, matplotlib) are in `.venv` | PASS, or BLOCKED with the command that fixes it |
| L0-FWK-04 | A campaign whose bench calibration failed or was blocked fails; one that did not ask for the bench does not | PASS or FAIL |
| L0-FWK-05 | An on-target campaign stops after a failed or blocked L0-CAL, and its record lists what was not run | PASS or FAIL |
| L0-FWK-06 | Test IDs are named by their test level (L0, L1, L2; [GLOSSARY.md](../../../GLOSSARY.md)): an L1- or L2- ID loads, a D- or L3- ID fails the catalogue check | PASS or FAIL |
