"""Independent, cached Phase 1B/1C stages over immutable Phase 1A inputs."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import geopandas as gpd
import yaml
from park_harmonizer.common import file_inventory, sha256
from park_harmonizer.runtime import Benchmark, StageCache, fingerprint

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',default='config/phase1bc.yaml')
    parser.add_argument('--modules',nargs='+',choices=['characterize','extract','graph','access','report'],default=['characterize','extract','graph','access','report'])
    parser.add_argument('--force',action='store_true');parser.add_argument('--run-label',default='run')
    args=parser.parse_args(argv);root=Path(__file__).resolve().parents[2]
    cfg=yaml.safe_load((root/args.config).read_text());registry=yaml.safe_load((root/cfg['study_registry']).read_text())
    phase1a=root/cfg['phase1a_dir'];report=root/cfg['report_dir'];report.mkdir(parents=True,exist_ok=True)
    b=root/cfg['characterization']['output_dir'];c=root/cfg['network']['output_dir']
    cache=StageCache(root,root/cfg['cache_dir']);clock=Benchmark();records={};inputs={}
    def stage(name,paths,code,settings,action):
        inventory=file_inventory(list(dict.fromkeys(paths)),root);inputs.update(inventory)
        key=fingerprint({'inputs':inventory,'code':file_inventory([root/'src/park_analysis'/p for p in code],root),'settings':settings})
        with clock.stage(name) as timing:
            saved=None if args.force else cache.load(name,key);timing['cache_hit']=saved is not None
            if saved is None:
                files,metadata=action();saved=cache.save(name,key,files,metadata)
            timing['output_bytes']=sum(x['bytes'] for x in saved['outputs']);records[name]=saved
            print(name,'cached' if timing['cache_hit'] else 'built',saved['metadata'],flush=True)
    if 'characterize' in args.modules:
        from .characterization import characterize
        index=gpd.read_parquet(phase1a/'global/vegetation_observations.parquet')
        paths=[phase1a/'global/parks.parquet',phase1a/'global/vegetation_observations.parquet']
        paths += [root/p for name in ['height_path','labels_path','flags_path'] for p in index[name]]
        stage('characterization',paths,['characterization.py'],cfg['characterization'],lambda:characterize(root,phase1a,b,cfg['characterization'],clock))
    if 'extract' in args.modules:
        from .osm_source import extract_osm
        aoi=gpd.read_parquet(phase1a/'global/study_buffers.parquet').geometry.union_all()
        stage('osm_extract',[root/cfg['network']['pbf'],phase1a/'global/study_buffers.parquet'],['osm_source.py'],
          {'network':cfg['network'],'crs':cfg['analysis_crs']},lambda:extract_osm(root,root/cfg['network']['pbf'],aoi,c,cfg['analysis_crs']))
    if 'graph' in args.modules:
        from .walking import build_network
        stage('walking_graph',[c/'source_ways.parquet',c/'source_tagged_nodes.parquet',c/'source_foot_restrictions.json'],['walking.py'],cfg['network'],lambda:build_network(c,cfg['network'],clock))
    if 'access' in args.modules:
        from .accessibility import assess_accessibility
        paths=[c/'walking_edges.parquet',c/'walking_nodes.parquet',c/'source_tagged_nodes.parquet',c/'source_ways.parquet',
          phase1a/'global/park_parts.parquet',phase1a/'global/parks.parquet',phase1a/'global/population_grids.parquet',
          phase1a/'global/study_areas.parquet',phase1a/'global/study_buffers.parquet']
        stage('accessibility',paths,['accessibility.py','walking.py'],{'access':cfg['accessibility'],'network':cfg['network'],'registry':registry},
          lambda:assess_accessibility(root,phase1a,c,cfg,registry,clock))
    if 'report' in args.modules:
        from .reporting import build_reports
        with clock.stage('reports_and_maps'):
            build_reports(root,phase1a,b,c,report,cfg,registry,clock)
    with clock.stage('input_immutability_check'):
        changed=[p for p,info in inputs.items() if sha256(root/p)!=info['sha256']]
        if changed:raise RuntimeError('Input changed during execution: '+str(changed))
    result=clock.result();result.update({'run_label':args.run_label,'modules':args.modules,'at':datetime.now(ZoneInfo('Europe/Paris')).isoformat(),
      'output_bytes':{str(d.relative_to(root)):sum(p.stat().st_size for p in d.rglob('*') if p.is_file()) for d in [b,c]},
      'memory_note':'Each benchmark is one process. Stage peaks are whole-process RSS, not incremental memory. Cold means rebuilt derived products with existing local raw inputs; OS disk cache is not flushed.'})
    (report/f'benchmark_{args.run_label}.json').write_text(json.dumps(result,indent=2)+'\n')
    manifest={'phases':['1B','1C'],'schema_version':cfg['schema_version'],'config':cfg,'study_registry':registry,
      'inputs':inputs,'stages':records,'no_new_downloads':True,
      'code_and_environment':file_inventory(sorted((root/'src/park_analysis').glob('*.py'))+[root/'requirements.lock',root/'config/policy_parameters.yaml'],root),
      'scope':'Park characterization bounds and conventional pedestrian accessibility, not temperature prediction or new composite score.'}
    (report/f'manifest_{args.run_label}.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('Finished',args.run_label,round(result['total_wall_seconds'],3),'seconds',flush=True)

if __name__=='__main__':main()
