"""Synthetic size-effect allocation fixture plus real cached-contribution invariants."""
from pathlib import Path
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box
from park_size.comparison import compare

def test_size_gain_uses_same_group_denominator_and_exact_gained_mask(tmp_path):
    groups=[]
    for aid,covered in [('ha1',100.),('none',150.)]:
        folder=tmp_path/aid;folder.mkdir()
        pd.DataFrame([dict(city_id='TEST',speed_id='s3p6',case='A',entrance_scenario='tagged_and_inferred',allocation='area_uniform',imputation='include_all',group_id='population',unit='persons',covered_count=covered,denominator=150.,coverage_rate=covered/150.)]).to_parquet(folder/'group_coverage.parquet')
        pd.DataFrame([dict(city_id='TEST',speed_id='s3p6',case='A',entrance_scenario='tagged_and_inferred',grid_id=g,served=(g=='inside' or aid=='none'),distance_m=400 if g=='inside' else 500 if aid=='none' else 900,entrance_id='e') for g in ['inside','boundary']]).to_parquet(folder/'grid_scenarios.parquet')
        gpd.GeoDataFrame([dict(city_id='TEST',grid_id='inside',population=100.,whole_cell_in_city=True,imputed_200m=False,imputed_1km=False,geometry=box(0,0,1,1)),dict(city_id='TEST',grid_id='boundary',population=200.,whole_cell_in_city=False,imputed_200m=True,imputed_1km=False,geometry=box(1,0,2,1))],crs=2154).to_parquet(folder/'population_grids.parquet')
    cfg={'minimum_areas':[{'area_id':'ha1','minimum_m2':10000},{'area_id':'none','minimum_m2':0}],'groups':[{'group_id':'population','field':'population'}]}
    compare(tmp_path,cfg);d=pd.read_parquet(tmp_path/'size_differences.parquet').iloc[0]
    assert d.additional_covered_count==50
    assert d.coverage_pp_difference==pytest.approx(100/3)
    assert d.size_gain_allocation_count_lower==0 and d.size_gain_allocation_count_upper==200
    assert d.denominator_none==d.denominator_ha1==150
    changed=pd.read_parquet(tmp_path/'size_changed_grids.parquet').set_index('grid_id')
    assert changed.loc['boundary','size_only_gain'] and not changed.loc['inside','size_only_gain']

def test_focus_contribution_credit_totals_match_actual_size_gains():
    root=Path(__file__).resolve().parents[1]/'data/harmonized/park_size'
    if not (root/'focus_contributions.parquet').exists():pytest.skip('Real cached outputs not installed')
    contributions=pd.read_parquet(root/'focus_contributions.parquet');delta=pd.read_parquet(root/'size_differences.parquet')
    code=contributions.city_id.unique().item()
    expected=delta[(delta.city_id==code)&(delta.allocation=='area_uniform')&(delta.imputation=='include_all')]
    for r in expected.itertuples():
        hit=contributions[(contributions.speed_id==r.speed_id)&(contributions['case']==r.case)&(contributions.group_id==r.group_id)&(contributions.entrance_scenario==r.entrance_scenario)]
        assert hit.nearest_destination_credit_count.sum()==pytest.approx(r.additional_covered_count,abs=1e-6)
        assert (hit.sole_small_destination_count<=hit.overlapping_newly_served_count+1e-6).all()

def test_newly_eligible_cooling_statistics_are_for_exact_accessible_geometry():
    root=Path(__file__).resolve().parents[1]/'data/harmonized/park_size'
    if not (root/'none/destination_cooling.parquet').exists():pytest.skip('Real cached outputs not installed')
    d=gpd.read_parquet(root/'none/destination_cooling.parquet');small=d[~d.minimum_1ha_eligible]
    assert len(small)>0 and (small.accessible_area_m2<10000).all()
    np.testing.assert_allclose(small.total_park_area_m2,small.geometry.area,atol=.001)
    assert (small.case_B==(small.high_coverage_lower>.5)).all()
    assert (small.case_C==(small.high_coverage_upper>.5)).all()
