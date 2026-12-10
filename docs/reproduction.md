# Reproduction

## Two independent paths

The retained final bundle runs the dashboard without acquiring data or installing GIS dependencies. Use the README build and local server commands. The GIS workflow reconstructs that bundle from upstream data. It requires Python 3.12, the pinned `requirements.lock`, network access and enough disk for national/regional source files and derived rasters. Tested platform: macOS arm64, Python 3.12.13; portability to other platforms is unverified. `fcntl` acquisition locks require a POSIX platform.

The acquisition configuration limits each resource to 700 MiB, total raw downloads to 2 GiB and reserves at least 5 GiB free disk. The INSEE archive is about 295 MiB; the OSM extract about 325 MiB; the parks export about 35 MiB. The national grid expands to roughly 1–2 GiB. Allow at least 10 GiB working space for unpacking, rasters, routing and temporary outputs. These are planning estimates, not newly measured execution benchmarks.

## Environment and tests

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip check
.venv/bin/python -m pytest -ra
python3 scripts/build_dashboard.py
node --test dashboard/app/model.test.mjs dashboard/app/research-model.test.mjs
```

Node is only needed for frontend tests. The browser has no third-party runtime dependencies. The lock excludes document-conversion and model-runtime packages that the GIS workflow does not use.

## Ordered acquisition and processing

Run from the repository root. `scripts/reproduce.py` prints the plan without downloading or processing. `--execute` runs these commands in order and fails on errors:

```sh
.venv/bin/python scripts/acquire_metadata.py
.venv/bin/python scripts/acquire_core.py
.venv/bin/python scripts/unpack_filosofi.py
.venv/bin/python scripts/acquire_vegetation.py
.venv/bin/python scripts/recover_apur_masks.py
.venv/bin/python scripts/run_phase1a.py
.venv/bin/python scripts/verify_phase1a_rasters.py
.venv/bin/python scripts/run_phase1bc.py
.venv/bin/python scripts/run_phase1de.py
.venv/bin/python scripts/run_park_size.py
```

The file names identify processing modules, not acceptance gates. They do not require historical reports. Acquisition obtains service contracts and footprints, WFS municipality and municipal-subdivision subsets selected by the registry, IPR park polygons, the official INSEE grid archive, Paris classification reference and the dated Geofabrik extract. Vegetation acquisition plans native-resolution deduplicated tiles over the study buffers. The mask command compares Float32/U8 masks in at most three small windows, then recovers source-validity masks on the same tile grid. Quantized U8 values never replace height observations. No additional semantic-diagnostics loop is required.

Processing generates local `data/harmonized`, `reports` (validation, maps, benchmarks and manifests), caches and dashboard exports. These directories are ignored except the final dashboard bundle. The walking graph is built once; later modules reuse topology, origin attachments and distances where the destination set permits. `--run-label NAME` labels processing benchmarks; repeating commands reuses checksum-validated caches. `--force` rebuilds derived stages without changing raw data. `--modules` supports independent processing where documented by each command's `--help`. A complete initial run needs every ordered prerequisite.

Successful downloads are immutable and have URL/checksum sidecars. Do not mix provider vintages silently. To acquire a changed source, use a new version/path in configuration and update its provenance. Check file counts and dates, geometry and population validation, mask agreement, A ≥ C ≥ B, and cross-boundary route checks before replacing the final bundle. Rebuild and run frontend tests after export. Regeneration changes source snapshots and may change results.

## Historical snapshot and remaining verification

`config/source_snapshot.json` records upstream acquisition URLs, dates, bytes and SHA-256 values for the bundled analytical snapshot; `config/release_provenance.json` preserves method/source metadata and derived input fingerprints. Service-based exports can change and dated OSM extracts may expire. Acquisition commands reconstruct the method using available sources; exact byte-for-byte historical regeneration is not guaranteed without the original upstream snapshot. Do not silently substitute a current OSM extract: update its path and timestamp together and report the changed vintage.

The initial one-hectare geometry audit is an explicitly fixed proof-of-concept example with its own retained, checksummed reference asset. It is not replaced when a new city is added. Generic charts use the live catalogue and scenario data.

See [validation](validation.md) for what was actually executed in a fresh checkout. A complete raw-data acquisition and full three-city GIS rerun were not executed during release preparation. The large raw inputs are excluded by design; no unverified full-run timing or memory claims are made here. Processing commands emit those benchmarks when run.

## Continuous integration

`.github/workflows/release-checks.yml` installs the locked GIS dependencies, runs the Python/frontend tests, checks the dry-run reconstruction plan, builds the standalone dashboard, and serves it for a Cachan-only HTTP/data smoke test (`scripts/check_dashboard.py --city 94016`). It does not download raw GIS inputs or deploy a website. The same workflow works after transfer to a separate repository on `main` or `public-release`.
