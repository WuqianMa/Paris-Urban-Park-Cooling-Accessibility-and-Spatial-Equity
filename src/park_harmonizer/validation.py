"""Independent geometric, provenance and denominator invariants on real outputs."""
from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

REQUIRED={
 'study_areas':['study_area_id','authority_code','admin_level','parent_area_id','geometry_area_m2'],
 'parks':['park_id','opening_status','fee_status','geometry_area_m2','source_record_count'],
 'park_parts':['part_id','park_id','opening_status','fee_status','geometry_area_m2'],
 'population_grids':['grid_id','population','households','poor_households','imputed_200m','imputed_1km','source_city_codes'],
 'vegetation_observations':['observation_id','source_path','source_sha256','source_mask_recovered','height_path','labels_path','flags_path','canopy_percentage_permitted']}

def validate_global(tables,cities,population_field_map=None):
    checks=[]
    def check(name,value,details=None):
        checks.append({'name':name,'passed':bool(value),'details':details})
    for name,g in tables.items():
        if not isinstance(g,gpd.GeoDataFrame):continue
        check(name+':projected_crs',g.crs is not None and g.crs.to_epsg()==2154)
        check(name+':valid_nonempty_geometry',bool(g.geometry.notna().all() and g.geometry.is_valid.all() and (~g.geometry.is_empty).all()))
        if name in REQUIRED:check(name+':required_columns',set(REQUIRED[name])<=set(g.columns))
        if 'geometry_area_m2' in g:check(name+':area_units_consistent',np.allclose(g.geometry_area_m2,g.area,atol=.01,rtol=1e-10))
    p=tables['parks'];parts=tables['park_parts'];pop=tables['population_grids'];areas=tables['study_areas']
    check('parks:unique_canonical_id',p.park_id.is_unique)
    check('parts:unique_canonical_id',parts.part_id.is_unique)
    check('parts:all_have_parent',set(parts.park_id)<=set(p.park_id))
    check('parks:union_never_exceeds_sum_of_parts',bool((p.geometry_area_m2<=p.sum_source_geometry_area_m2+.01).all()))
    for _,park in p.iterrows():
        union=shapely.union_all(parts.loc[parts.park_id==park.park_id,'geometry'].values)
        check('park_union:'+park.park_id,union.symmetric_difference(park.geometry).area<.01)
    check('population:unique_grid_id',pop.grid_id.is_unique)
    aliases=population_field_map or {}
    count_columns=['population','households','poor_households','income_level_sum']+[n for n in pop.columns if n.startswith('age_') and n!='age_sum_minus_population']
    for column in count_columns:
        if column in aliases:
            check('population:source_count_preserved:'+column,np.allclose(pop[column],pop['src__'+aliases[column]],equal_nan=True))
    check('population:no_implicit_allocation',set(pop.poverty_denominator)=={'households'} and set(pop.population_scope)=={'fiscal_population'})
    all_fractions=[];city_summary={}
    for code,layers in cities.items():
        boundary=layers['study_areas'][layers['study_areas'].admin_level=='municipality'].geometry.iloc[0]
        buffer=layers['study_buffers'].geometry.iloc[0]
        check('city_spatial_selection:'+code,bool(layers['parks'].intersects(buffer).all()))
        check('city_clipping:'+code,all(g.difference(buffer).area<.01 for g in layers['parks'].geometry))
        f=layers['population_city_intersections']
        check('population_fractions:'+code,bool(f.cell_fraction_in_city.between(0,1).all()))
        if 'population' in aliases:
            check('population_counts_not_apportioned:'+code,np.allclose(f.population,f['src__'+aliases['population']],equal_nan=True))
        check('population_fragment_area:'+code,np.allclose(f.geometry_area_m2,f.area,atol=.01))
        check('population_fragment_within_city:'+code,all(g.difference(boundary).area<.01 for g in f.geometry))
        all_fractions.append(f[['grid_id','cell_fraction_in_city']])
        coverage=layers['park_coverage'];all_geom=shapely.union_all(layers['park_parts'].geometry.intersection(boundary).values)
        inv=coverage[coverage.coverage_role=='inventory_all_statuses'].geometry.iloc[0]
        check('park_coverage_no_double_count:'+code,inv.symmetric_difference(all_geom).area<.01)
        children=layers['study_areas'][layers['study_areas'].admin_level=='subdivision']
        if len(children):check('subdivision_union:'+code,children.geometry.union_all().symmetric_difference(boundary).area<1)
        city_summary[code]={'park_entities_in_buffer':len(layers['parks']),
          'park_entities_intersecting_city':int((layers['parks'].city_overlap_area_m2>0).sum()),
          'cross_boundary_park_entities':int(layers['parks'].crosses_city_boundary.sum()),
          'buffer_only_park_entities':int((layers['parks'].selection_role=='surrounding_buffer_only').sum()),
          'park_parts_in_buffer':len(layers['park_parts']),
          'park_union_area_in_city_m2':inv.area,'part_overlap_excess_in_city_m2':float(layers['park_parts'].geometry.intersection(boundary).area.sum()-inv.area),
          'population_cells_in_buffer':len(layers['population_grids']),'population_cells_intersecting_city':len(f),
          'partial_boundary_population_cells':int((f.cell_fraction_in_city<1-1e-8).sum()),
          'imputed_population_cells_intersecting_city':int(f.imputed_200m.fillna(False).sum()),
          'subdivisions':len(children)}
    fractions=pd.concat(all_fractions).groupby('grid_id').cell_fraction_in_city.sum()
    check('cross_city_allocation_fractions_do_not_exceed_one',bool((fractions<=1+1e-8).all()))
    if 'vegetation_observations' in tables:
        v=tables['vegetation_observations'];check('vegetation:no_unqualified_canopy_percentages',not v.canopy_percentage_permitted.any())
        check('vegetation:all_masks_recovered',v.source_mask_recovered.all())
        check('vegetation:no_source_mask_conflicts',v.source_mask_snapshot_conflict_count.sum()==0)
    failed=[c for c in checks if not c['passed']]
    return {'checks':checks,'passed_count':len(checks)-len(failed),'failed_count':len(failed),
      'city_summary':city_summary,'warnings':{'numeric_invalid_population_cells':int(pop.numeric_invalid_flag.sum()),
      'household_poverty_exceeds_households':int(pop.poverty_count_exceeds_denominator.sum()),
      'population_age_sum_discrepancy_cells':int((pop.age_sum_minus_population.abs()>1e-6).sum()),
      'whole_park_total_area_conflicts':int(p.reported_total_area_ha_conflict.sum()),
      'mixed_opening_status_parks':int((p.opening_status=='mixed').sum()),
      'source_nodata_interpretation':'Unresolved inside footprint; retained as unknown, never treated as zero vegetation'}}
