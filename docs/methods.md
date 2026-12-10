# Methods and data contract

The study compares modeled walking access to open, free, connected public green-space components. Exact accessible component area is the routing destination and vegetation denominator. Parent park totals are context: multipart geometry is unioned and repeated total-area fields are not summed. Source opening, fee, ownership and date attributes remain traceable.

## Vegetation

Valid positive encoded observations are decoded with explicit APUR offsets and ownership labels. Source-invalid masks, valid numeric zeros, undefined encodings and footprint exclusions remain distinct quality flags. High vegetation is a valid decoded height strictly above 8 m. Confirmed non-high heights are not the same as source NoData or zero backgrounds.

The lower coverage bound is confirmed high-vegetation area / total accessible-component area. The upper adds all areas of unknown high status, including unresolved source NoData and valid-zero backgrounds. Classes are Low below 25%, Moderate from 25% through 50%, High above 50%. A category is definitive only if the entire interval belongs to it. Case B requires lower >50%; case C requires upper >50%. Case X separately assumes source NoData and valid-zero background are nonvegetation; other invalid/unprepared areas remain unknown. This assumption is unvalidated.

## Walking access

Eligible component destinations and population origins are identical within each experiment except for the explicitly controlled size/cooling filters. The pedestrian graph excludes forbidden access/highways and conservative conditional restrictions. Source-tagged entrances and inferred entrances are separate evidence scenarios, neither field-verified. Fixed origins are representative points of municipal cell fragments with constrained modeled connectors. Parks and routes can cross municipal boundaries. Both speeds use the same distances: strict <10 minutes, 3.6 km/h reference and 4.8 km/h comparison. Preparation buffers protect the 600/800 m decisions; longer-distance summaries have context flags.

## Population and equity

INSEE Filosofi 2021 is a published aggregate fiscal population/household source. Imputed 200 m and 1 km flags are retained. The baseline allocates each source cell's group count by its area fraction inside the city. This assumes uniform within-cell distribution; fractional counts are modeled allocations, not people observed at a precise location. Source whole-cell counts must not be added across clipped fragments. The centroid alternative changes weights while retaining origins. Sensitivities exclude imputed cells and change denominators explicitly. Allocation identification bounds are conditional on source totals and fixed origins; they are not sampling confidence intervals.

For every group, the denominator is that group's included allocated population or households. Poor-household coverage divides covered poor households by all included poor households. Age coverage uses each age group's population. Population and household rates must not be combined into one denominator. All groups have identical walking speed in a given scenario; group differences are aggregate spatial associations, not causal effects.

The four exclusive population groups are B, C−B, A−C and total−A under the same conditions. Uncertainty-dependent access is C−B; loss after a confirmed cooling requirement is A−B. Speed and size comparisons keep all other settings fixed and report counts and percentage-point differences. Nearest-small-destination credits partition newly covered modeled population; overlapping reachable-small-space counts must not be summed.

## Schemas and outputs

`schemas/phase1a.yaml` defines parks, population grids, vegetation observations and study areas. `schemas/phase1bc.yaml` adds characterization, walking graph, entrances and conventional accessibility. `schemas/phase1de.yaml` adds destination cooling, distance fields and equity scenarios. `schemas/park_size.yaml` defines the final catalogue and both area conditions. The names are stable module identifiers; earlier outputs are generated intermediates rather than shipped research reports.

`dashboard/data/park_size/catalog.json` determines cities, groups, experiments, assets, controls, units and joins. The bundle contains exact accessible polygons (parent attributes prefixed `parent_`), municipal population fragments, study boundaries, group coverage, per-grid scenarios, speed and size differences, sensitivities and the initial Villejuif contribution records. Compact JSON tables declare `columns` and `rows`; global `grid_index` joins spatial and scenario records. GeoJSON display coordinates are WGS84; measurements use Lambert-93. The manifest checks each asset's SHA-256. `dashboard/data/reference/initial_components.geojson` supports only the fixed initial geometry example.
