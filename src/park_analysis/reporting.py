"""Real-layer inspection maps and machine-readable uncertainty/validation reports."""
from __future__ import annotations

import json
import geopandas as gpd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from park_harmonizer.inspection_maps import decorate
from .verification import verify_outputs, verify_route_examples

CLASS_COLORS={'Low':'#e9b65c','Moderate':'#9ec887','High':'#216e42','Uncertain':'#9c7abd'}

def characterization_summary(chars,areas,registry):
    def summary(g):
        return {'park_entities':len(g),'robust_count':int((~g.classification_uncertain).sum()),
          'uncertain_count':int(g.classification_uncertain.sum()),
          'definitive_category_counts':g.definitive_category.fillna('Uncertain').value_counts().to_dict(),
          'possible_category_counts':g.possible_categories_json.value_counts().to_dict(),
          'interval_width_quantiles':{str(k):float(v) for k,v in g.interval_width.quantile([0,.25,.5,.75,1]).items()},
          'exploratory_category_counts':g.exploratory_category.fillna('Uncertain').value_counts().to_dict(),
          'area_fields_summed_over_entities_may_overlap':{col:float(g[col].sum()) for col in g if col.endswith('_area_m2')},
          'partially_covered_entities':int((g.raster_coverage_fraction<1-1e-8).sum()),
          'scenario_changes_definitiveness_count':int((g.classification_uncertain&g.exploratory_category.notna()).sum())}
    result={'all_selected_entities':summary(chars),'cities':{},
      'denominator_note':'Full source entity geometry, all source statuses; municipality summaries select positive-area city intersection. Entities can occur in more than one city. Summed entity areas are not union land-cover statistics.'}
    for city in registry['cities']:
        code=str(city['insee']);boundary=areas[(areas.authority_code==code)&(areas.admin_level=='municipality')].geometry.iloc[0]
        subset=chars[chars.intersects(boundary)];subset=subset[subset.intersection(boundary).area>1e-8]
        result['cities'][code]=summary(subset)
    return result

def make_map(report,code,name,areas,buffers,chars,edges,dest,entrances,pop,routes):
    municipal=areas[(areas.authority_code==code)&(areas.admin_level=='municipality')]
    local_areas=areas[(areas.authority_code==code)|(areas.parent_code==code)]
    buffer=buffers[buffers.city_id==code];aoi=buffer.geometry.iloc[0];boundary=municipal.geometry.iloc[0];bounds=aoi.bounds
    fig,axes=plt.subplots(2,2,figsize=(15,12),constrained_layout=True)
    fig.set_facecolor('#f6f8fa');fig.suptitle(f'{name} · {code} | Phase 1B / 1C inspection',fontsize=20,fontweight='bold',ha='left',x=.04)
    for ax in [axes[0,0],axes[1,0],axes[1,1]]:ax.set_facecolor('#edf0f3')
    ax=axes[0,0];selected=chars[chars.intersects(aoi)].copy();selected.geometry=selected.geometry.intersection(aoi)
    selected['display_category']=selected.definitive_category.fillna('Uncertain')
    for label,color in CLASS_COLORS.items():
        g=selected[selected.display_category==label]
        if len(g):g.plot(ax=ax,color=color,edgecolor=color,linewidth=.15)
    buffer.boundary.plot(ax=ax,color='#64748b',linestyle='--',linewidth=.6)
    local_areas.boundary.plot(ax=ax,color='#263746',linewidth=.4);municipal.boundary.plot(ax=ax,color='#172b4d',linewidth=1)
    ax.legend(handles=[Patch(color=c,label=k) for k,c in CLASS_COLORS.items()],loc='upper left',fontsize=7,title='Whole-interval category',title_fontsize=8)
    decorate(ax,bounds,'A  Park characterization · all inventory statuses')

    ax=axes[0,1];city_chars=chars[chars.intersection(boundary).area>1e-8]
    combinations=[['Low'],['Moderate'],['High'],['Low','Moderate'],['Moderate','High'],['Low','Moderate','High']]
    counts=[int((city_chars.possible_categories_json==json.dumps(x)).sum()) for x in combinations]
    labels=[' + '.join(x) for x in combinations]
    bars=ax.barh(labels,counts,color=[CLASS_COLORS[x[0]] if len(x)==1 else CLASS_COLORS['Uncertain'] for x in combinations])
    ax.invert_yaxis();ax.bar_label(bars,padding=3,fontsize=9);ax.set_xlim(0,max(counts)*1.17+1)
    ax.set_xlabel('Park entities with positive-area municipal intersection',fontsize=9)
    ax.set_title('B  Possible categories under source uncertainty',loc='left',fontweight='bold',fontsize=11)
    median=100*city_chars.interval_width.median();robust=int((~city_chars.classification_uncertain).sum())
    ax.text(.02,-.20,f'{robust} robust / {len(city_chars)-robust} uncertain · median interval width {median:.1f} percentage points\n'
      'Height >8 m; Low <25%, Moderate 25–50%, High >50%.\nFull park area is the denominator; source NoData and valid-zero background remain unknown.',
      transform=ax.transAxes,fontsize=8,va='top',color='#34465a')
    ax.spines[['top','right']].set_visible(False)

    ax=axes[1,0];network=edges[edges.intersects(aoi)]
    network.plot(ax=ax,color='#698497',linewidth=.17,alpha=.52)
    green=dest[dest.primary_eligible&dest.intersects(aoi)].copy();green.geometry=green.geometry.intersection(aoi)
    green.plot(ax=ax,facecolor='#8dbb75',edgecolor='#2a6d3c',alpha=.6,linewidth=.35)
    entry=entrances[entrances.primary_eligible&entrances.intersects(aoi)]
    for observed,color,marker in [(True,'#132f46','o'),(False,'#e28b2e','x')]:
        g=entry[entry.evidence.str.startswith('observed_')==observed]
        if len(g):g.plot(ax=ax,color=color,markersize=7,marker=marker,linewidth=.6)
    examples=routes[routes.city_id==code]
    if len(examples):examples.plot(ax=ax,color='#b52d75',linewidth=1.5)
    municipal.boundary.plot(ax=ax,color='#172b4d',linewidth=.8)
    ax.legend(handles=[Patch(facecolor='#8dbb75',label='Source open/free component ≥1 ha'),
      Line2D([0],[0],marker='o',color='none',markerfacecolor='#132f46',label='OSM-tagged gate / entrance'),
      Line2D([0],[0],marker='x',color='#e28b2e',linestyle='none',label='Inferred path-boundary entrance'),
      Line2D([0],[0],color='#b52d75',label='Independently checked route examples')],loc='upper left',fontsize=7)
    decorate(ax,bounds,'C  Walking network, eligible spaces and entrance evidence')

    ax=axes[1,1];cells=pop[pop.extraction_city_id==code].copy()
    cells['access_display']='Not demonstrated in graph'
    cells.loc[cells.snapped_edge_id.isna(),'access_display']='No checked origin connector'
    cells.loc[cells.primary_served_10min,'access_display']='Demonstrated with inferred entries'
    cells.loc[cells.observed_only_served_10min,'access_display']='Tagged entries suffice'
    colors={'Tagged entries suffice':'#4a90b9','Demonstrated with inferred entries':'#e6b15c',
      'Not demonstrated in graph':'#bec7cc','No checked origin connector':'#efe3c9'}
    for label,color in colors.items():
        g=cells[cells.access_display==label]
        if len(g):g.plot(ax=ax,color=color,linewidth=0)
    imputed=cells[cells.imputed_200m.fillna(False)]
    if len(imputed):imputed.plot(ax=ax,facecolor='none',edgecolor='#485663',hatch='...',linewidth=.15)
    municipal.boundary.plot(ax=ax,color='#172b4d',linewidth=1)
    ax.legend(handles=[Patch(color=color,label=label) for label,color in colors.items()]+
      [Patch(facecolor='none',edgecolor='#485663',hatch='...',label='Imputed source cell')],loc='upper left',fontsize=7)
    decorate(ax,bounds,'D  Modeled <10 min access · 4.8 km/h · primary spaces')
    fig.supxlabel('Sources: IPR BEV mixed dates · APUR/IGN 2021 · INSEE fiscal grids 2021 · IGN boundaries 2026 · © OpenStreetMap contributors, 2026-12-08.\n'
      'Park categories are height/coverage proxies, not measured cooling. OSM tags are not field-verified entrances. Inferred entries are a separate scenario.\n'
      'Population uses uniform cell-area allocation and fragment representative points; connector checks cannot establish real residential access. No external basemap.',
      fontsize=8,color='#34465a')
    folder=report/'maps';folder.mkdir(parents=True,exist_ok=True);path=folder/f'{code}_phase1bc.png'
    fig.savefig(path,dpi=170,facecolor=fig.get_facecolor());plt.close(fig)
    return path

def build_reports(root,phase1a,b,c,report,cfg,registry,clock):
    with clock.stage('output_validation'):
        result=verify_outputs(phase1a,b,c,registry)
        (report/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
        if result['failed_count']:raise ValueError('Phase 1B/1C output validation failed')
    with clock.stage('independent_route_validation'):
        files,routes_result=verify_route_examples(phase1a,c,registry)
        (report/'route_validation.json').write_text(json.dumps(routes_result,indent=2)+'\n')
        if routes_result['failed_count']:raise ValueError('Independent source-to-destination route validation failed')
    chars=gpd.read_parquet(b/'park_characterization.parquet');edges=gpd.read_parquet(c/'walking_edges.parquet')
    dest=gpd.read_parquet(c/'eligible_destinations.parquet');entrances=gpd.read_parquet(c/'entrances.parquet')
    pop=gpd.read_parquet(c/'population_accessibility.parquet');routes=gpd.read_parquet(c/'verified_route_examples.parquet')
    areas=gpd.read_parquet(phase1a/'global/study_areas.parquet');buffers=gpd.read_parquet(phase1a/'global/study_buffers.parquet')
    summary=characterization_summary(chars,areas,registry)
    (report/'characterization_summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    for city in registry['cities']:
        code=str(city['insee'])
        with clock.stage('city:'+code+':inspection_map'):
            make_map(report,code,city['name'],areas,buffers,chars,edges,dest,entrances,pop,routes)
    schema={'schema_version':cfg['schema_version'],'analysis_crs':cfg['analysis_crs'],'tables':{}}
    for folder in [b,c]:
        for path in folder.glob('*.parquet'):
            g=gpd.read_parquet(path);schema['tables'][str(path.relative_to(root))]={'rows':len(g),'crs':str(g.crs),
              'fields':{col:{'dtype':str(g[col].dtype),'null_count':int(g[col].isna().sum())} for col in g if col!='geometry'}}
    (report/'observed_schema.json').write_text(json.dumps(schema,indent=2)+'\n')
