"""Twelve core experiments per registered city, without rebuilding graph topology."""
import argparse,json,shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import geopandas as gpd
import numpy as np
import pandas as pd
import yaml
from park_harmonizer.common import file_inventory,sha256
from park_harmonizer.runtime import Benchmark,StageCache,fingerprint
from park_equity.experiments import run_experiments
from park_equity.validation import validate_outputs,independent_queries
from .components import characterize
from .routing import distances
from .comparison import compare,contributors

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',default='config/park_size.yaml');p.add_argument('--force',action='store_true');p.add_argument('--run-label',default='run');args=p.parse_args(argv)
    root=Path(__file__).resolve().parents[2];extra=yaml.safe_load((root/args.config).read_text());cfg=yaml.safe_load((root/extra['base_config']).read_text());cfg.update(extra)
    registry=yaml.safe_load((root/cfg['study_registry']).read_text());out=root/cfg['output_dir'];report=root/cfg['report_dir'];out.mkdir(parents=True,exist_ok=True);report.mkdir(parents=True,exist_ok=True)
    a=root/cfg['phase1a_dir'];b=root/cfg['phase1b_dir'];c=root/cfg['phase1c_dir'];accepted=root/'data/harmonized/phase1de'
    preserved=[q for folder in [accepted,root/'reports/phase1de',root/'dashboard/data/phase1de'] for q in folder.rglob('*') if q.is_file()]
    preserved_inventory=file_inventory(preserved,root);clock=Benchmark();cache=StageCache(root,root/cfg['cache_dir']);records={};inputs={}
    code=file_inventory(list((root/'src/park_size').glob('*.py'))+list((root/'src/park_equity').glob('*.py'))+[root/args.config,root/extra['base_config'],root/'requirements.lock',root/'src/park_analysis/characterization.py',root/'src/park_analysis/accessibility.py'],root)
    def stage(name,paths,action):
        inv=file_inventory(paths,root);inputs.update(inv);key=fingerprint({'inputs':inv,'code':code,'config':cfg,'registry':registry})
        with clock.stage(name) as timing:
            record=None if args.force else cache.load(name,key);timing['cache_hit']=record is not None
            if record is None:
                files,meta=action();record=cache.save(name,key,files,meta)
            records[name]=record;print(name,'cached' if timing['cache_hit'] else 'built',record['metadata'],flush=True)
    none=out/'none';ha1=out/'ha1';none.mkdir(exist_ok=True);ha1.mkdir(exist_ok=True)
    def reuse():
        files=[]
        for source in accepted.glob('*'):
            if source.is_file():shutil.copy2(source,ha1/source.name);files.append(ha1/source.name)
        return files,{'basis':'exact accepted one-hectare analytical outputs copied; originals unchanged'}
    stage('accepted_ha1',list(accepted.glob('*')),reuse)
    index=gpd.read_parquet(a/'global/vegetation_observations.parquet')
    raster_paths=[root/q for col in ['height_path','labels_path','flags_path'] for q in index[col]]
    stage('all_components',[c/'eligible_destinations.parquet',b/'park_characterization.parquet',accepted/'destination_cooling.parquet',a/'global/vegetation_observations.parquet']+raster_paths,lambda:characterize(root,a,b,c,accepted,none,cfg))
    stage('all_distances',[none/'destination_cooling.parquet']+[c/(n+'.parquet') for n in ['walking_edges','entrances','population_origins','network_node_accessibility']],lambda:distances(c,none,clock))
    stage('all_equity',[none/'grid_distances.parquet',c/'population_accessibility.parquet',a/'global/population_grids.parquet',a/'global/study_areas.parquet'],lambda:run_experiments(a,c,none,cfg,registry,clock))
    stage('size_comparison',[folder/(n+'.parquet') for folder in [none,ha1] for n in ['group_coverage','grid_scenarios','population_grids']],lambda:compare(out,cfg))
    stage('focus_contributors',[out/'size_changed_grids.parquet',none/'destination_cooling.parquet',none/'population_grids.parquet',a/'global/study_areas.parquet']+[c/(n+'.parquet') for n in ['walking_edges','entrances','population_origins']],lambda:contributors(a,c,out,cfg,clock))
    with clock.stage('validation'):
        validations={area['area_id']:validate_outputs(c,out/area['area_id'],cfg,registry) for area in cfg['minimum_areas']}
        # The inherited framework's two A-parity checks target one-hectare fields.
        # For all sizes the combined A field has its own accepted cache; tagged-only
        # A is newly computed and is checked through roots, ordering and reference queries.
        old=gpd.read_parquet(c/'population_origins.parquet').rename(columns={'extraction_city_id':'city_id'}).set_index(['city_id','grid_id'])
        d=pd.read_parquet(none/'grid_distances.parquet');v=validations['none']
        v['checks']=[q for q in v['checks'] if not q['name'].startswith('A_distances_reused_exactly:')]
        baseline=d[(d['case']=='A')&(d.entrance_scenario=='tagged_and_inferred')].set_index(['city_id','grid_id'])
        v['checks'].append({'name':'A_all_sizes_exact_accepted_cache_parity','passed':bool(np.array_equal(baseline.distance_m,old.loc[baseline.index,'all_sizes_distance_m'],equal_nan=True))})
        delta=pd.read_parquet(out/'size_differences.parquet');changes=pd.read_parquet(out/'size_changed_grids.parquet')
        extra_checks=[{'name':'no_size_relaxation_losses','passed':bool((delta.additional_covered_count>=-1e-6).all())},
          {'name':'denominators_identical_between_area_conditions','passed':bool(np.array_equal(delta.denominator_none,delta.denominator_ha1))},
          {'name':'nearest_distances_never_increase_without_area_minimum','passed':bool((changes.distance_m_none.fillna(np.inf)<=changes.distance_m_ha1.fillna(np.inf)+1e-8).all())},
          {'name':'size_gain_allocation_bounds_contain_counts','passed':bool(((delta.additional_covered_count>=delta.size_gain_allocation_count_lower-1e-6)&(delta.additional_covered_count<=delta.size_gain_allocation_count_upper+1e-6)).all())}]
        comp=gpd.read_parquet(none/'destination_cooling.parquet').set_index('destination_id');oldcomp=gpd.read_parquet(ha1/'destination_cooling.parquet').set_index('destination_id')
        extra_checks.append({'name':'shared_components_retain_identical_statistics','passed':bool(np.array_equal(comp.loc[oldcomp.index,['high_coverage_lower','high_coverage_upper']],oldcomp[['high_coverage_lower','high_coverage_upper']]))})
        scenarios=pd.read_parquet(out/'grid_scenarios.parquet');core=scenarios[scenarios.core_matrix]
        extra_checks.append({'name':'twelve_core_scenarios_per_grid_and_entrance','passed':bool(core.groupby(['city_id','grid_id','entrance_scenario']).size().eq(12).all())})
        focus=pd.read_parquet(out/'focus_contributions.parquet')
        expected=delta[(delta.city_id==cfg['focus_city_id'])&(delta.allocation=='area_uniform')&(delta.imputation=='include_all')]
        for row in expected.itertuples():
            contribution=focus[(focus.speed_id==row.speed_id)&(focus['case']==row.case)&(focus.entrance_scenario==row.entrance_scenario)&(focus.group_id==row.group_id)]
            extra_checks.append({'name':'focus_nearest_credits_partition:'+':'.join([row.speed_id,row.case,row.entrance_scenario,row.group_id]),'passed':bool(abs(contribution.nearest_destination_credit_count.sum()-row.additional_covered_count)<1e-6)})
        extra_checks.append({'name':'focus_sole_and_credit_counts_no_larger_than_overlap','passed':bool(((focus.sole_small_destination_count<=focus.overlapping_newly_served_count+1e-6)&(focus.nearest_destination_credit_count<=focus.overlapping_newly_served_count+1e-6)).all())})
        source_dest=gpd.read_parquet(c/'eligible_destinations.parquet')
        extra_checks.append({'name':'one_hectare_threshold_exact_component_area','passed':bool(np.array_equal(source_dest.primary_eligible,source_dest.area_m2>=10000))})
        refs=independent_queries(c,none)
        for result in validations.values():
            result['passed_count']=sum(q['passed'] for q in result['checks']);result['failed_count']=len(result['checks'])-result['passed_count']
        checks=[q for result in validations.values() for q in result['checks']]+extra_checks
        validation={'passed_count':sum(q['passed'] for q in checks),'failed_count':sum(not q['passed'] for q in checks),'area_conditions':validations,'cross_area_checks':extra_checks}
        (report/'validation.json').write_text(json.dumps(validation,indent=2)+'\n');(report/'route_validation.json').write_text(json.dumps(refs,indent=2)+'\n')
        if validation['failed_count'] or refs['failed_count']:raise RuntimeError('Validation failed')
    from .export import export_bundle
    stage('dashboard_export',list(out.glob('*.parquet'))+[none/'population_grids.parquet',none/'destination_cooling.parquet',a/'global/parks.parquet',a/'global/study_areas.parquet',root/'config/release_provenance.json'],lambda:export_bundle(root,a,c,out,cfg,registry))
    with clock.stage('preserved_results_verification'):
        if any(sha256(root/path)!=value['sha256'] for path,value in preserved_inventory.items()):raise RuntimeError('Accepted result changed')
    bench=clock.result();bench.update({'graph_rebuilt':False,'raw_pbf_read':False,'origins_resnapped':False,'new_geospatial_download_bytes':0,
      'local_output_bytes':sum(q.stat().st_size for q in out.rglob('*') if q.is_file()),'portable_bundle_bytes':sum(q.stat().st_size for q in (root/cfg['dashboard_dir']).rglob('*') if q.is_file())})
    (report/f'benchmark_{args.run_label}.json').write_text(json.dumps(bench,indent=2)+'\n')
    manifest={'config':cfg,'city_registry':registry,'inputs':inputs,'code':code,'stages':records,'preserved_outputs':preserved_inventory,'preservation_checks_passed':True,'graph_rebuilt':False,'new_geospatial_downloads':False}
    (report/f'manifest_{args.run_label}.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('Finished',args.run_label,round(bench['total_wall_seconds'],3),'seconds; checks',validation['passed_count'],'reference routes',refs['passed_count'],flush=True)
if __name__=='__main__':main()
