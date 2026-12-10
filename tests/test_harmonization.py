"""Small synthetic fixtures test invariants; no fixture replaces real observations."""
import json
from pathlib import Path
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.affinity import rotate
from shapely.geometry import Polygon, box
import yaml
from park_harmonizer.common import frame, polygonal
from park_harmonizer.runtime import StageCache, fingerprint
from park_harmonizer.vegetation import Flag, decode_height
from park_harmonizer.vectors import study_areas, harmonize_parks, harmonize_population, extract_city

ROOT=Path(__file__).resolve().parents[1]
RANGES=yaml.safe_load((ROOT/'config/phase1a.yaml').read_text())['providers']['vegetation']['encoding_ranges']

def park_source(geometries,ids=None,entity='P',statuses=None,fees=None):
    n=len(geometries)
    return frame([{'source_record_id':(ids or list(map(str,range(n))))[i],
       'source_entity_id':entity,'provider_id':'different_provider','source_name':'Test park',
       'source_city_code':'MISLEADING_ATTRIBUTE','opening_code':(statuses or ['1']*n)[i],
       'fee_code':(fees or ['0']*n)[i],'reported_part_area_m2':g.area,
       'reported_total_area_ha':10.0,'reported_open_area_ha':7.0,
       'source_attributes_json':'{"unchanged":true}','geometry':g} for i,g in enumerate(geometries)],2154)

def harmonize(source):return harmonize_parks(source,{'1':'open','3':'restricted'},{'0':'free','1':'paid'})

def population_source(geometry,population=100.5,imputed=1):
    return frame([{'source_cell_id':'cell-1','parent_cell_id':'parent-1','source_city_codes':'X,Y',
      'population':population,'households':40.5,'poor_households':5.5,'income_level_sum':10000.0,
      'imputed_200m':imputed,'imputed_1km':0,'age_0_3':10.5,'age_unknown':90.0,
      'src__arbitrary_persons':population,'provider_id':'alternate_census','observation_year':2021,'geometry':geometry}],2154)

def areas_and_buffers():
    source=frame([{'authority_code':'X','name':'West','parent_code':None,'admin_level':'municipality','provider_id':'alt','geometry':box(0,0,1,1)},
                  {'authority_code':'Y','name':'East','parent_code':None,'admin_level':'municipality','provider_id':'alt','geometry':box(1,0,2,1)},
                  {'authority_code':'child-X','name':'Child','parent_code':'X','admin_level':'subdivision','provider_id':'alt','geometry':box(0,0,1,1)}],2154)
    return study_areas(source,{'cities':[{'insee':'X'},{'insee':'Y'}],'buffer_m':.1})

def test_source_zero_and_nodata_are_not_collapsed():
    raw=np.array([[0,0,125.3,12.5]],dtype='float32');before=raw.copy()
    out=decode_height(raw,RANGES,np.array([[True,False,True,True]]))
    assert np.isnan(out['height_m'][0,0]) and np.isnan(out['height_m'][0,1])
    assert out['quality_flags'][0,0]==Flag.VALID_NUMERIC_ZERO_BACKGROUND
    assert out['quality_flags'][0,1]==Flag.SOURCE_NODATA
    assert out['height_m'][0,2]==pytest.approx(25.3,abs=1e-5)
    assert out['ownership'][0].tolist()==[0,0,2,1]
    np.testing.assert_array_equal(raw,before)

def test_no_source_mask_keeps_zero_ambiguous():
    out=decode_height(np.array([0.,105.]),RANGES)
    assert out['quality_flags'][0]==Flag.AMBIGUOUS_ZERO_WITHOUT_MASK
    assert np.isnan(out['height_m'][0])

def test_outside_footprint_is_missing_even_if_numeric():
    out=decode_height(np.array([125.]),RANGES,np.array([True]),np.array([False]))
    assert np.isnan(out['height_m'][0]);assert out['quality_flags'][0]&Flag.OUTSIDE_SOURCE_FOOTPRINT

def test_unknown_codes_are_not_decoded_modulo_100():
    out=decode_height(np.array([200.,999.,1100.,2100.,3100.]),RANGES,np.ones(5,dtype=bool))
    assert np.isnan(out['height_m']).all()
    assert np.all(out['quality_flags']&int(Flag.UNRECOGNIZED_ENCODING))

def test_external_geography_does_not_invent_public_ownership():
    out=decode_height(np.array([1020.]),RANGES,np.array([True]))
    assert out['height_m'][0]==20 and out['encoding_class'][0]==3 and out['ownership'][0]==0

def test_zero_offset_boundary_is_flagged():
    out=decode_height(np.array([100.,1000.]),RANGES,np.ones(2,dtype=bool))
    assert (out['height_m']==0).all()
    assert (out['quality_flags']==int(Flag.ZERO_DECODED_HEIGHT_UNVERIFIED)).all()

def test_nonfinite_and_negative_values_do_not_become_observations():
    out=decode_height(np.array([np.nan,np.inf,-1.]),RANGES)
    assert np.isnan(out['height_m']).all()
    assert out['quality_flags'][0]&Flag.NONFINITE and out['quality_flags'][2]&Flag.NEGATIVE_RAW_VALUE

def test_mask_conflict_is_explicit():
    out=decode_height(np.array([125.]),RANGES,np.array([False]))
    assert np.isnan(out['height_m'][0])
    assert out['quality_flags'][0]&Flag.SOURCE_MASK_SNAPSHOT_CONFLICT

def test_duplicate_ids_and_repeated_totals_do_not_double_area():
    parks,parts,lineage,_=harmonize(park_source([box(0,0,1,1),box(0,0,1,1)],ids=['same','same']))
    assert len(parks)==len(parts)==1 and len(lineage)==2
    assert parks.geometry_area_m2.iloc[0]==1 and parks.sum_source_geometry_area_m2.iloc[0]==2
    assert parks.reported_total_area_ha_single_value.iloc[0]==10
    assert lineage.source_record_id_duplicated.all()

def test_multipart_union_preserves_gap_and_overlap_is_removed():
    parks,parts,_,_=harmonize(park_source([box(0,0,1,1),box(2,0,3,1),box(.5,0,1.5,1)]))
    assert parks.geometry_area_m2.iloc[0]==pytest.approx(2.5)
    assert len(parks.geometry.iloc[0].geoms)==2

def test_mixed_opening_and_fee_evidence_survives():
    parks,parts,_,_=harmonize(park_source([box(0,0,1,1),box(0,0,1,1)],statuses=['1','3'],fees=['0','1']))
    assert parks.opening_status.iloc[0]=='mixed' and parks.fee_status.iloc[0]=='mixed'
    assert len(parts)==2 and parks.geometry_area_m2.iloc[0]==1

def test_conflicting_total_area_fields_are_not_arbitrarily_selected():
    source=park_source([box(0,0,1,1),box(1,0,2,1)]);source.loc[1,'reported_total_area_ha']=20
    parks,_,_,_=harmonize(source)
    assert parks.reported_total_area_ha_conflict.iloc[0]
    assert parks.reported_total_area_ha_single_value.iloc[0] is None
    assert json.loads(parks.reported_total_area_ha_values_json.iloc[0])==[10,20]

def test_repair_keeps_both_polygon_lobes():
    g=polygonal(Polygon([(0,0),(2,2),(0,2),(2,0),(0,0)]))
    assert g.is_valid and g.area==2 and len(g.geoms)==2

def test_generic_child_relations_need_no_city_specific_rules():
    areas,_=areas_and_buffers();child=areas[areas.authority_code=='child-X'].iloc[0]
    assert child.parent_area_id=='municipality:X'

def test_spatial_cross_boundary_selection_ignores_misleading_code():
    areas,buffers=areas_and_buffers();parks,parts,_,_=harmonize(park_source([box(.8,.2,1.2,.8)]))
    pop=harmonize_population(population_source(box(.5,0,1.5,1)))
    a=extract_city(areas,buffers,parks,parts,pop,'X');b=extract_city(areas,buffers,parks,parts,pop,'Y')
    assert len(a['parks'])==len(b['parks'])==1
    assert a['parks'].park_id.iloc[0]==b['parks'].park_id.iloc[0]
    assert a['parks'].crosses_city_boundary.iloc[0]

def test_boundary_fractions_preserve_whole_cell_counts_and_denominators():
    areas,buffers=areas_and_buffers();parks,parts,_,_=harmonize(park_source([box(.8,.2,1.2,.8)]))
    pop=harmonize_population(population_source(box(.5,0,1.5,1)))
    fragments=[extract_city(areas,buffers,parks,parts,pop,c)['population_city_intersections'].iloc[0] for c in ['X','Y']]
    assert sum(r.cell_fraction_in_city for r in fragments)==pytest.approx(1)
    assert all(r.population==100.5 and r.poor_households==5.5 and r.households==40.5 for r in fragments)
    assert all(r.counts_apply_to=='original_full_source_cell_not_fragment' for r in fragments)
    assert all(r.imputed_200m and r.poverty_denominator=='households' for r in fragments)

def test_invalid_imputation_and_missing_counts_stay_unknown():
    source=population_source(box(0,0,1,1),population=np.nan,imputed=2)
    out=harmonize_population(source)
    assert pd.isna(out.imputed_200m.iloc[0]) and out.imputed_200m_invalid_flag.iloc[0]
    assert pd.isna(out.population.iloc[0]) and out.numeric_invalid_flag.iloc[0]

def test_rotated_grid_is_not_rebuilt_as_axis_aligned_square():
    g=rotate(box(0,0,200,200),10);out=harmonize_population(population_source(g))
    assert out.geometry.iloc[0].equals(g)
    assert out.geometry_area_m2.iloc[0]==pytest.approx(40000)
    assert box(*out.total_bounds).area>40000

def test_cache_refuses_corrupted_output_or_changed_inputs(tmp_path):
    p=tmp_path/'output.txt';p.write_text('first');cache=StageCache(tmp_path,tmp_path/'cache')
    key=fingerprint({'source':'snapshot-A'});cache.save('stage',key,[p],{})
    assert cache.load('stage',key)
    assert cache.load('stage',fingerprint({'source':'snapshot-B'})) is None
    p.write_text('tampered');assert cache.load('stage',key) is None
