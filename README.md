# Park Access Observatory

How does a vegetation-based cooling requirement change modeled walking access to public green spaces, and who is covered under different assumptions?

This is an AI-assisted research proof of concept for Cachan, Villejuif and Paris. It combines source data, reusable GIS processing and an interactive research dashboard. Vegetation height is a proxy for potential shade and cooling. The project does not measure temperatures or provide a validated thermal assessment.

[Open the live Park Access Observatory](https://wuqianma.github.io/Paris-Urban-Park-Cooling-Accessibility-and-Spatial-Equity/).

## Experimental design

Each city has 12 comparable core experiments: two walking speeds (3.6 and 4.8 km/h), two minimum accessible-component areas (none and one hectare), and three destination sets:

- A: eligible open, free public green spaces.
- B: confirmed high potential, with the lower high-vegetation coverage bound above 50%.
- C: possible high potential, with the upper bound above 50%.

The sets are nested: A contains C, which contains B. Strictly less than ten minutes corresponds to 600 m or 800 m on the same walking network. The 3.6 km/h reference follows the [Institut Paris Region assessment methodology](https://www.institutparisregion.fr/fileadmin/DataStorage/SavoirFaire/NosTravaux/planification/idf2040/carteevtsdrife/OffreCarenceEV2026_Note_V2-.pdf). The ten-minute and one-hectare comparisons are informed by [SDRIF-E OR27](https://www.institutparisregion.fr/fileadmin/DataStorage/SavoirFaire/NosTravaux/planification/idf2040/sdrife/fascicules-cartes/okdecret/Sdrif_2025_OR.pdf). This implementation uses different origins and network assumptions from the IPR assessment.

The height threshold (>8 m) and coverage classes (<25%, 25–50%, >50%) follow the [Paris/APUR public classification](https://opendata.paris.fr/explore/dataset/ilots-de-fraicheur-espaces-verts-frais/). Source NoData and valid-zero backgrounds retain unknown high-vegetation status. An exploratory nonvegetation assumption is kept separately.

## Run the dashboard

Python 3.12+ and a modern browser are sufficient. No raw GIS data, API keys, Node packages or external basemap are needed.

```sh
python3 scripts/build_dashboard.py
python3 -m http.server 8000 --bind 127.0.0.1 --directory dashboard/app/dist
```

Open <http://127.0.0.1:8000>. The dashboard includes two scenario maps, interactive Research Findings, demographic comparisons, park inspection, uncertainty, provenance and downloads. Serve the built `dist` directory on any static host. GitHub Pages publishes this directory through `.github/workflows/pages.yml` on pushes to `main`. The workflow builds the dashboard, runs the frontend tests and checks Cachan under the repository subpath before deployment. It uses the retained derived bundle. The site includes local copies of the data licence texts.

For frontend validation, install Node.js 22+ and run:

```sh
node --test dashboard/app/model.test.mjs dashboard/app/research-model.test.mjs
```

Build first: one test verifies the generated research context against its reference asset.

## Reproduce the research

The complete acquisition and processing code is included. Raw national grids, regional OSM data and vegetation tiles are intentionally acquired through the workflow rather than stored here. See [reproduction instructions](docs/reproduction.md) for environments, storage, ordered commands, cache behavior, snapshot limitations and checks actually executed.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pytest -ra
.venv/bin/python scripts/reproduce.py
# Review the printed plan and source/storage requirements before executing:
.venv/bin/python scripts/reproduce.py --execute
```

## Data and methods

Sources are IGN administrative boundaries, Institut Paris Region public green-space polygons, APUR vegetation heights, OpenStreetMap/Geofabrik pedestrian data and INSEE Filosofi population, age and household-poverty grids. Source observation dates differ. The final derived bundle and its checksums are included under `dashboard/data/park_size`; the fixed initial geometry example is under `dashboard/data/reference`.

The pipeline acquires and validates sources, harmonizes geometries and attributes, decodes height observations with explicit flags, characterizes exact accessible components, builds the walking network, caches distances, runs cooling and equity scenarios, and exports one registry-driven catalogue. See [methods and schemas](docs/methods.md), [city extension](docs/adding-cities.md) and the [redistribution audit](docs/redistribution.md).

## Limitations

APUR masks can be recovered technically, but the environmental meaning of source NoData and valid-zero backgrounds remains unresolved. Bounds describe that proxy uncertainty, not statistical temperature confidence intervals. Public-access status and tagged or inferred entrances are static and not field-verified. Walking speeds are identical for all population groups within a scenario. Fiscal counts do not represent every resident; boundary allocation and imputation affect denominators. Results describe aggregate spatial associations and do not establish individual characteristics or causation. Longer routes may be limited by preparation buffers. Adding a city outside the current sources' coverage requires suitable adapters and source validation.

## Licences and attribution

Source code and original documentation: [MIT](LICENSE). Data are separate: the adapted database is offered under [ODbL 1.0](licenses/ODbL-1.0.txt), with original source rights and attribution preserved. Contains information from © IGN; L’Institut Paris Region; APUR; INSEE; © OpenStreetMap contributors / Geofabrik; and the Ville de Paris/APUR methodological reference. See [source-specific obligations](docs/redistribution.md) before redistribution. No publisher endorsement is implied.
