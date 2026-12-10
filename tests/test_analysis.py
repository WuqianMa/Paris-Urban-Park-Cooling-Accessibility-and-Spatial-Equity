"""Boundary conditions, uncertainty accounting and pedestrian routing invariants."""
import json
import math
from pathlib import Path
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString, Point, Polygon, box
import yaml
from park_harmonizer.common import frame
from park_harmonizer.runtime import Benchmark
from park_analysis.characterization import category, interval_categories, fractional_pixel_weights, summarize_park
from park_analysis.walking import way_profile, access_allowed, build_network
from park_analysis.accessibility import destinations, identify_entrances, route_field, reverse_adjacency, distance_from_position, allocate_population, ObstacleChecker

ROOT=Path(__file__).resolve().parents[1]
CFG=yaml.safe_load((ROOT/'config/phase1bc.yaml').read_text())
NET=CFG['network'];ACCESS=CFG['accessibility']

@pytest.mark.parametrize('value,result',[(math.nextafter(.25,0),'Low'),(.25,'Moderate'),(.5,'Moderate'),(math.nextafter(.5,1),'High')])
def test_accepted_threshold_endpoints(value,result):assert category(value)==result

@pytest.mark.parametrize('lo,hi,expected',[(0,.25,['Low','Moderate']),(.25,.5,['Moderate']),(.5,.8,['Moderate','High']),(.51,1,['High']),(0,1,['Low','Moderate','High'])])
def test_whole_interval_controls_robust_classification(lo,hi,expected):assert interval_categories(lo,hi)==expected

def test_fractional_area_preserves_slivers_holes_and_multipart():
    geom=Polygon([(0,0),(.3,0),(2,2),(0,2)],holes=[[(.05,.8),(.1,.8),(.1,.9),(.05,.9)]])
    weights=fractional_pixel_weights(geom,from_origin(0,2,1,1),(2,2))
    assert weights.sum()==pytest.approx(geom.area,abs=1e-12)
    assert ((weights>=0)&(weights<=1)).all()

def raster_fixture(tmp_path):
    profile=dict(driver='GTiff',width=4,height=1,count=1,crs='EPSG:2154',transform=from_origin(0,1,1,1))
    for kind,values,dtype in [('height',[10,4,np.nan,np.nan],'float32'),('flags',[0,0,8,2],'uint16'),('labels',[1,2,0,0],'uint8')]:
        with rasterio.open(tmp_path/(kind+'.tif'),'w',dtype=dtype,**profile) as d:d.write(np.array([values],dtype=dtype),1)
    return frame([{'height_path':'height.tif','flags_path':'flags.tif','labels_path':'labels.tif','geometry':box(0,0,4,1)}],2154)

def test_zero_nodata_positive_height_and_exploratory_assumption_remain_separate(tmp_path):
    index=raster_fixture(tmp_path);stats=summarize_park(box(0,0,4,1),index,tmp_path)
    for key in ['confirmed_high_area_m2','confirmed_non_high_area_m2','valid_zero_background_area_m2','source_nodata_area_m2']:assert stats[key]==1
    assert stats['unknown_observation_area_m2']==1 and stats['unknown_high_status_area_m2']==2
    assert stats['high_coverage_lower']==.25 and stats['high_coverage_upper']==.75
    assert stats['definitive_category'] is None and stats['exploratory_category']=='Moderate'
    assert stats['exploratory_scenario_label'].startswith('UNVALIDATED')

def test_uncovered_area_is_unknown_even_in_exploratory_nodata_scenario(tmp_path):
    stats=summarize_park(box(0,0,5,1),raster_fixture(tmp_path),tmp_path)
    assert stats['outside_prepared_raster_area_m2']==1
    assert stats['high_coverage_upper']==.8 and stats['exploratory_high_coverage_upper']==.4

def test_specific_foot_access_overrides_generic_access():
    assert way_profile({'highway':'path','access':'private','foot':'yes'},NET)[:2]==(True,True)
    assert way_profile({'highway':'path','access':'yes','foot':'no'},NET)[:2]==(False,False)

def test_vehicle_oneway_does_not_prohibit_walking_reverse():
    assert way_profile({'highway':'residential','oneway':'yes'},NET)[:2]==(True,True)
    assert way_profile({'highway':'footway','oneway:foot':'yes'},NET)[:2]==(True,False)
    assert way_profile({'highway':'footway','oneway:foot':'-1'},NET)[:2]==(False,True)

def test_restrictions_and_unresolved_conditions_are_not_silently_allowed():
    for tags in [{'highway':'motorway'},{'highway':'cycleway'},{'highway':'path','foot':'use_sidepath'},{'highway':'path','foot:conditional':'yes @ (Mo-Fr)'}]:
        assert way_profile(tags,NET)[:2]==(False,False)
    assert not access_allowed({'barrier':'gate','locked':'yes'},NET,node=True)[0]
    assert access_allowed({'barrier':'kerb'},NET,node=True)[0]

def test_conditional_direction_and_private_direction_are_conservative():
    assert way_profile({'highway':'path','oneway:foot:conditional':'yes @ (Mo-Fr)'},NET)[:2]==(False,False)
    assert way_profile({'highway':'path','foot:forward':'private'},NET)[:2]==(False,True)

def test_both_foot_restriction_relation_encodings_are_detected(tmp_path):
    from park_analysis.osm_source import Extract
    path=tmp_path/'relations.osm'
    path.write_text('<osm version="0.6"><relation id="1"><tag k="type" v="restriction:foot"/><tag k="restriction" v="no_entry"/></relation><relation id="2"><tag k="type" v="restriction"/><tag k="restriction:foot:conditional" v="no_entry @ (Mo-Fr)"/></relation></osm>')
    handler=Extract(box(600000,6800000,700000,6900000),'EPSG:2154');handler.apply_file(str(path))
    assert {r['osm_relation_id'] for r in handler.restrictions}=={1,2}

def simple_edges(forward=True,backward=True):
    return frame([{'edge_id':'e','u':1,'v':2,'forward':forward,'backward':backward,'length_m':100.,
      'layer':'0','bridge':False,'tunnel':False,'component_id':0,'geometry':LineString([(0,0),(100,0)])}],2154)

@pytest.mark.parametrize('backward',[True,False])
def test_origin_and_destination_on_same_edge_use_direct_partial_length(backward):
    edges=simple_edges(backward=backward)
    entries=pd.DataFrame([{'network_node_id':None,'edge_id':'e','edge_fraction':.8,'terminal_connector_m':0.}])
    field=route_field(edges,entries,reverse_adjacency(edges))
    assert distance_from_position(edges.iloc[0],.2,field)[0]==pytest.approx(60)
    assert math.isfinite(distance_from_position(edges.iloc[0],.9,field)[0])==backward

def test_disconnected_components_have_no_invented_route():
    edges=simple_edges();entries=pd.DataFrame([{'network_node_id':99,'edge_id':None,'edge_fraction':None,'terminal_connector_m':0.}])
    field=route_field(edges,entries,reverse_adjacency(edges))
    assert math.isinf(distance_from_position(edges.iloc[0],.5,field)[0])

def test_disconnected_small_park_parts_are_not_summed_for_one_hectare_threshold():
    parts=frame([{'park_id':'p','opening_status':'open','fee_status':'free','geometry':box(0,0,80,80)},
                 {'park_id':'p','opening_status':'open','fee_status':'free','geometry':box(100,0,180,80)}],2154)
    parks=pd.DataFrame([{'park_id':'p','names_json':'["Park"]'}]);dest=destinations(parts,parks,ACCESS)
    assert len(dest)==2 and not dest.primary_eligible.any()

def test_population_boundary_allocation_preserves_source_fields_and_imputation():
    pop=frame([{'grid_id':'g','population':100.5,'households':40.5,'poor_households':5.5,'income_level_sum':5000.,
      'age_0_3':10.,'age_unknown':90.5,'imputed_200m':True,'imputed_1km':False,'src__original':123,'geometry':box(0,0,2,1)}],2154)
    west=allocate_population(pop,box(0,0,1,1),'X',ACCESS['population_allocation'])
    east=allocate_population(pop,box(1,0,2,1),'Y',ACCESS['population_allocation'])
    assert west.allocated_population.iloc[0]+east.allocated_population.iloc[0]==100.5
    assert west.population.iloc[0]==100.5 and west.allocated_households.iloc[0]==20.25
    assert west.imputed_200m.iloc[0] and west.src__original.iloc[0]==123
    assert pop.geometry.area.iloc[0]==2

def test_tagged_and_geometrically_inferred_entrances_are_separate():
    edges=simple_edges();edges.geometry=[LineString([(-5,5),(15,5)])];edges['length_m']=20.
    nodes=frame([{'node_id':1,'geometry':Point(-5,5)},{'node_id':2,'geometry':Point(15,5)}],2154)
    tagged=frame([{'osm_node_id':3,'tags_json':'{"barrier":"gate"}','geometry':Point(0,5)}],2154)
    dest=frame([{'destination_id':'d','park_id':'p','primary_eligible':True,'geometry':box(0,0,10,10)}],2154)
    class Clear:
        def clear(self,line):return True
    result,_=identify_entrances(dest,edges,nodes,tagged,NET,Clear())
    assert set(result.evidence)=={'observed_osm_gate_tag','inferred_path_boundary_crossing'}
    assert result[result.evidence=='observed_osm_gate_tag'].osm_node_id.iloc[0]==3

def test_origin_connector_cannot_cross_unmarked_fence():
    ways=frame([{'tags_json':'{"barrier":"fence"}','geometry':LineString([(0,-2),(0,2)])}],2154)
    nodes=gpd.GeoDataFrame({'osm_node_id':[],'tags_json':[]},geometry=gpd.GeoSeries([],crs=2154),crs=2154)
    checker=ObstacleChecker(ways,nodes,NET)
    assert not checker.clear(LineString([(-1,0),(1,0)]))
    nodes=frame([{'osm_node_id':1,'tags_json':'{"barrier":"gate"}','geometry':Point(0,0)}],2154)
    assert ObstacleChecker(ways,nodes,NET).clear(LineString([(-1,0),(1,0)]))

def test_grade_separated_geometric_crossing_does_not_create_junction(tmp_path):
    ways=frame([{'osm_way_id':1,'node_ids_json':'[1,2]','tags_json':'{"highway":"footway"}','geometry':LineString([(-1,0),(1,0)])},
      {'osm_way_id':2,'node_ids_json':'[3,4]','tags_json':'{"highway":"footway","bridge":"yes"}','geometry':LineString([(0,-1),(0,1)])}],2154)
    ways.to_parquet(tmp_path/'source_ways.parquet')
    nodes=gpd.GeoDataFrame({'osm_node_id':[],'tags_json':[]},geometry=gpd.GeoSeries([],crs=2154),crs=2154)
    nodes.to_parquet(tmp_path/'source_tagged_nodes.parquet');(tmp_path/'source_foot_restrictions.json').write_text('[]')
    _,metadata=build_network(tmp_path,NET,Benchmark());assert metadata['weak_components']==2
