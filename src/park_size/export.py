"""Catalogue-driven static data contract shared by all cities and experiments."""
import json
import shutil
from datetime import datetime
from zoneinfo import ZoneInfo
import geopandas as gpd
import pandas as pd
from park_harmonizer.common import sha256
from park_equity.export import write_table

def export_bundle(root,a,c,out,cfg,registry):
    folder=root/cfg['dashboard_dir'];folder.mkdir(parents=True,exist_ok=True);files=[]
    def geo(data,name):
        path=folder/name;data.to_crs(4326).to_file(path,driver='GeoJSON',index=False);files.append(path)
    def table(data,name):
        path=folder/name;write_table(data,path,columnar=True);files.append(path)
    comp=gpd.read_parquet(out/'none/destination_cooling.parquet')
    parents=gpd.read_parquet(a/'global/parks.parquet');attrs=parents.drop(columns='geometry').rename(columns={k:'parent_'+k for k in parents.columns if k not in ['geometry','park_id']})
    comp=comp.merge(attrs,on='park_id',validate='many_to_one');comp['component_opening_status']='open';comp['component_fee_status']='free'
    geo(comp,'accessible_components.geojson')
    cells=gpd.read_parquet(out/'none/population_grids.parquet');cells['grid_index']=range(len(cells));cells['grid_feature_id']=cells.city_id+':'+cells.grid_id
    for group in cfg['groups']:
        name=group['field']
        if name=='nonpoor_households':cells[name]=(cells.households-cells.poor_households).clip(lower=0)
        cells['area_uniform_'+name]=cells[name]*cells.cell_fraction_in_city
        cells['centroid_assignment_'+name]=cells[name]*cells.centroid_allocation_factor
    cols=['grid_index','city_id','grid_id','grid_feature_id','cell_fraction_in_city','centroid_allocation_factor','whole_cell_in_city','imputed_200m','imputed_1km','origin_attachment_status','geometry']
    cols += list(dict.fromkeys([name for g in cfg['groups'] for name in [g['field'],'area_uniform_'+g['field'],'centroid_assignment_'+g['field']]]))
    geo(cells[cols],'population_grids.geojson');areas=gpd.read_parquet(a/'global/study_areas.parquet');geo(areas,'study_areas.geojson')
    gridindex=cells.set_index(['city_id','grid_id']).grid_index.to_dict()
    groups=pd.read_parquet(out/'group_coverage.parquet');scenarios=pd.read_parquet(out/'grid_scenarios.parquet');deltas=pd.read_parquet(out/'size_differences.parquet')
    all_speed=[];all_sensitivity=[]
    for area in cfg['minimum_areas']:
        for name,parts in [('speed_differences',all_speed),('sensitivity_summary',all_sensitivity)]:
            d=pd.read_parquet(out/area['area_id']/(name+'.parquet'));d['area_id']=area['area_id'];parts.append(d)
    speed=pd.concat(all_speed,ignore_index=True);sensitivity=pd.concat(all_sensitivity,ignore_index=True)
    table(speed,'speed_differences.json');table(sensitivity,'sensitivity_summary.json')
    contributions=pd.read_parquet(out/'focus_contributions.parquet');table(contributions,'focus_contributions.json')
    membership=pd.read_parquet(out/'focus_contribution_grids.parquet');table(membership,'focus_contribution_grids.json')
    experiments=[{'experiment_id':area['area_id']+'_'+s['speed_id']+'_'+case,'area_id':area['area_id'],'minimum_m2':area['minimum_m2'],
      'speed_id':s['speed_id'],'speed_kmh':s['kmh'],'case':case,'label':cfg['case_labels'][case],
      'core_matrix':case in 'ABC','distance_budget_m':s['kmh']*1000/60*cfg['minutes']} for area in cfg['minimum_areas'] for s in cfg['speeds'] for case in 'ABCX']
    cities=[]
    for city in registry['cities']:
        code=str(city['insee']);local=cells[cells.city_id==code]
        if local.empty:raise ValueError('Registered city lacks validated processed grids: '+code)
        boundary=areas[(areas.authority_code==code)&(areas.admin_level=='municipality')].to_crs(4326)
        if len(boundary)!=1:raise ValueError('City requires exactly one municipality geometry: '+code)
        b=list(boundary.total_bounds);dest=comp.to_crs(4326);bounds=boundary.geometry.iloc[0].buffer(.015)
        ids=dest.loc[dest.intersects(bounds),'destination_id'].tolist()
        for name,source in [('group_coverage',groups),('size_differences',deltas)]:table(source[source.city_id==code],code+'_'+name+'.json')
        s=scenarios[scenarios.city_id==code].copy();s['experiment_id']=s.area_id+'_'+s.speed_id+'_'+s['case']
        s['grid_index']=[gridindex[(code,g)] for g in s.grid_id]
        keep=['grid_index','experiment_id','entrance_scenario','distance_m','served','entrance_id','cooling_access_state','access_status','distance_context_valid']
        table(s[keep],code+'_grid_scenarios.json')
        cities.append({'city_id':code,'name':city['name'],'bounds4326':b,'grid_count':len(local),'component_ids':ids,
          'scenario_asset':code+'_grid_scenarios.json','aggregate_asset':code+'_group_coverage.json','size_difference_asset':code+'_size_differences.json'})
    source=json.loads((root/'config/release_provenance.json').read_text())
    provenance={'sources_and_method':source,'size_extension':{'source_config':cfg,'graph_rebuilt':False,'origins_resnapped':False,'new_geospatial_datasets':False,
      'component_characterization':'Exact routing geometry; accepted identical component or parent statistics reused only after equality; otherwise exact pixel intersection.',
      'contribution_rules':'Reachable-small-space counts overlap and must not be added; nearest-destination credits partition gains; sole-small-space counts identify loss on removing this space with all other destinations fixed.',
      'contribution_scope':'Focus city, baseline allocation and imputation, both entrance models, all cases and both speeds; not causal individual attribution.',
      'source_registry_sha256':sha256(root/cfg['study_registry']),'config_sha256':sha256(root/'config/park_size.yaml'),
      'code':{str(p.relative_to(root)):sha256(p) for p in (root/'src/park_size').glob('*.py')}}}
    path=folder/'provenance.json';path.write_text(json.dumps(provenance,ensure_ascii=False,indent=2)+'\n');files.append(path)
    path=folder/'source_licences.json';shutil.copy2(root/'config/source_licences.json',path);files.append(path)
    catalog={'schema_version':cfg['schema_version'],'generated_at':datetime.now(ZoneInfo('Europe/Paris')).isoformat(),'cities':cities,
      'speeds':cfg['speeds'],'minimum_areas':cfg['minimum_areas'],'groups':cfg['groups'],'experiments':experiments,'case_labels':cfg['case_labels'],
      'default_speed_id':cfg['default_speed_id'],'default_area_id':cfg['default_area_id'],'default_case':'A','baseline':cfg['baseline'],
      'minutes':cfg['minutes'],'comparator':'<','geometry_crs':'EPSG:4326','measurement_crs':'EPSG:2154','focus_city_id':cfg['focus_city_id'],
      'assets':{p.stem:p.name for p in files},'uncertainty':{
      'semantic':'B..C at fixed speed, minimum area, allocation, imputation and entrances. This is source-height proxy uncertainty, not a temperature confidence interval.',
      'allocation':'Boundary-cell identification bounds conditional on fixed fragment origins and published source counts; not source-count uncertainty.',
      'sensitivity':'Entrance evidence, area/centroid allocation and imputation exclusions are alternatives, not validated truth.',
      'exploratory':'X assumes source NoData and valid-zero background are nonvegetation; unvalidated and outside core 12 scenarios.'},
      'assumptions':['Open/free connected accessible components, static source status; one-hectare applies per component.',
      'High vegetation means valid height strictly above 8 m. Confirmed-high lower bound >50%; possible-high upper bound >50%.',
      'Strictly less than 10 minutes: 600 m at 3.6 km/h, 800 m at 4.8 km/h, on identical distances.',
      'Fiscal population counts and households; poor-household denominator is poor households; all age bands use their own populations.',
      'Uniform within-cell area allocation by default; alternative centroid ownership changes weights, not origins.',
      'Source-tagged entrances are not field-verified; inferred entrances and short connectors are explicit assumptions.',
      'Aggregate spatial differences do not describe individual characteristics or establish causation.',
      'NoData and valid-zero backgrounds retain uncertain high-vegetation status. Cooling potential is a height proxy, not observed temperature.',
      'Preparation buffers protect 600/800 m access decisions; longer-distance estimates can be context-censored.'],
      'joins':{'grid':'global grid_index; source counts refer to full cells, area_uniform_* and centroid_assignment_* are allocated fiscal counts',
      'park':'destination_id on exact accessible geometry; parent_* attributes have whole-source-park scope',
      'experiment':'area_id + speed_id + case; all cities share one schema; other policies must be held fixed for comparisons'},
      'controls':{'entrances':cfg['entrance_scenarios'],'allocation':cfg['allocation_scenarios'],'imputation':cfg['imputation_scenarios']}}
    path=folder/'catalog.json';path.write_text(json.dumps(catalog,ensure_ascii=False,indent=2,allow_nan=False)+'\n');files.append(path)
    path=folder/'bundle_manifest.json';path.write_text(json.dumps({'schema_version':cfg['schema_version'],'catalog':'catalog.json','provenance':'provenance.json','files':{p.name:{'bytes':p.stat().st_size,'sha256':sha256(p)} for p in files}},indent=2)+'\n');files.append(path)
    return files,{'cities':len(cities),'core_experiments_per_city':12,'files':len(files),'components':len(comp),'grids':len(cells),'registry_driven':True}
