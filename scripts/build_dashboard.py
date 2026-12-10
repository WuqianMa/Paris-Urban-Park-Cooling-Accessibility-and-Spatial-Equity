#!/usr/bin/env python3
"""Validate and atomically synchronize the registry-derived bundle into static output."""
from pathlib import Path
from dashboard_research_context import research_context
import argparse,hashlib,json,shutil,tempfile,time
parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report-dir',default='artifacts/validation');args=parser.parse_args()
ROOT=Path(__file__).resolve().parents[1];app=ROOT/'dashboard/app';data=ROOT/'dashboard/data/park_size'
started=time.perf_counter();manifest=json.loads((data/'bundle_manifest.json').read_text());catalog=json.loads((data/manifest['catalog']).read_text())
if catalog['schema_version']!='2.0.0':raise ValueError('Unsupported bundle schema')
checked=0
for name,info in manifest['files'].items():
 p=data/name
 if p.parent!=data or not p.is_file():raise ValueError('Missing or unsafe catalogue asset '+name)
 if hashlib.sha256(p.read_bytes()).hexdigest()!=info['sha256']:raise ValueError('Changed bundle asset '+name)
 checked+=1
core=[e for e in catalog['experiments'] if e['core_matrix']]
assert len(core)==12 and len({e['experiment_id'] for e in core})==12
for city in catalog['cities']:
 t=json.loads((data/city['scenario_asset']).read_text());columns=t['columns'];exp=columns.index('experiment_id');entry=columns.index('entrance_scenario');grid=columns.index('grid_index')
 rows=t['rows'];expected={e['experiment_id'] for e in core}
 for evidence in catalog['controls']['entrances']:
  groups={}
  for row in rows:
   assert len(row)==len(columns)
   if row[entry]==evidence and row[exp] in expected:groups.setdefault(row[grid],set()).add(row[exp])
  assert len(groups)==city['grid_count'] and all(ids==expected for ids in groups.values()),'Incomplete city experiments: '+city['city_id']
# Dist is wholly derived and may be replaced; authoritative frontend/data remain outside it.
(ROOT/'tmp').mkdir(exist_ok=True)
staging=Path(tempfile.mkdtemp(prefix='.dashboard-build-',dir=ROOT/'tmp'))
try:
 for name in ['index.html','styles.css','app.mjs','model.mjs','research.mjs','research-model.mjs','research.css']:shutil.copy2(app/name,staging/name)
 shutil.copytree(data,staging/'data')
 (staging/'licenses').mkdir()
 for name in ['ODbL-1.0.txt','Licence-Ouverte-2.0.md']:shutil.copy2(ROOT/'licenses'/name,staging/'licenses'/name)
 shutil.copy2(ROOT/'schemas/park_size.yaml',staging/'data/schema.yaml')
 (staging/'data/research_context.json').write_text(json.dumps(research_context(ROOT,catalog),indent=2)+'\n')
 if (app/'dist').exists():shutil.rmtree(app/'dist')
 shutil.move(str(staging),app/'dist')
finally:
 if staging.exists():shutil.rmtree(staging)
result={'wall_seconds':time.perf_counter()-started,'cities':len(catalog['cities']),'core_scenarios_per_city':len(core),'bundle_assets_hash_verified':checked,'output_bytes':sum(p.stat().st_size for p in (app/'dist').rglob('*') if p.is_file()),'registry_synchronized':True}
(ROOT/args.report_dir).mkdir(parents=True,exist_ok=True)
(ROOT/args.report_dir/'dashboard_build.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
