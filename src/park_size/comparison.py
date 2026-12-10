"""Paired size effects and non-additive/unique small-space contributions."""
from itertools import product
import json,math
import geopandas as gpd
import numpy as np
import pandas as pd
from park_analysis.accessibility import reverse_adjacency,route_field,distance_from_position
from park_equity.experiments import group_counts,allocation_bounds,rate

def compare(out,cfg):
    groups=[];grids=[]
    for area in cfg['minimum_areas']:
        folder=out/area['area_id']
        for name,parts in [('group_coverage',groups),('grid_scenarios',grids)]:
            d=pd.read_parquet(folder/(name+'.parquet'));d['area_id']=area['area_id'];d['minimum_area_m2']=area['minimum_m2'];parts.append(d)
    groups=pd.concat(groups,ignore_index=True);grids=pd.concat(grids,ignore_index=True)
    keys=['city_id','speed_id','case','entrance_scenario','allocation','imputation','group_id','unit']
    columns=keys+['covered_count','denominator','coverage_rate']
    delta=groups[groups.area_id=='none'][columns].merge(groups[groups.area_id=='ha1'][columns],on=keys,suffixes=('_none','_ha1'),validate='one_to_one')
    delta['additional_covered_count']=delta.covered_count_none-delta.covered_count_ha1
    delta['coverage_pp_difference']=100*(delta.coverage_rate_none-delta.coverage_rate_ha1)
    cells=gpd.read_parquet(out/'none/population_grids.parquet').set_index(['city_id','grid_id'])
    scenarios={aid:grids[grids.area_id==aid].set_index(['city_id','speed_id','case','entrance_scenario','grid_id']).sort_index() for aid in ['none','ha1']}
    bound_rows=[]
    for row in delta.itertuples():
        local=cells.loc[row.city_id];idx=(row.city_id,row.speed_id,row.case,row.entrance_scenario)
        gained=scenarios['none'].loc[idx].reindex(local.index).served.to_numpy()&~scenarios['ha1'].loc[idx].reindex(local.index).served.to_numpy()
        from park_equity.experiments import imputation_mask
        raw=group_counts(local,next(g for g in cfg['groups'] if g['group_id']==row.group_id))
        raw=np.where(imputation_mask(local,row.imputation)&np.isfinite(raw)&(raw>=0),raw,0)
        bounds=allocation_bounds(raw,local.whole_cell_in_city,gained)
        bound_rows.append({'size_gain_allocation_'+k:v for k,v in bounds.items()})
    delta=pd.concat([delta,pd.DataFrame(bound_rows)],axis=1)
    keys_grid=['city_id','speed_id','case','entrance_scenario','grid_id']
    changes=grids[grids.area_id=='none'][keys_grid+['served','distance_m','entrance_id']].merge(grids[grids.area_id=='ha1'][keys_grid+['served','distance_m']],on=keys_grid,suffixes=('_none','_ha1'),validate='one_to_one')
    changes['size_only_gain']=changes.served_none&~changes.served_ha1
    for name,d in [('group_coverage',groups),('grid_scenarios',grids),('size_differences',delta),('size_changed_grids',changes)]:
        d.to_parquet(out/(name+'.parquet'),index=False)
        if name!='grid_scenarios':d.to_csv(out/(name+'.csv'),index=False)
    return [out/(n+'.'+ext) for n in ['group_coverage','grid_scenarios','size_differences','size_changed_grids'] for ext in (['parquet'] if n=='grid_scenarios' else ['parquet','csv'])],{'core_experiments_per_city':12,'group_rows':len(groups),'size_difference_rows':len(delta)}

def contributors(a,c,out,cfg,clock):
    code=cfg['focus_city_id'];components=gpd.read_parquet(out/'none/destination_cooling.parquet')
    areas=gpd.read_parquet(a/'global/study_areas.parquet');boundary=areas[(areas.authority_code==code)&(areas.admin_level=='municipality')].geometry.iloc[0]
    small=components[(~components.minimum_1ha_eligible)&components.geometry.intersects(boundary.buffer(1000))].copy()
    entries=gpd.read_parquet(c/'entrances.parquet');origins=gpd.read_parquet(c/'population_origins.parquet')
    origins=origins[origins.extraction_city_id==code].set_index('grid_id',drop=False)
    cells=gpd.read_parquet(out/'none/population_grids.parquet');cells=cells[cells.city_id==code].set_index('grid_id',drop=False).reindex(origins.index)
    edges=gpd.read_parquet(c/'walking_edges.parquet');lookup=edges.set_index('edge_id',drop=False);reverse=reverse_adjacency(edges)
    route_rows=[]
    with clock.stage('focus_small_space_single_destination_queries'):
        for r in small.itertuples():
            subset=entries[entries.destination_id==r.destination_id]
            for evidence in cfg['entrance_scenarios']:
                available=subset if evidence=='tagged_and_inferred' else subset[subset.evidence.str.startswith('observed_')]
                field=route_field(edges,available,reverse)
                for o in origins.itertuples():
                    if pd.isna(o.snapped_edge_id):d=math.inf
                    else:
                        d,_=distance_from_position(lookup.loc[o.snapped_edge_id],o.snap_fraction,field);d+=o.connector_length_m
                    route_rows.append({'destination_id':r.destination_id,'grid_id':o.grid_id,'entrance_scenario':evidence,'distance_m':d if math.isfinite(d) else None})
    routes=pd.DataFrame(route_rows);routes.to_parquet(out/'focus_small_space_distances.parquet',index=False)
    changes=pd.read_parquet(out/'size_changed_grids.parquet');changes=changes[changes.city_id==code]
    entry_dest=entries.set_index('entrance_id').destination_id
    rows=[];membership=[]
    for evidence,speed,case in product(cfg['entrance_scenarios'],cfg['speeds'],'ABCX'):
        budget=speed['kmh']*1000/60*cfg['minutes'];target=small[small['case_'+case]]
        local=changes[(changes.entrance_scenario==evidence)&(changes.speed_id==speed['speed_id'])&(changes['case']==case)].set_index('grid_id').reindex(cells.index)
        gain=local.size_only_gain.to_numpy();credit=local.entrance_id.map(entry_dest)
        # Every newly served grid must route to a newly eligible smaller component.
        if not set(credit[gain].dropna())<=set(target.destination_id):raise ValueError('Unexplained size gain or missing focus candidate')
        reachable={}
        for did in target.destination_id:
            r=routes[(routes.destination_id==did)&(routes.entrance_scenario==evidence)].set_index('grid_id').reindex(cells.index)
            reachable[did]=r.distance_m.lt(budget).to_numpy()&gain
        alternatives=np.sum(list(reachable.values()),axis=0) if reachable else np.zeros(len(cells))
        if np.any(gain&(alternatives==0)):raise ValueError('Gain missing from individual destination catchments')
        for did,mask in reachable.items():
            if not mask.any():continue
            for gid in cells.index[mask]:membership.append({'city_id':code,'grid_id':gid,'destination_id':did,'speed_id':speed['speed_id'],'case':case,'entrance_scenario':evidence,
              'nearest_credit':bool(credit.loc[gid]==did),'sole_small_destination':bool(alternatives[cells.index.get_loc(gid)]==1)})
            for group in cfg['groups']:
                raw=group_counts(cells,group);raw=np.where(np.isfinite(raw)&(raw>=0),raw,0);weight=raw*cells.cell_fraction_in_city.to_numpy()
                assigned=gain&(credit==did).to_numpy();exclusive=mask&(alternatives==1)
                bounds=allocation_bounds(raw,cells.whole_cell_in_city,mask)
                rows.append({'city_id':code,'destination_id':did,'speed_id':speed['speed_id'],'speed_kmh':speed['kmh'],'case':case,'group_id':group['group_id'],'unit':group['unit'],
                  'entrance_scenario':evidence,'allocation':'area_uniform','imputation':'include_all','denominator':float(weight.sum()),
                  'overlapping_newly_served_count':float(weight[mask].sum()),'nearest_destination_credit_count':float(weight[assigned].sum()),
                  'sole_small_destination_count':float(weight[exclusive].sum()),'contributing_grid_count':int(mask.sum()),
                  'imputed_200m_contributing_count':float(weight[mask&cells.imputed_200m.fillna(True).to_numpy()].sum()),
                  **{'overlap_allocation_'+k:v for k,v in bounds.items()}})
    result=pd.DataFrame(rows);result.to_parquet(out/'focus_contributions.parquet',index=False);result.to_csv(out/'focus_contributions.csv',index=False)
    pd.DataFrame(membership).to_parquet(out/'focus_contribution_grids.parquet',index=False)
    small.to_parquet(out/'focus_small_components.parquet',index=False)
    return [out/n for n in ['focus_small_space_distances.parquet','focus_contributions.parquet','focus_contributions.csv','focus_contribution_grids.parquet','focus_small_components.parquet']],{'focus_city_id':code,'candidate_small_components':len(small),'contributing_small_components':int(result.destination_id.nunique()),'single_destination_field_queries':len(small)*len(cfg['entrance_scenarios'])}
