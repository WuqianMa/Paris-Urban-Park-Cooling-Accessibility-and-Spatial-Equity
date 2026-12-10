"""Add all smaller open/free components without changing accepted statistics."""
import geopandas as gpd
from park_harmonizer.common import geometry_key
from park_analysis.characterization import summarize_park

def characterize(root,a,b,c,accepted,out,cfg):
    dest=gpd.read_parquet(c/'eligible_destinations.parquet')
    prior=gpd.read_parquet(accepted/'destination_cooling.parquet').set_index('destination_id')
    parents=gpd.read_parquet(b/'park_characterization.parquet').set_index('park_id')
    index=gpd.read_parquet(a/'global/vegetation_observations.parquet')
    rows=[];reused_parent=0;computed=0
    for n,r in enumerate(dest.itertuples()):
        if r.destination_id in prior.index:
            row=prior.loc[r.destination_id].to_dict();row['destination_id']=r.destination_id
        else:
            p=parents.loc[r.park_id];same=r.geometry.equals(p.geometry)
            if same:
                stats={k:v for k,v in p.items() if k not in {'park_id','names_json','opening_status','fee_status','geometry'}};reused_parent+=1
            else:stats=summarize_park(r.geometry,index,root,cfg['height_threshold_m']);computed+=1
            row={'destination_id':r.destination_id,'park_id':r.park_id,'names_json':r.names_json,
              'accessible_area_m2':r.area_m2,'geometry_role':'exact_public_accessible_routing_component',
              'routing_geometry_sha256':geometry_key(r.geometry),'parent_geometry_identical':same,
              'characterization_basis':'reused_identical_parent_geometry' if same else 'recomputed_exact_component_pixel_intersections',
              'parent_high_lower_for_audit_only':p.high_coverage_lower,'parent_high_upper_for_audit_only':p.high_coverage_upper,
              **stats,'case_A':True,'case_B':bool(stats['high_coverage_lower']>.5),'case_C':bool(stats['high_coverage_upper']>.5),
              'case_X':bool(stats['exploratory_high_coverage_upper']>.5),'in_preparation_extent':r.in_preparation_extent,
              'entrance_count':r.entrance_count,'geometry':r.geometry}
        row.update({'minimum_1ha_eligible':bool(r.primary_eligible),'observed_tagged_entrance_count':r.observed_tagged_entrance_count})
        rows.append(row)
        if n%200==0:print('Components',n+1,'/',len(dest),flush=True)
    result=gpd.GeoDataFrame(rows,crs=dest.crs);path=out/'destination_cooling.parquet';result.to_parquet(path,index=False)
    return [path],{'components':len(result),'accepted_component_statistics_reused':len(prior),
      'new_identical_parent_statistics_reused':reused_parent,'new_exact_component_intersections':computed,
      'target_counts':{k:int(result['case_'+k].sum()) for k in 'ABCX'}}
