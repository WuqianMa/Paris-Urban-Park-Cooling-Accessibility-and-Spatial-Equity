"""Characterize the exact accessible component used by each routing destination."""
import geopandas as gpd
from park_harmonizer.common import geometry_key
from park_analysis.characterization import summarize_park

def characterize_components(root,phase1a,phase1b,phase1c,out,cfg):
    dest=gpd.read_parquet(phase1c/'eligible_destinations.parquet')
    dest=dest[dest.primary_eligible].copy()
    parent=gpd.read_parquet(phase1b/'park_characterization.parquet').set_index('park_id')
    index=gpd.read_parquet(phase1a/'global/vegetation_observations.parquet')
    rows=[];reused=0
    exclude={'park_id','names_json','opening_status','fee_status','geometry'}
    for r in dest.itertuples():
        whole=parent.loc[r.park_id]
        same=r.geometry.equals(whole.geometry)
        if same:
            stats={k:v for k,v in whole.items() if k not in exclude};reused+=1
        else:stats=summarize_park(r.geometry,index,root,cfg['height_threshold_m'])
        if abs(stats['total_park_area_m2']-r.area_m2)>.001:raise ValueError('Cooling denominator differs from accessible destination')
        rows.append({'destination_id':r.destination_id,'park_id':r.park_id,'names_json':r.names_json,
          'accessible_area_m2':r.area_m2,'geometry_role':'same_public_accessible_component_as_phase1c_routing',
          'routing_geometry_sha256':geometry_key(r.geometry),'parent_geometry_identical':same,
          'characterization_basis':'reused_identical_parent_geometry' if same else 'recomputed_exact_component_pixel_intersections',
          'parent_high_lower_for_audit_only':whole.high_coverage_lower,'parent_high_upper_for_audit_only':whole.high_coverage_upper,
          **stats,'case_A':True,'case_B':bool(stats['high_coverage_lower']>cfg['high_coverage_threshold']),
          'case_C':bool(stats['high_coverage_upper']>cfg['high_coverage_threshold']),
          'case_X':bool(stats['exploratory_high_coverage_upper']>cfg['high_coverage_threshold']),
          'in_preparation_extent':r.in_preparation_extent,'entrance_count':r.entrance_count,'geometry':r.geometry})
    result=gpd.GeoDataFrame(rows,crs=dest.crs);out.mkdir(parents=True,exist_ok=True)
    path=out/'destination_cooling.parquet';result.to_parquet(path,index=False)
    return [path],{'eligible_components':len(result),'identical_parent_statistics_reused':reused,
      'accessible_components_recomputed':len(result)-reused,
      'target_counts':{case:int(result['case_'+case].sum()) for case in 'ABCX'},
      'graph_rebuilt':False}
