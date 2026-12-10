# Release validation

Checked on 10 December 2026 in an independent single-branch clone, created with Git transport rather than local object sharing. The clone has no object alternates, one root commit and no private development commit object. It used its own newly installed environment, not the development virtual environment or analytical caches.

## Executed locally

| Check | Result |
| --- | --- |
| Python 3.12.13 locked installation (41 packages, physically copied into a new environment) and `pip check` | Passed; no broken requirements |
| `python -m pytest -ra` | 55 passed, 2 skipped; fresh-environment run 20.91 seconds |
| Static dashboard build | Passed; 3 cities, 12 core scenarios per city; 19 bundle assets hash-verified |
| `node --test dashboard/app/model.test.mjs dashboard/app/research-model.test.mjs` | 17 passed; no failures/skips |
| Reconstruction plan and processing CLI `--help` | Ten ordered commands present; all four processing wrappers load without private reports |
| Python compile checks | All retained source and scripts compile |
| Live small-source acquisition | APUR service contract/footprint and IGN schemas fetched; Cachan WFS returned one municipality with code 94016 |
| Served Cachan dashboard smoke test | 19 successful HTTP requests; asset checksums, 87 grids and complete 12-scenario matrix for both entrance settings checked |
| Browser verification of isolated build | Cachan selection, both map panels, speed/cooling controls, Research Findings, population partition, equity controls and source dialog rendered; city-result JSON download completed; no captured console warnings/errors |
| Analytical asset preservation | All 16 original analytical files retained byte-for-byte; only catalogue/provenance/manifests/attribution changed; fixed reference geometry also retained |
| Release tree scan | All tracked files read as text; no credential/key-pattern, personal-provider email, machine-home path, private-deployment identifier or excluded-file matches |

The HTTP smoke check initially used a case-sensitive heading assertion; it was corrected to match the rendered Research Findings heading and rerun successfully. This was a test-harness issue, not a change to analytical results.

## Skipped and unverified

Two Python integration tests explicitly require the excluded cached `data/harmonized/park_size` outputs. They remain skipped in this clean release. Frontend tests independently validate the retained final bundle across cities, speeds, area conditions and policy settings, including source counts, own-group denominators, percentage-point differences, four-way population partitions and geometry audit values.

A full national/regional raw acquisition, full mask recovery and complete three-city GIS rerun were not executed during release preparation. No large raw datasets were downloaded for this verification. Exact historical regeneration depends on upstream snapshot availability. New-city processing, field verification of entrances, independent environmental validation of APUR backgrounds, observed cooling assessment and other operating systems remain unverified.

## Orphan-branch CI: Cachan

`.github/workflows/release-checks.yml` runs the dependency checks, Python tests, dry-run reconstruction, static build, frontend tests and Cachan-only served-data smoke test on push to `public-release` or `main`, plus pull requests/manual dispatch. It performs no deployment and no raw GIS acquisition. Remote GitHub Actions status is checked after the release branch is pushed; the local results above must not be interpreted as a successful hosted CI run.

## Scan scope

The scan covered complete tracked file contents, filenames and symlinks, including all GeoJSON/JSON assets and licence texts. It checks common credentials, PEM private keys, personal-provider emails, machine-home paths, private deployment/repository identifiers and prohibited file categories. Public source feature names and identifiers are retained. This heuristic scan and manual review cannot prove the absence of every possible secret or resolve upstream licensing disputes. Source-specific redistribution evidence and obligations are in `redistribution.md` and `config/source_licences.json`.
