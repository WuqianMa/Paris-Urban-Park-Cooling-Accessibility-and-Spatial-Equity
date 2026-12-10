"""Configuration-driven Phase 1A stages; never computes cooling or accessibility."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import geopandas as gpd
import pandas as pd
import yaml
from .common import file_inventory, json_text, sha256
from .providers import build_provider
from .runtime import Benchmark, StageCache, fingerprint
from .vectors import study_areas, harmonize_parks, harmonize_population, extract_city
from .vegetation import harmonize_tiles
from .validation import validate_global

def read_global(out):
    return {p.stem:gpd.read_parquet(p) for p in (out/'global').glob('*.parquet') if p.stem not in ['park_lineage']}

def read_cities(out,registry):
    names=['study_areas','study_buffers','parks','park_parts','park_coverage','population_grids','population_city_intersections']
    return {str(c['insee']):{n:gpd.read_file(out/str(c['insee'])/'vectors.gpkg',layer=n) for n in names} for c in registry['cities']}

def write_vectors(root,cfg,registry,out,clock):
    providers={name:build_provider(v,root) for name,v in cfg['providers'].items()}
    all_areas,buffers=study_areas(providers['study_areas'].load(cfg['analysis_crs']),registry)
    aoi=buffers.geometry.union_all()
    raw,quarantine,summary=providers['parks'].load(aoi,cfg['analysis_crs'])
    parks,parts,lineage,rejected=harmonize_parks(raw,cfg['providers']['parks']['opening_codes'],cfg['providers']['parks']['fee_codes'])
    population=harmonize_population(providers['population'].load(aoi,cfg['analysis_crs']))
    tables={'study_areas':all_areas,'study_buffers':buffers,'parks':parks,'park_parts':parts,'population_grids':population}
    directory=out/'global';directory.mkdir(parents=True,exist_ok=True);files=[]
    for name,g in tables.items():
        path=directory/(name+'.parquet');g.to_parquet(path,index=False);files.append(path)
    path=directory/'park_lineage.parquet';lineage.to_parquet(path,index=False);files.append(path)
    for name,table in [('unlocated_source_parks',quarantine),('rejected_selected_parks',rejected)]:
        path=directory/(name+'.csv');table.to_csv(path,index=False);files.append(path)
    for city in registry['cities']:
        code=str(city['insee'])
        with clock.stage('city:'+code+':vectors') as stage:
            layers=extract_city(all_areas,buffers,parks,parts,population,code)
            folder=out/code;folder.mkdir(parents=True,exist_ok=True);path=folder/'vectors.gpkg'
            path.unlink(missing_ok=True)
            for name,g in layers.items():
                if len(g):g.to_file(path,layer=name,driver='GPKG',index=False)
            files.append(path);stage['output_bytes']=path.stat().st_size
    return files,summary|{'canonical_parks':len(parks),'canonical_parts':len(parts),'population_cells':len(population),
      'lineage_records':len(lineage),'selected_rejected_geometries':len(rejected)}

def write_vegetation(root,cfg,registry,out,clock):
    provider=build_provider(cfg['providers']['vegetation'],root)
    g=harmonize_tiles(provider,cfg['providers']['vegetation'],out/'vegetation',root)
    path=out/'global/vegetation_observations.parquet';g.to_parquet(path,index=False);files=[path]
    for c in registry['cities']:
        code=str(c['insee'])
        with clock.stage('city:'+code+':vegetation_index') as stage:
            buffer=gpd.read_file(out/code/'vectors.gpkg',layer='study_buffers').geometry.iloc[0]
            local=g[g.intersects(buffer)].copy();local['extraction_city_id']=code
            gpkg=out/code/'vegetation_index.gpkg';gpkg.unlink(missing_ok=True)
            local.to_file(gpkg,layer='vegetation_observations',driver='GPKG',index=False);files.append(gpkg)
            index=out/code/'vegetation_files.json'
            index.write_text(json.dumps({'city_id':code,'shared_tiles':local.drop(columns='geometry').to_dict('records'),
              'note':'Tiles are shared, not copied per city. Use quality flags and source masks; no canopy percentages.'},indent=2,default=str)+'\n');files.append(index)
            stage['output_bytes']=gpkg.stat().st_size+index.stat().st_size;stage['shared_tile_count']=len(local)
    files+=sorted((out/'vegetation').glob('*.tif'))
    return files,{'tiles':len(g),'source_masks_recovered':int(g.source_mask_recovered.sum()),'canopy_percentage_permitted':False}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',default='config/phase1a.yaml');parser.add_argument('--force',action='store_true')
    parser.add_argument('--modules',nargs='+',choices=['vectors','vegetation','maps','validation'],default=['vectors','vegetation','maps','validation'])
    parser.add_argument('--run-label',default='run')
    args=parser.parse_args(argv);root=Path(__file__).resolve().parents[2]
    cfg=yaml.safe_load((root/args.config).read_text());registry=yaml.safe_load((root/cfg['study_registry']).read_text())
    out=root/cfg['output_dir'];reports=root/cfg['report_dir'];out.mkdir(parents=True,exist_ok=True);reports.mkdir(parents=True,exist_ok=True)
    clock=Benchmark();cache=StageCache(root,out/'.cache');records={}
    with clock.stage('input_fingerprints'):
        codefiles=sorted((root/'src/park_harmonizer').glob('*.py'))
        vector_paths=[root/cfg['study_registry']]
        for name in ['study_areas','parks','population']:
            for key in ['municipalities','children','path']:
                value=cfg['providers'][name].get(key)
                if value:vector_paths.append(root/value)
        raster=cfg['providers']['vegetation']
        raster_paths=sorted(root.glob(raster['tiles_glob']))+sorted(root.glob(raster['source_masks_glob']))+[root/raster['footprint']]
        inputs=file_inventory(list(dict.fromkeys(vector_paths+raster_paths)),root)
        code_inventory=file_inventory(codefiles,root)
    for name,function,dependencies in [
      ('vectors',write_vectors,vector_paths),('vegetation',write_vegetation,raster_paths+vector_paths)]:
        if name not in args.modules:continue
        key=fingerprint({'config':cfg,'registry':registry,'code':code_inventory,'inputs':{str(p.relative_to(root)):inputs[str(p.relative_to(root))] for p in dependencies}})
        with clock.stage(name) as benchmark:
            saved=None if args.force or not cfg.get('cache',True) else cache.load(name,key)
            benchmark['cache_hit']=saved is not None
            if saved is None:
                files,metadata=function(root,cfg,registry,out,clock);saved=cache.save(name,key,files,metadata)
            benchmark['output_bytes']=sum(p['bytes'] for p in saved['outputs']);records[name]=saved
            print(name,'cached' if benchmark['cache_hit'] else 'built',saved['metadata'],flush=True)
    if 'maps' in args.modules or 'validation' in args.modules:
        with clock.stage('read_standardized_outputs'):
            tables=read_global(out);cities=read_cities(out,registry)
    if 'maps' in args.modules:
        from .inspection_maps import make_city_map
        deps=[p for p in (out/'global').glob('*.parquet') if p.stem!='park_lineage']
        deps+=sorted(out.glob('*/vectors.gpkg'))+sorted((out/'vegetation').glob('*.tif'))
        key=fingerprint({'config':cfg,'inputs':file_inventory(deps,root),'code':code_inventory})
        with clock.stage('maps') as benchmark:
            saved=None if args.force or not cfg.get('cache',True) else cache.load('maps',key);benchmark['cache_hit']=saved is not None
            if saved is None:
                paths=[]
                for c in registry['cities']:
                    code=str(c['insee'])
                    with clock.stage('city:'+code+':map') as stage:
                        path=make_city_map(root,reports/'maps',code,c['name'],cities[code],tables['vegetation_observations'])
                        paths.append(path);stage['output_bytes']=path.stat().st_size
                saved=cache.save('maps',key,paths,{'real_geospatial_maps':len(paths),'raster_display_resolution_m':10})
            records['maps']=saved
    if 'validation' in args.modules:
        with clock.stage('validation'):
            result=validate_global(tables,cities,cfg['providers']['population']['fields'])
            (reports/'validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
            schema={'schema_version':cfg['schema_version'],'analysis_crs':cfg['analysis_crs'],
              'tables':{name:{'rows':len(g),'crs':str(g.crs),'geometry_types':g.geom_type.value_counts().to_dict(),
               'fields':{col:{'dtype':str(g[col].dtype),'null_count':int(g[col].isna().sum())} for col in g.columns if col!='geometry'}} for name,g in tables.items()}}
            (reports/'harmonized_schema.json').write_text(json.dumps(schema,indent=2)+'\n')
            if result['failed_count']:raise RuntimeError('Harmonized-data invariants failed; see validation.json')
        with clock.stage('raw_immutability_check'):
            changed=[p for p,info in inputs.items() if sha256(root/p)!=info['sha256']]
            if changed:raise RuntimeError('Raw source changed: '+json_text(changed))
    benchmark=clock.result();benchmark.update({'run_label':args.run_label,'modules':args.modules,'at':datetime.now(ZoneInfo('Europe/Paris')).isoformat(),
      'output_storage_bytes':sum(p.stat().st_size for p in out.rglob('*') if p.is_file()),
      'map_storage_bytes':sum(p.stat().st_size for p in (reports/'maps').glob('*.png')),
      'dependencies_storage_bytes':sum(p.stat().st_size for p in (root/'.venv').rglob('*') if p.is_file())})
    benchmark['city_storage']={}
    for c in registry['cities']:
        code=str(c['insee']);folder=out/code;index=folder/'vegetation_files.json'
        tiles=json.loads(index.read_text())['shared_tiles'] if index.exists() else []
        paths={root/t[k] for t in tiles for k in ['height_path','labels_path','flags_path']}
        map_path=reports/'maps'/f'{code}_inspection.png'
        benchmark['city_storage'][code]={'name':c['name'],
          'exclusive_vector_and_index_bytes':sum(p.stat().st_size for p in folder.glob('*') if p.is_file()),
          'map_bytes':map_path.stat().st_size if map_path.exists() else 0,
          'referenced_shared_raster_bytes':sum(p.stat().st_size for p in paths),
          'shared_tile_count':len(tiles)}
    benchmark['stage_timing_note']='City stages are nested in their parent stages; do not sum both. RSS is whole-process residency during a stage, not incremental city memory. Cold means forced derived rebuild with existing raw inputs and masks, not a flushed OS disk cache. Warm verifies checksums.'
    (reports/f'benchmark_{args.run_label}.json').write_text(json.dumps(benchmark,indent=2)+'\n')
    manifest={'phase':'1A','schema_version':cfg['schema_version'],'config':cfg,'study_registry':registry,
      'raw_inputs':inputs,'code':code_inventory,'stages':records,
      'unresolved':['Source-invalid interior pixels may be nonvegetation exclusion, missing observations, or both; never zero-filled.',
       'IPR source-version/completeness metadata conflict remains; source status/fee dates need confirmation.',
       'Boundary fractions are geometric only; counts not allocated to municipalities; fiscal rather than total resident scope.'],
      'canopy_percentages_published':False,'cooling_classifications_published':False}
    (reports/'run_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('Phase 1A modules finished:',args.run_label,round(benchmark['total_wall_seconds'],3),'seconds',flush=True)

if __name__=='__main__':main()
