"""Inspection maps for every core speed/target case and aggregate equity layers."""
import json
from pathlib import Path
import geopandas as gpd
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import Normalize
from matplotlib.patches import Patch
from park_harmonizer.inspection_maps import decorate
from park_harmonizer.common import file_inventory,sha256
from park_harmonizer.runtime import StageCache,fingerprint
from .validation import validate_outputs,independent_queries

COLORS={'served':'#3e86b0','not_demonstrated':'#c3cbd1','unattached':'#efe0b9','speed_gain':'#e79a3d'}

def notes(fig,extra=''):
    fig.supxlabel('IPR open/free components ≥1 ha · APUR/IGN heights 2021 · INSEE fiscal grids 2021 · IGN geography 2026 · OSM network 2026-12-08.\n'
      'Fixed cached origins/entrances/distances; 3.6 km/h = 600 m, 4.8 km/h = 800 m at strict <10 min. Counts use uniform cell-area allocation.\n'
      'High potential is the APUR height proxy on the accessible component, not measured cooling. Dots mark either imputation flag. '+extra,
      fontsize=8,color='#34465a')

def map_matrix(report,city,boundary,bounds,cells,components,scenarios,cfg):
    fig,axes=plt.subplots(2,3,figsize=(18,11),constrained_layout=True)
    fig.set_facecolor('#f6f8fa');fig.suptitle(city['name']+' | Complete 2 × 3 accessibility experiment',fontsize=20,fontweight='bold',ha='left',x=.035)
    imputed=cells[cells.imputed_200m.fillna(True)|cells.imputed_1km.fillna(True)]
    for row,speed in enumerate(cfg['speeds']):
        for col,case in enumerate('ABC'):
            ax=axes[row,col];ax.set_facecolor('#edf0f3')
            targets=components[components['case_'+case]&components.intersects(bounds_geometry(bounds))]
            if len(targets):targets.plot(ax=ax,color='#c4d6b7',edgecolor='#5d7f4a',linewidth=.3,alpha=.7)
            x=scenarios[(scenarios.speed_id==speed['speed_id'])&(scenarios['case']==case)].set_index('grid_id')
            local=cells.copy();local['served']=local.grid_id.map(x.served);local['attached']=local.grid_id.map(x.origin_attachment_status)=='attached_with_model_connector'
            for mask,color in [(~local.served,COLORS['not_demonstrated']),(~local.attached,COLORS['unattached']),(local.served,COLORS['served'])]:
                g=local[mask]
                if len(g):g.plot(ax=ax,color=color,linewidth=0)
            if len(imputed):imputed.plot(ax=ax,facecolor='none',edgecolor='#34465a',hatch='...',linewidth=.12)
            gpd.GeoSeries([boundary],crs=cells.crs).boundary.plot(ax=ax,color='#172b4d',linewidth=.9)
            count=float((local.population*local.cell_fraction_in_city*local.served).sum());denom=float((local.population*local.cell_fraction_in_city).sum())
            title=f"{speed['kmh']} km/h · {case} · {count:,.0f} ({100*count/denom:.2f}%)"
            decorate(ax,bounds,title)
            if row==0:ax.text(.5,1.10,{'A':'Conventional','B':'Confirmed high: lower >50%','C':'Possible high: upper >50%'}[case],transform=ax.transAxes,ha='center',fontsize=11,fontweight='bold')
    axes[0,0].legend(handles=[Patch(color=COLORS['served'],label='Modeled access <10 min'),Patch(color=COLORS['not_demonstrated'],label='Not demonstrated within threshold'),
      Patch(color=COLORS['unattached'],label='Origin connector unavailable'),Patch(color='#c4d6b7',label='Targets for this column')],loc='upper left',fontsize=7)
    notes(fig,'No individual or causal inference.')
    p=report/'maps'/f"{city['insee']}_matrix.png";fig.savefig(p,dpi=160,bbox_inches='tight',pad_inches=.08);plt.close(fig)

def bounds_geometry(bounds):
    from shapely.geometry import box
    return box(*bounds)

def map_speed_gains(report,city,boundary,bounds,cells,changes):
    fig,axes=plt.subplots(1,3,figsize=(18,6),constrained_layout=True);fig.set_facecolor('#f6f8fa')
    fig.suptitle(city['name']+' | Grids changing solely from 3.6 to 4.8 km/h',fontsize=20,fontweight='bold',ha='left',x=.035)
    for ax,case in zip(axes,'ABC'):
        local=cells.copy();x=changes[changes['case']==case].set_index('grid_id')
        local['gain']=local.grid_id.map(x.gains_access_at_comparison_speed);local['both']=local.grid_id.map(x.served_reference)
        ax.set_facecolor('#edf0f3')
        local.plot(ax=ax,color=COLORS['not_demonstrated'],linewidth=0)
        for mask,color in [(local['both'],COLORS['served']),(local.gain,COLORS['speed_gain'])]:
            if mask.any():local[mask].plot(ax=ax,color=color,linewidth=0)
        imputed=local[local.imputed_200m.fillna(True)|local.imputed_1km.fillna(True)]
        if len(imputed):imputed.plot(ax=ax,facecolor='none',edgecolor='#34465a',hatch='...',linewidth=.12)
        gpd.GeoSeries([boundary],crs=cells.crs).boundary.plot(ax=ax,color='#172b4d',linewidth=.9)
        decorate(ax,bounds,case+' · '+str(int(local.gain.sum()))+' grids gain access')
    axes[0].legend(handles=[Patch(color=COLORS['served'],label='Served at both speeds'),Patch(color=COLORS['speed_gain'],label='Gains access at 4.8 km/h only'),
      Patch(color=COLORS['not_demonstrated'],label='Not demonstrated at either speed'),
      Patch(facecolor='none',edgecolor='#34465a',hatch='...',label='Either source imputation flag')],loc='upper left',fontsize=8)
    notes(fig,'Changed grids satisfy 600 ≤ distance <800 m.')
    p=report/'maps'/f"{city['insee']}_speed_changes.png";fig.savefig(p,dpi=160,bbox_inches='tight',pad_inches=.08);plt.close(fig)

def map_equity(report,city,boundary,bounds,cells,scenarios,cfg,case):
    fig,axes=plt.subplots(2,3,figsize=(18,11),constrained_layout=True);fig.set_facecolor('#f6f8fa')
    fig.suptitle(city['name']+f' | {case}: spatial distribution of modeled uncovered group counts',fontsize=18,fontweight='bold',ha='left',x=.035)
    groups=[('age_0_3','Age 0–3','persons'),('age_80_plus','Age 80+','persons'),('poor_households','Poor households','households')]
    for col,(field,label,unit) in enumerate(groups):
        full=cells[field]*cells.cell_fraction_in_city;maximum=max(1.,float(full.max()))
        for row,speed in enumerate(cfg['speeds']):
            ax=axes[row,col];ax.set_facecolor('#dce2e7')
            served=scenarios[(scenarios['case']==case)&(scenarios.speed_id==speed['speed_id'])].set_index('grid_id').served
            local=cells.copy();local['uncovered']=full*(~cells.grid_id.map(served))
            local.plot(ax=ax,color='white',linewidth=0)
            positive=local[local.uncovered>0]
            if len(positive):positive.plot(ax=ax,column='uncovered',cmap='YlOrRd',vmin=0,vmax=maximum,linewidth=0)
            imputed=local[local.imputed_200m.fillna(True)|local.imputed_1km.fillna(True)]
            if len(imputed):imputed.plot(ax=ax,facecolor='none',edgecolor='#34465a',hatch='...',linewidth=.12)
            gpd.GeoSeries([boundary],crs=cells.crs).boundary.plot(ax=ax,color='#172b4d',linewidth=.9)
            decorate(ax,bounds,f"{speed['kmh']} km/h · {label}")
        fig.colorbar(plt.cm.ScalarMappable(norm=Normalize(0,maximum),cmap='YlOrRd'),ax=axes[:,col],shrink=.65,label='Modeled uncovered '+unit+' per cell fragment')
    notes(fig,'White = published zero modeled uncovered count; grey = no published cell / outside city. Aggregate counts only.')
    p=report/'maps'/f"{city['insee']}_equity_{case}.png";fig.savefig(p,dpi=160,bbox_inches='tight',pad_inches=.08);plt.close(fig)

def validate_and_plot(root,phase1a,phase1c,out,report,cfg,registry,clock,force_maps=False):
    with clock.stage('output_validation'):
        result=validate_outputs(phase1c,out,cfg,registry)
        (report/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
        if result['failed_count']:raise ValueError('Output validation failed; see report')
    with clock.stage('independent_filtered_route_queries'):
        result=independent_queries(phase1c,out)
        (report/'route_validation.json').write_text(json.dumps(result,indent=2)+'\n')
        if result['failed_count']:raise ValueError('Filtered-route reference query failed')
    (report/'maps').mkdir(exist_ok=True)
    cells=gpd.read_parquet(out/'population_grids.parquet');components=gpd.read_parquet(out/'destination_cooling.parquet')
    scenarios=pd.read_parquet(out/'grid_scenarios.parquet');scenarios=scenarios[scenarios.entrance_scenario==cfg['baseline']['entrance']]
    changes=pd.read_parquet(out/'speed_changed_grids.parquet');changes=changes[changes.entrance_scenario==cfg['baseline']['entrance']]
    areas=gpd.read_parquet(phase1a/'global/study_areas.parquet');buffers=gpd.read_parquet(phase1a/'global/study_buffers.parquet')
    cache=StageCache(root,root/cfg['cache_dir'])
    signature=fingerprint({'inputs':file_inventory([out/(n+'.parquet') for n in ['population_grids','destination_cooling','grid_scenarios','speed_changed_grids']]+[phase1a/'global/study_areas.parquet',phase1a/'global/study_buffers.parquet'],root),
      'code':sha256(Path(__file__)),'config':cfg,'registry':registry})
    with clock.stage('maps') as timing:
        saved=None if force_maps else cache.load('de_maps',signature);timing['cache_hit']=saved is not None
        if saved is None:
            for city in registry['cities']:
                code=str(city['insee']);local=cells[cells.city_id==code]
                boundary=areas[(areas.authority_code==code)&(areas.admin_level=='municipality')].geometry.iloc[0]
                bounds=buffers[buffers.city_id==code].geometry.iloc[0].bounds
                data=scenarios[scenarios.city_id==code]
                with clock.stage('city:'+code+':maps'):
                    map_matrix(report,city,boundary,bounds,local,components,data,cfg)
                    map_speed_gains(report,city,boundary,bounds,local,changes[changes.city_id==code])
                    for case in 'ABC':map_equity(report,city,boundary,bounds,local,data,cfg,case)
            cache.save('de_maps',signature,sorted((report/'maps').glob('*.png')),{'city_maps':15,'both_speeds':True})
    schema={'schema_version':cfg['schema_version'],'tables':{}}
    for path in out.glob('*.parquet'):
        g=pd.read_parquet(path)
        if 'geometry' in g:g=gpd.read_parquet(path)
        schema['tables'][path.name]={'rows':len(g),'crs':str(g.crs) if isinstance(g,gpd.GeoDataFrame) else None,'fields':{col:str(g[col].dtype) for col in g}}
    (report/'observed_schema.json').write_text(json.dumps(schema,indent=2)+'\n')
