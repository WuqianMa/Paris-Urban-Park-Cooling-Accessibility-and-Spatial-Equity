"""Portable dashboard data, without building a dashboard or recomputing GIS in it."""
import json
from pathlib import Path
import geopandas as gpd
import pandas as pd
from park_harmonizer.common import file_inventory

def write_table(frame,path,columnar=False):
    # pandas maps nullable values to JSON null, never invalid JSON NaN/Infinity.
    if columnar:
        value={'columns':list(frame.columns),'rows':json.loads(frame.to_json(orient='values',double_precision=12))}
    else:value=json.loads(frame.to_json(orient='records',double_precision=12))
    path.write_text(json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n')

def export_dashboard(root,phase1a,phase1c,out,cfg,registry):
    folder=root/cfg['dashboard_dir'];folder.mkdir(parents=True,exist_ok=True);files=[]
    def geo(g,name):
        path=folder/name;g.to_crs(4326).to_file(path,driver='GeoJSON',index=False);files.append(path)
    components=gpd.read_parquet(out/'destination_cooling.parquet')
    geo(components,'accessible_components.geojson')
    parents=gpd.read_parquet(phase1a/'global/parks.parquet')[['park_id','names_json','geometry']].copy()
    parents['geometry_role']='whole_park_context_only; do not attach component metrics by park_id'
    geo(parents,'parent_parks_context.geojson')
    cells=gpd.read_parquet(out/'population_grids.parquet')
    cells['grid_feature_id']=cells.city_id+':'+cells.grid_id
    cells['grid_index']=range(len(cells))
    columns=['city_id','grid_id','grid_feature_id','grid_index','geometry','imputed_200m','imputed_1km',
      'cell_fraction_in_city','centroid_allocation_factor','whole_cell_in_city','origin_attachment_status','geometry_area_m2']
    for group in cfg['groups']:
        name=group['field']
        if name=='nonpoor_households':cells[name]=(cells.households-cells.poor_households).clip(lower=0)
        columns.append(name)
        for allocation,factor in [('area_uniform','cell_fraction_in_city'),('centroid_assignment','centroid_allocation_factor')]:
            key=allocation+'_'+name;cells[key]=cells[name]*cells[factor];columns.append(key)
    geo(cells[list(dict.fromkeys(columns))],'population_grids.geojson')
    areas=gpd.read_parquet(phase1a/'global/study_areas.parquet');geo(areas,'study_areas.geojson')
    for name in ['group_coverage','cooling_effects','distance_changes','speed_differences','sensitivity_summary']:
        df=pd.read_parquet(out/(name+'.parquet'));path=folder/(name+'.json');write_table(df,path);files.append(path)
    scenarios=pd.read_parquet(out/'grid_scenarios.parquet');changes=pd.read_parquet(out/'speed_changed_grids.parquet')
    experiments=[{'experiment_id':s['speed_id']+'_'+case,'speed_id':s['speed_id'],'speed_kmh':s['kmh'],
      'speed_role':s['role'],'case':case,'label':cfg['case_labels'][case],'core_matrix':case in 'ABC',
      'distance_budget_m':s['kmh']*1000/60*cfg['minutes']} for s in cfg['speeds'] for case in 'ABCX']
    expindex={e['experiment_id']:i for i,e in enumerate(experiments)};groupindex={g['group_id']:i for i,g in enumerate(cfg['groups'])}
    spatial=pd.read_parquet(out/'spatial_group_coverage.parquet')
    gridindex=cells.set_index(['city_id','grid_id']).grid_index.to_dict()
    for city in registry['cities']:
        code=str(city['insee'])
        for name,table in [('grid_scenarios',scenarios),('speed_changed_grids',changes)]:
            local=table[table.city_id==code].copy();local['grid_index']=[gridindex[(code,g)] for g in local.grid_id]
            path=folder/(code+'_'+name+'.json');write_table(local.drop(columns='grid_id'),path,columnar=True);files.append(path)
        local=spatial[(spatial.city_id==code)&(spatial.entrance_scenario=='tagged_and_inferred')].copy()
        local['grid_index']=[gridindex[(code,g)] for g in local.grid_id]
        local['experiment_index']=local.experiment_id.map(expindex);local['group_index']=local.group_id.map(groupindex)
        cols=['grid_index','experiment_index','group_index','denominator_count','covered_count',
          'semantic_covered_count_lower','semantic_covered_count_upper','allocation_covered_count_lower','allocation_covered_count_upper']
        path=folder/(code+'_spatial_groups.json');write_table(local[cols],path,columnar=True);files.append(path)
    cities=[]
    for city in registry['cities']:
        code=str(city['insee']);g=areas[(areas.authority_code==code)&(areas.admin_level=='municipality')].to_crs(4326)
        center=g.geometry.iloc[0].representative_point()
        cities.append({'city_id':code,'name':city['name'],'bounds4326':list(g.total_bounds),'center4326':[center.x,center.y],
          'grid_count':int((cells.city_id==code).sum()),'default_speed_id':cfg['default_speed_id'],
          'scenario_asset':code+'_grid_scenarios.json','speed_change_asset':code+'_speed_changed_grids.json','spatial_group_asset':code+'_spatial_groups.json'})
    catalog={'schema_version':cfg['schema_version'],'default_speed_id':cfg['default_speed_id'],'speeds':cfg['speeds'],
      'experiments':experiments,'groups':cfg['groups'],'cities':cities,'baseline':cfg['baseline'],
      'speed_reference':cfg['speed_reference'],
      'assets':{p.stem:p.name for p in files},
      'geometry_crs':'EPSG:4326','measurement_crs':cfg['analysis_crs'],'minutes':cfg['minutes'],'comparator':'<',
      'join_rules':{'grids':'city_id + grid_id; compact tables use global grid_index from population_grids.geojson',
        'cooling':'destination_id on accessible_components.geojson only; parent geometry is context, not a thermal denominator',
        'scenarios':'experiment_id + entrance_scenario; aggregate keys also include allocation, imputation and group_id',
        'compact_spatial':'experiment_index and group_index refer to this catalogue; baseline allocation/imputation, combined entrances',
        'sensitivity_spatial':'same geometry and cached scenarios; alternate group weights are exported on grids and imputation flags. No GIS rerouting required.'},
      'uncertainty':{'semantic':'B..C at fixed allocation, imputation, entrances, speed and threshold',
        'allocation':'conditional identification bounds for arbitrary boundary-cell allocation at fixed fragment origins and published group counts; not confidence intervals',
        'combined':'semantic plus allocation bounds; imputation and entrance alternatives are sensitivity scenarios, not numerical truth bounds',
        'exploratory_X':'UNVALIDATED NoData/background-as-nonvegetation upper case; lower case B, other invalid/unprepared areas remain unknown'},
      'provenance':{'sources':'../../../config/dataset_metadata.yaml','methods':'../../../docs/methods.md'},
      'limitations':['Aggregate spatial associations, not individual attributes or causal effects.',
        'Static source-tagged/inferred entrances and modeled origin connectors; fiscal rather than total resident scope.',
        'All speeds reuse identical distances. 3.6 km/h is the IPR-aligned reference; 4.8 km/h remains complete.',
        'Distance/time comparisons beyond the prepared context are flagged and excluded from protected paired detour summaries.']}
    path=folder/'catalog.json';path.write_text(json.dumps(catalog,ensure_ascii=False,indent=2,allow_nan=False)+'\n');files.append(path)
    path=folder/'files.json';path.write_text(json.dumps(file_inventory(files,root),indent=2)+'\n');files.append(path)
    return files,{'export_files':len(files),'core_experiments_per_city':6,'all_speeds_complete':True,
      'geometry_count_grids':len(cells),'routing_components':len(components),'dashboard_implemented':False}
