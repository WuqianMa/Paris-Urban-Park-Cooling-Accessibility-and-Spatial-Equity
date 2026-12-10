"""Synthetic analytic fixtures; none are used as real geospatial observations."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import yaml
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box
from park_harmonizer.common import frame
from park_harmonizer.runtime import Benchmark
from park_equity.experiments import allocation_bounds,experiment_rows,imputation_mask,rate,run_experiments
from park_equity.components import characterize_components
from park_analysis.characterization import summarize_park

CFG=yaml.safe_load((Path(__file__).resolve().parents[1]/'config/phase1de.yaml').read_text())

def test_boundary_allocation_bounds_are_sharp_and_include_uniform_model():
    counts=np.array([10.,10.,5.,15.]);inside=np.array([True,True,False,False]);served=np.array([True,False,True,False])
    bounds=allocation_bounds(counts,inside,served)
    assert bounds['count_lower']==10 and bounds['count_upper']==15
    assert bounds['rate_lower']==pytest.approx(10/35) and bounds['rate_upper']==pytest.approx(15/25)
    observed=[]
    for x,y in product([0,.25,.5,.75,1],repeat=2):
        weight=counts*np.array([1,1,x,y]);value=weight[served].sum()/weight.sum();observed.append(value)
        assert bounds['rate_lower']<=value<=bounds['rate_upper']
    assert min(observed)==bounds['rate_lower'] and max(observed)==bounds['rate_upper']

def test_joint_semantic_and_allocation_bounds_do_not_confuse_denominators():
    b=allocation_bounds([20,30,10,40],[True,True,False,False],[True,False,False,False],[True,True,False,True])
    assert b['count_lower']==20 and b['count_upper']==90
    assert b['rate_lower']==pytest.approx(20/100) and b['rate_upper']==1
    with pytest.raises(ValueError):allocation_bounds([1],[True],[True],[False])

def test_zero_group_denominator_is_undefined_not_zero_percent():
    assert rate(0,0) is None
    assert allocation_bounds([0],[False],[False])['rate_lower'] is None
    # Conditional on positive city population, all allocation choices are served.
    b=allocation_bounds([10],[False],[True]);assert b['count_lower']==0 and b['rate_lower']==b['rate_upper']==1

def test_accessible_component_never_inherits_different_whole_park_fraction(tmp_path):
    a=tmp_path/'a';b=tmp_path/'b';c=tmp_path/'c';out=tmp_path/'out'
    (a/'global').mkdir(parents=True);b.mkdir();c.mkdir()
    # Four synthetic 100 m pixels: a 4 ha parent has 25% high vegetation,
    # while its source-open/free 1 ha component has 100%. No real data used.
    transform=from_origin(0,100,100,100)
    for kind,values,dtype in [('height',[12,4,4,4],'float32'),('flags',[0,0,0,0],'uint16'),('labels',[1,1,1,1],'uint8')]:
        with rasterio.open(tmp_path/(kind+'.tif'),'w',driver='GTiff',width=4,height=1,count=1,crs='EPSG:2154',transform=transform,dtype=dtype) as d:
            d.write(np.array([values],dtype=dtype),1)
    whole=box(0,0,400,100);public=box(0,0,100,100)
    index=frame([{'height_path':'height.tif','flags_path':'flags.tif','labels_path':'labels.tif','geometry':whole}],2154)
    index.to_parquet(a/'global/vegetation_observations.parquet')
    parent=summarize_park(whole,index,tmp_path)
    frame([{'park_id':'p','names_json':'["Synthetic"]','opening_status':'mixed','fee_status':'mixed','geometry':whole,**parent}],2154).to_parquet(b/'park_characterization.parquet')
    frame([{'destination_id':'public','park_id':'p','names_json':'["Synthetic"]','area_m2':10000.,'primary_eligible':True,
      'in_preparation_extent':True,'entrance_count':1,'geometry':public}],2154).to_parquet(c/'eligible_destinations.parquet')
    characterize_components(tmp_path,a,b,c,out,CFG)
    result=gpd.read_parquet(out/'destination_cooling.parquet').iloc[0]
    assert result.parent_high_lower_for_audit_only==.25 and result.high_coverage_lower==1
    assert result.case_B and not result.parent_geometry_identical and result.total_park_area_m2==10000

def test_imputation_flags_stay_distinct_and_unknown_is_not_observed():
    cells=pd.DataFrame({'imputed_200m':pd.Series([False,True,False,None],dtype='boolean'),
      'imputed_1km':pd.Series([False,False,True,False],dtype='boolean')})
    assert imputation_mask(cells,'include_all').tolist()==[True]*4
    assert imputation_mask(cells,'exclude_200m_imputed').tolist()==[True,False,True,False]
    assert imputation_mask(cells,'exclude_either_imputed').tolist()==[True,False,False,False]
    assert pd.isna(cells.imputed_200m.iloc[3])

def test_speeds_have_identical_distances_and_exact_strict_cutoffs():
    distances=[];cells=[]
    for i,d in enumerate([599.999,600.,799.999,800.]):
        cells.append({'city_id':'X','grid_id':str(i),'imputed_200m':False,'imputed_1km':False,'cell_fraction_in_city':1.,
          'centroid_allocation_factor':1.,'whole_cell_in_city':True,'population':10.,'households':4.,'poor_households':1.})
        for case in 'ABCX':distances.append({'city_id':'X','grid_id':str(i),'case':case,'entrance_scenario':'tagged_and_inferred',
          'distance_m':d,'origin_attachment_status':'attached_with_model_connector'})
    r=experiment_rows(pd.DataFrame(distances),pd.DataFrame(cells),CFG)
    slow=r[(r.speed_id=='s3p6')&(r['case']=='A')].set_index('grid_id');fast=r[(r.speed_id=='s4p8')&(r['case']=='A')].set_index('grid_id')
    assert slow.served.tolist()==[True,False,False,False]
    assert fast.served.tolist()==[True,True,True,False]
    np.testing.assert_array_equal(slow.distance_m,fast.distance_m)
    np.testing.assert_allclose(slow.travel_time_min,fast.travel_time_min*4/3)
    assert len(r[r.core_matrix])==24

def test_complete_equity_pipeline_uses_group_specific_denominators(tmp_path):
    a=tmp_path/'a';c=tmp_path/'c';out=tmp_path/'out';(a/'global').mkdir(parents=True);c.mkdir();out.mkdir()
    pop=frame([{'grid_id':'g1','population':100.,'households':20.,'poor_households':10.,'imputed_200m':False,'imputed_1km':False,
      'geometry':box(0,0,1,1)},{'grid_id':'g2','population':300.,'households':40.,'poor_households':0.,'imputed_200m':True,'imputed_1km':False,'geometry':box(1,0,2,1)}],2154)
    pop.to_parquet(a/'global/population_grids.parquet')
    frame([{'authority_code':'X','admin_level':'municipality','geometry':box(0,0,2,1)}],2154).to_parquet(a/'global/study_areas.parquet')
    local=pop.copy();local['extraction_city_id']='X';local['cell_fraction_in_city']=1.;local['origin_attachment_status']='attached_with_model_connector'
    local.to_parquet(c/'population_accessibility.parquet')
    rows=[]
    for gid,values in [('g1',{'A':500.,'B':700.,'C':500.,'X':700.}),('g2',{'A':700.,'B':900.,'C':800.,'X':900.})]:
        for case,d in values.items():rows.append({'city_id':'X','grid_id':gid,'case':case,'entrance_scenario':'tagged_and_inferred',
          'distance_m':d,'distance_context_valid':True,'origin_attachment_status':'attached_with_model_connector'})
    pd.DataFrame(rows).to_parquet(out/'grid_distances.parquet')
    cfg=deepcopy(CFG);cfg['entrance_scenarios']=['tagged_and_inferred'];cfg['groups']=[g for g in cfg['groups'] if g['group_id'] in ['population','households','poor_households']]
    run_experiments(a,c,out,cfg,{'cities':[{'insee':'X','name':'Example'}]},Benchmark())
    g=pd.read_parquet(out/'group_coverage.parquet')
    base=g[(g.speed_id=='s3p6')&(g['case']=='A')&(g.imputation=='include_all')&(g.allocation=='area_uniform')].set_index('group_id')
    assert base.loc['population','coverage_rate']==.25
    assert base.loc['households','coverage_rate']==pytest.approx(1/3)
    assert base.loc['poor_households','coverage_rate']==1
    excluded=g[(g.speed_id=='s3p6')&(g['case']=='A')&(g.imputation=='exclude_200m_imputed')&(g.allocation=='area_uniform')].set_index('group_id')
    assert excluded.loc['population','coverage_rate']==1 and excluded.loc['population','denominator']==100
    changes=pd.read_parquet(out/'speed_differences.parquet')
    change=changes[(changes['case']=='A')&(changes.group_id=='population')&(changes.imputation=='include_all')&(changes.allocation=='area_uniform')].iloc[0]
    assert change.covered_count_difference==300 and change.coverage_pp_difference==75
    effects=pd.read_parquet(out/'cooling_effects.parquet')
    loss=effects[(effects.speed_id=='s3p6')&(effects.group_id=='poor_households')&(effects.imputation=='include_all')&(effects.allocation=='area_uniform')].iloc[0]
    assert loss.definite_loss_count==0 and loss.potential_loss_count==10 and loss.vegetation_sensitive_count==10
    assert pop.population.tolist()==[100,300]
