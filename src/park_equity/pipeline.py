"""Phases 1D/1E; no graph construction, raw PBF reading, origin snapping or downloads."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import geopandas as gpd
import yaml
from park_harmonizer.common import file_inventory,sha256
from park_harmonizer.runtime import Benchmark,StageCache,fingerprint

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',default='config/phase1de.yaml')
    parser.add_argument('--modules',nargs='+',choices=['components','distances','equity','export','report'],default=['components','distances','equity','export','report'])
    parser.add_argument('--force',action='store_true');parser.add_argument('--run-label',default='run')
    args=parser.parse_args(argv);root=Path(__file__).resolve().parents[2]
    cfg=yaml.safe_load((root/args.config).read_text());registry=yaml.safe_load((root/cfg['study_registry']).read_text())
    out=root/cfg['output_dir'];report=root/cfg['report_dir'];out.mkdir(parents=True,exist_ok=True);report.mkdir(parents=True,exist_ok=True)
    a=root/cfg['phase1a_dir'];b=root/cfg['phase1b_dir'];c=root/cfg['phase1c_dir']
    clock=Benchmark();cache=StageCache(root,root/cfg['cache_dir']);inputs={};records={}
    def stage(name,paths,code,action):
        inventory=file_inventory(list(dict.fromkeys(paths)),root);inputs.update(inventory)
        sources=[root/'src/park_equity'/p for p in code]
        sources += [root/'src/park_analysis/characterization.py',root/'src/park_analysis/accessibility.py']
        key=fingerprint({'inputs':inventory,'code':file_inventory(sources,root),'settings':cfg,'registry':registry})
        with clock.stage(name) as timing:
            saved=None if args.force else cache.load('de_'+name,key);timing['cache_hit']=saved is not None
            if saved is None:
                files,meta=action();saved=cache.save('de_'+name,key,files,meta)
            records[name]=saved;timing['output_bytes']=sum(x['bytes'] for x in saved['outputs'])
            print(name,'cached' if timing['cache_hit'] else 'built',saved['metadata'],flush=True)
    if 'components' in args.modules:
        from .components import characterize_components
        index=gpd.read_parquet(a/'global/vegetation_observations.parquet')
        paths=[c/'eligible_destinations.parquet',b/'park_characterization.parquet',a/'global/vegetation_observations.parquet']
        paths += [root/p for col in ['height_path','labels_path','flags_path'] for p in index[col]]
        stage('components',paths,['components.py'],lambda:characterize_components(root,a,b,c,out,cfg))
    if 'distances' in args.modules:
        from .routing import compute_distances
        stage('distances',[out/'destination_cooling.parquet']+[c/(name+'.parquet') for name in ['walking_edges','entrances','population_origins','network_node_accessibility']],['routing.py'],lambda:compute_distances(c,out,clock))
    if 'equity' in args.modules:
        from .experiments import run_experiments
        stage('equity',[out/'grid_distances.parquet',c/'population_accessibility.parquet',a/'global/population_grids.parquet',a/'global/study_areas.parquet'],['experiments.py'],lambda:run_experiments(a,c,out,cfg,registry,clock))
    if 'export' in args.modules:
        from .export import export_dashboard
        stage('export',list(out.glob('*.parquet'))+[a/'global/study_areas.parquet',a/'global/parks.parquet',c/'population_accessibility.parquet'],['export.py'],lambda:export_dashboard(root,a,c,out,cfg,registry))
    if 'report' in args.modules:
        from .reporting import validate_and_plot
        with clock.stage('validation_and_maps'):validate_and_plot(root,a,c,out,report,cfg,registry,clock,force_maps=args.force)
    with clock.stage('accepted_input_immutability'):
        changed=[p for p,info in inputs.items() if sha256(root/p)!=info['sha256']]
        if changed:raise RuntimeError('Input changed: '+str(changed))
    bench=clock.result();bench.update({'run_label':args.run_label,'modules':args.modules,'at':datetime.now(ZoneInfo('Europe/Paris')).isoformat(),
      'graph_rebuilt':False,'raw_pbf_read':False,'origins_resnapped':False,'new_download_bytes':0,
      'output_bytes':sum(p.stat().st_size for p in out.rglob('*') if p.is_file()),
      'dashboard_bytes':sum(p.stat().st_size for p in (root/cfg['dashboard_dir']).rglob('*') if p.is_file())})
    (report/f'benchmark_{args.run_label}.json').write_text(json.dumps(bench,indent=2)+'\n')
    code=file_inventory(sorted((root/'src/park_equity').glob('*.py'))+[root/args.config,root/'requirements.lock'],root)
    manifest={'phases':['1D','1E'],'config':cfg,'study_registry':registry,'inputs':inputs,'code':code,'stages':records,
      'no_graph_rebuild':True,'no_new_downloads':True,'no_model_training':True,
      'scope':'Two-speed cooling access and aggregate spatial equity; stop after Phase 1E.'}
    (report/f'manifest_{args.run_label}.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('Finished',args.run_label,round(bench['total_wall_seconds'],3),'seconds',flush=True)

if __name__=='__main__':main()
