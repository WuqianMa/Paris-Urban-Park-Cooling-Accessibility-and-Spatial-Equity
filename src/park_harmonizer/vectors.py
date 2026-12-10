"""Pure harmonization and spatial extraction, independent of provider field names."""
from __future__ import annotations

import json
import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from .common import clean_number, frame, geometry_key, json_text, polygonal, text

def study_areas(source,registry):
    requested={str(c['insee']):c for c in registry['cities']}
    municipalities=source[(source.admin_level=='municipality') & source.authority_code.isin(requested)].copy()
    if set(municipalities.authority_code)!=set(requested):raise ValueError('Study registry code missing from provider boundaries')
    if municipalities.authority_code.duplicated().any():raise ValueError('Duplicate study boundary codes')
    children=source[(source.admin_level=='subdivision') & source.parent_code.isin(requested)].copy()
    all_areas=pd.concat([municipalities,children],ignore_index=True)
    all_areas=gpd.GeoDataFrame(all_areas,geometry='geometry',crs=source.crs)
    all_areas['source_geometry_repaired']=~all_areas.geometry.is_valid
    all_areas.geometry=all_areas.geometry.map(polygonal)
    if all_areas.geometry.isna().any():raise ValueError('Unusable administrative polygon')
    all_areas['study_area_id']=all_areas.admin_level+':'+all_areas.authority_code
    all_areas['parent_area_id']=all_areas.parent_code.map(lambda c:'municipality:'+text(c) if text(c) is not None else None)
    all_areas['geometry_area_m2']=all_areas.area
    municipalities=all_areas[all_areas.admin_level=='municipality']
    buffers=[]
    for _,r in municipalities.iterrows():
        cfg=requested[r.authority_code];distance=cfg.get('buffer_m',registry['buffer_m'])
        buffers.append({'city_id':r.authority_code,'name':r['name'],'buffer_m':distance,
                        'buffer_role':'preparation_extent_not_accessibility_catchment',
                        'geometry':polygonal(r.geometry.buffer(distance))})
    return all_areas,frame(buffers,source.crs)

def harmonize_parks(source,opening_codes,fee_codes):
    """Deduplicate record equivalents; union entity parts, never sum repeated totals."""
    records=[];quarantine=[]
    for ordinal,(_,r) in enumerate(source.iterrows()):
        g=polygonal(r.geometry)
        if g is None:
            quarantine.append({'source_record_id':r.source_record_id,'source_entity_id':r.source_entity_id,'reason':'no_polygon_after_repair'});continue
        entity=text(r.source_entity_id)
        missing=entity is None
        if missing:entity='unidentified:'+str(r.source_record_id or ordinal)
        provider=r.provider_id;status=opening_codes.get(text(r.opening_code),'unknown');fee=fee_codes.get(text(r.fee_code),'unknown')
        records.append({'park_id':provider+':'+entity,'source_record_id':text(r.source_record_id),
          'record_instance_id':provider+':'+str(r.source_record_id)+':'+str(ordinal),
          'source_entity_id':entity,'provider_id':provider,'name':text(r.source_name),
          'source_city_code':text(r.source_city_code),'opening_code':text(r.opening_code),
          'opening_status':status,'fee_code':text(r.fee_code),'fee_status':fee,
          'reported_part_area_m2':clean_number(r.reported_part_area_m2),
          'reported_total_area_ha':clean_number(r.reported_total_area_ha),
          'reported_open_area_ha':clean_number(r.reported_open_area_ha),
          'source_attributes_json':r.source_attributes_json,
          'geometry_repaired':not r.geometry.is_valid,'missing_entity_identifier':missing,
          'geometry_key':geometry_key(g),'geometry':g})
    raw=frame(records,source.crs)
    raw['source_record_id_duplicated']=raw.source_record_id.duplicated(keep=False)
    parts=[];parks=[];lineage=[]
    for park_id,group in raw.groupby('park_id',sort=True):
        for key,p in group.groupby(['geometry_key','opening_status','fee_status'],sort=True,dropna=False):
            geom=p.geometry.iloc[0]
            # Geometry/status/fee equivalent records share a part but all source records survive in lineage.
            part_id=park_id+':'+key[0][:20]+':'+key[1]+':'+key[2]
            parts.append({'part_id':part_id,'park_id':park_id,'provider_id':p.provider_id.iloc[0],
              'opening_status':key[1],'fee_status':key[2], 'source_record_count':len(p),
              'source_record_ids_json':json_text(sorted(p.source_record_id.dropna().tolist())),
              'geometry_area_m2':geom.area,'geometry_repaired':bool(p.geometry_repaired.any()),'geometry':geom})
            for _,r in p.iterrows():
                lineage.append({k:v for k,v in r.items() if k not in ['geometry','geometry_key']}|{'part_id':part_id})
        geom=polygonal(shapely.union_all(group.geometry.values))
        statuses=sorted(set(group.opening_status));fees=sorted(set(group.fee_status))
        row={'park_id':park_id,'provider_id':group.provider_id.iloc[0],
          'source_entity_id':group.source_entity_id.iloc[0],
          'names_json':json_text(sorted(set(group['name'].dropna()))),
          'source_city_codes_json':json_text(sorted(set(group.source_city_code.dropna()))),
          'opening_status':statuses[0] if len(statuses)==1 else 'mixed',
          'opening_statuses_json':json_text(statuses),
          'fee_status':fees[0] if len(fees)==1 else 'mixed','fee_statuses_json':json_text(fees),
          'source_record_count':len(group),'unique_geometry_count':group.geometry_key.nunique(),
          'repeated_geometry_record_count':len(group)-group.geometry_key.nunique(),
          'geometry_area_m2':geom.area,'sum_source_geometry_area_m2':group.area.sum(),
          'geometry_overlap_removed_m2':max(0.,float(group.area.sum()-geom.area)),
          'geometry_repaired':bool(group.geometry_repaired.any()),'geometry':geom}
        for name in ['reported_total_area_ha','reported_open_area_ha']:
            values=sorted(set(group[name].dropna()))
            row[name+'_values_json']=json_text(values)
            row[name+'_conflict']=len(values)>1
            row[name+'_single_value']=values[0] if len(values)==1 else None
        parks.append(row)
    return frame(parks,source.crs),frame(parts,source.crs),pd.DataFrame(lineage),pd.DataFrame(quarantine)

def harmonize_population(source):
    g=source.copy();g['geometry_repaired']=~g.geometry.is_valid;g.geometry=g.geometry.map(polygonal)
    if g.geometry.isna().any():raise ValueError('Unusable source grid geometry; do not fabricate locations')
    g['grid_id']=g.provider_id+':'+g.source_cell_id.astype(str)
    if g.grid_id.duplicated().any():raise ValueError('Duplicate population grid IDs; must resolve before allocation')
    g['geometry_area_m2']=g.area
    if 'native_grid_side_m' not in g:g['native_grid_side_m']=np.nan
    for name in ['imputed_200m','imputed_1km']:
        values=pd.to_numeric(g[name],errors='coerce')
        invalid=~values.isin([0,1]);g[name+'_invalid_flag']=invalid
        g[name]=values.map({0:False,1:True}).astype('boolean')
    numerical=['population','households','poor_households','income_level_sum']+[n for n in g.columns if n.startswith('age_')]
    g['numeric_invalid_flag']=False
    for col in numerical:
        g[col]=pd.to_numeric(g[col],errors='coerce')
        g['numeric_invalid_flag']|=g[col].isna() | (g[col]<0)
    g['poverty_denominator']='households';g['population_scope']='fiscal_population'
    g['poverty_count_exceeds_denominator']=g.poor_households>g.households+1e-8
    g['age_sum_minus_population']=g[[c for c in g.columns if c.startswith('age_') and c!='age_sum_minus_population']].sum(axis=1)-g.population
    # No rounding/replacement: source imputed fractional counts are preserved.
    return g

def extract_city(areas,buffers,parks,parts,population,code):
    boundary=areas[(areas.admin_level=='municipality')&(areas.authority_code==code)].iloc[0].geometry
    buffer=buffers[buffers.city_id==code].iloc[0].geometry
    selected=parks[parks.intersects(buffer)].copy()
    selected['full_park_area_m2']=selected.geometry_area_m2
    selected['city_overlap_area_m2']=selected.geometry.intersection(boundary).area
    selected['aoi_overlap_area_m2']=selected.geometry.intersection(buffer).area
    selected['crosses_city_boundary']=(selected.city_overlap_area_m2>0)&(selected.city_overlap_area_m2<selected.full_park_area_m2-0.01)
    selected['selection_role']=np.where(selected.city_overlap_area_m2>0,'intersects_city','surrounding_buffer_only')
    selected.geometry=selected.geometry.intersection(buffer).map(polygonal)
    selected=selected[selected.geometry.notna()].copy()
    selected['geometry_area_m2']=selected.area;selected['extraction_city_id']=code
    p=parts[parts.intersects(buffer)].copy();p['full_part_area_m2']=p.geometry_area_m2
    p.geometry=p.geometry.intersection(buffer).map(polygonal);p['geometry_area_m2']=p.area;p['extraction_city_id']=code
    p=p[p.geometry.notna()].copy()
    # Cell values retain their full-cell meaning even where their polygon crosses a city.
    pop=population[population.intersects(buffer)].copy();pop['extraction_city_id']=code
    fragments=pop[pop.intersects(boundary)].copy();full=fragments.geometry_area_m2.copy()
    fragments.geometry=fragments.geometry.intersection(boundary).map(polygonal)
    fragments=fragments[fragments.geometry.notna()].copy()
    fragments['intersection_area_m2']=fragments.area
    fragments['full_cell_area_m2']=full.loc[fragments.index]
    fragments['geometry_area_m2']=fragments.area
    fragments['cell_fraction_in_city']=(fragments.intersection_area_m2/full.loc[fragments.index]).clip(0,1)
    fragments['allocation_rule']='fraction_only_counts_unallocated'
    fragments['counts_apply_to']='original_full_source_cell_not_fragment'
    fragments['extraction_city_id']=code
    coverage=[]
    for label,subset in [('inventory_all_statuses',p),('source_open_status_only',p[p.opening_status=='open']),
                          ('source_open_and_free_only',p[(p.opening_status=='open')&(p.fee_status=='free')])]:
        if subset.empty:continue
        clipped=subset.geometry.intersection(boundary)
        union=polygonal(shapely.union_all(clipped.values))
        if union is not None:
            coverage.append({'city_id':code,'coverage_role':label,'union_area_m2':union.area,
              'overlap_excess_from_parts_m2':max(0,float(clipped.area.sum()-union.area)),
              'aggregation_rule':'geometric_union; categories_overlap_do_not_sum','geometry':union})
    city_areas=areas[(areas.authority_code==code)|(areas.parent_code==code)].copy()
    return {'study_areas':city_areas,'study_buffers':buffers[buffers.city_id==code].copy(),
      'parks':selected,'park_parts':p,'park_coverage':frame(coverage,areas.crs),
      'population_grids':pop,'population_city_intersections':fragments}
