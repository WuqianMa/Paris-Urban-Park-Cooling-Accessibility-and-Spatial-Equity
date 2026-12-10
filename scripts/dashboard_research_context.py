"""Summarize existing accepted JSON assets for fixed initial research examples.

No network, spatial overlay, routing, raster access or GIS reprocessing occurs.
"""
import hashlib,json

def research_context(root,catalog):
    source=root/'dashboard/data/reference/initial_components.geojson'
    features=json.loads(source.read_text())['features'];rows=[f['properties'] for f in features]
    threshold=.5  # Accepted high-potential rule, unchanged.
    audit={'scope':'Initial Cachan, Villejuif and Paris study; open/free connected components of at least one hectare',
      'eligible_components':len(rows),'different_parent_geometry':sum(not r['parent_geometry_identical'] for r in rows),
      'confirmed_membership_changes':sum(bool(r['case_B'])!=(r['parent_high_lower_for_audit_only']>threshold) for r in rows),
      'possible_membership_changes':sum(bool(r['case_C'])!=(r['parent_high_upper_for_audit_only']>threshold) for r in rows),
      'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
      'source_asset':'accepted initial destination/component statistics, not a new GIS computation'}
    return {'schema_version':'1.0.0','analytical_catalog_sha256':hashlib.sha256((root/'dashboard/data/park_size/catalog.json').read_bytes()).hexdigest(),
      'initial_geometry_audit':audit,
      'examples':{'focus_city_id':'94076','contrast_city_ids':['94016','94076'],'uncertainty_city_id':'75056',
        'lilas':{'city_id':'94076','destination_id':'ipr_bev2024:4218:df477f04a581cea76567','source_entity_id':'4218',
          'label':'Parc des Lilas — Villejuif source record','scope':'Fixed example from the initial proof of concept; same-named records must not be merged.'}},
      'research_policy':{'entrances_follow_global_settings':True,'allocation_follows_global_settings':True,'imputation_follows_global_settings':True,
        'contributions':'Existing focus-city contribution records retain area_uniform / include_all; entrance evidence follows the shared setting.'}}
