"""Complete two-speed experiments, group denominators and explicit sensitivity bounds."""
from __future__ import annotations
from itertools import product
import geopandas as gpd
import numpy as np
import pandas as pd

def rate(numerator,denominator):
    return float(numerator/denominator) if denominator>0 else None

def allocation_bounds(counts,inside,lower_served,upper_served=None):
    """Sharp bounds under arbitrary boundary-cell allocation, conditional on fixed origins.

    Counts and group membership are held at their published values. A boundary
    cell can allocate any fraction 0..1 to the municipality. Interior counts are
    fixed. Coverage status can additionally vary between nested lower/upper masks.
    These are conditional identification bounds, not sampling confidence intervals.
    """
    counts=np.asarray(counts,dtype=float);inside=np.asarray(inside,dtype=bool)
    lower=np.asarray(lower_served,dtype=bool);upper=lower if upper_served is None else np.asarray(upper_served,dtype=bool)
    if np.any(lower&~upper):raise ValueError('Lower served mask must be a subset of upper')
    interior=float(counts[inside].sum());boundary=~inside
    low=float(counts[inside&lower].sum())
    high=float(counts[inside&upper].sum()+counts[boundary&upper].sum())
    min_denom=interior+float(counts[boundary&~lower].sum())
    max_denom=interior+float(counts[boundary&upper].sum())
    possible=float(counts.sum())
    lo_rate=low/min_denom if min_denom>0 else 1. if possible>0 else None
    hi_rate=high/max_denom if max_denom>0 else 0. if possible>0 else None
    return {'count_lower':low,'count_upper':high,'rate_lower':lo_rate,'rate_upper':hi_rate,
      'denominator_lower':interior,'denominator_upper':possible}

def group_counts(cells,group):
    if group['field']=='nonpoor_households':
        value=cells.households-cells.poor_households
        if (value<-1e-8).any():raise ValueError('Poor households exceed all households')
        return value.clip(lower=0).to_numpy(dtype=float)
    return cells[group['field']].to_numpy(dtype=float)

def imputation_mask(cells,policy):
    if policy=='include_all':return np.ones(len(cells),dtype=bool)
    good=cells.imputed_200m.eq(False).fillna(False).to_numpy(dtype=bool)
    if policy=='exclude_either_imputed':good=good & cells.imputed_1km.eq(False).fillna(False).to_numpy(dtype=bool)
    elif policy!='exclude_200m_imputed':raise ValueError('Unknown imputation policy')
    return good

def centroid_owners(source,areas,city_codes):
    """Allocate each whole source cell to at most one registered municipality."""
    points=source.geometry.centroid;owner=pd.Series(None,index=source.grid_id,dtype='object')
    for code in sorted(city_codes):
        boundary=areas[(areas.authority_code==code)&(areas.admin_level=='municipality')].geometry.iloc[0]
        hits=points.covered_by(boundary).to_numpy()&owner.isna().to_numpy()
        owner.iloc[np.flatnonzero(hits)]=code
    return owner

def experiment_rows(distances,cells,cfg):
    """Distances are computed once; speed changes only the time conversion/cutoff."""
    joined=distances.merge(cells[['city_id','grid_id','imputed_200m','imputed_1km','cell_fraction_in_city',
      'centroid_allocation_factor','whole_cell_in_city','population','households','poor_households']],
      on=['city_id','grid_id'],validate='many_to_one')
    parts=[]
    for speed in cfg['speeds']:
        g=joined.copy();g['speed_id']=speed['speed_id'];g['speed_kmh']=speed['kmh'];g['speed_role']=speed['role']
        g['experiment_id']=speed['speed_id']+'_'+g['case'];g['core_matrix']=g['case'].isin(list('ABC'))
        g['minutes_threshold']=cfg['minutes'];g['distance_budget_m']=cfg['minutes']*speed['kmh']*1000/60
        g['travel_time_min']=g.distance_m/(speed['kmh']*1000/60)
        g['served']=g.distance_m.notna()&(g.distance_m<g.distance_budget_m)
        g['access_status']=np.select([g.origin_attachment_status!='attached_with_model_connector',g.distance_m.isna(),g.served],
          ['origin_unattached','no_mapped_route_to_target','served'],default='not_within_threshold')
        g['scenario_label']=g['case'].map(cfg['case_labels']);parts.append(g)
    result=pd.concat(parts,ignore_index=True)
    key=['city_id','grid_id','entrance_scenario','speed_id']
    wide=result.pivot(index=key,columns='case',values='served')
    state=pd.Series(np.select([wide.B,wide.C,wide.A],['confirmed_high_access','vegetation_uncertain','conventional_only'],default='not_demonstrated'),index=wide.index,name='cooling_access_state')
    result=result.merge(state.reset_index(),on=key,validate='many_to_one')
    return result

def run_experiments(phase1a,phase1c,out,cfg,registry,clock):
    source=gpd.read_parquet(phase1a/'global/population_grids.parquet')
    areas=gpd.read_parquet(phase1a/'global/study_areas.parquet')
    cells=gpd.read_parquet(phase1c/'population_accessibility.parquet').copy()
    cells=cells.rename(columns={'extraction_city_id':'city_id'}).sort_values(['city_id','grid_id']).reset_index(drop=True)
    owners=centroid_owners(source,areas,[str(c['insee']) for c in registry['cities']])
    cells['centroid_allocation_factor']=(cells.grid_id.map(owners)==cells.city_id).astype(float)
    original=source.set_index('grid_id')
    cells['whole_cell_in_city']=False
    for city in registry['cities']:
        code=str(city['insee']);idx=cells.index[cells.city_id==code]
        boundary=areas[(areas.authority_code==code)&(areas.admin_level=='municipality')].geometry.iloc[0]
        cells.loc[idx,'whole_cell_in_city']=[boundary.covers(geom) for geom in original.loc[cells.loc[idx,'grid_id'],'geometry']]
    distances=pd.read_parquet(out/'grid_distances.parquet')
    experiments=experiment_rows(distances,cells,cfg)
    groups=[];effects=[];detours=[]
    spatial=[]
    for city in registry['cities']:
        code=str(city['insee'])
        with clock.stage('city:'+code+':equity'):
            local=cells[cells.city_id==code].copy().set_index('grid_id',drop=False)
            inside=local.whole_cell_in_city.to_numpy(dtype=bool)
            for evidence,speed,allocation,imputation in product(cfg['entrance_scenarios'],cfg['speeds'],cfg['allocation_scenarios'],cfg['imputation_scenarios']):
                e=experiments[(experiments.city_id==code)&(experiments.entrance_scenario==evidence)&(experiments.speed_id==speed['speed_id'])]
                bycase={case:e[e['case']==case].set_index('grid_id').reindex(local.index) for case in 'ABCX'}
                served={case:g.served.to_numpy(dtype=bool) for case,g in bycase.items()}
                if np.any(served['B']&~served['C']) or np.any(served['C']&~served['A']):raise ValueError('A ≥ C ≥ B violated')
                factor=local.cell_fraction_in_city.to_numpy() if allocation=='area_uniform' else local.centroid_allocation_factor.to_numpy()
                keep=imputation_mask(local,imputation)
                common={'city_id':code,'speed_id':speed['speed_id'],'speed_kmh':speed['kmh'],'speed_role':speed['role'],
                  'entrance_scenario':evidence,'allocation':allocation,'imputation':imputation,'minutes_threshold':cfg['minutes']}
                for group in cfg['groups']:
                    raw=group_counts(local,group);valid=np.isfinite(raw)&(raw>=0);usable=keep&valid
                    count=np.where(usable,raw,0.);weights=count*factor;denominator=float(weights.sum())
                    groupmeta={'group_id':group['group_id'],'unit':group['unit'],'equity_reference_group':group['reference'],
                      'missing_or_invalid_group_count_cells':int((~valid).sum()),'included_cells':int(usable.sum()),
                      'denominator':denominator,'imputed_200m_denominator':float(weights[local.imputed_200m.fillna(True).to_numpy(dtype=bool)].sum())}
                    counts={case:float(weights[mask].sum()) for case,mask in served.items()}
                    for case in 'ABCX':
                        semantics=('A','A') if case=='A' else ('B','X') if case=='X' else ('B','C')
                        bounds=allocation_bounds(count,inside,served[case]);combined=allocation_bounds(count,inside,served[semantics[0]],served[semantics[1]])
                        groups.append({**common,**groupmeta,'case':case,'core_matrix':case in 'ABC',
                          'covered_count':counts[case],'coverage_rate':rate(counts[case],denominator),
                          **{'allocation_'+k:v for k,v in bounds.items()},
                          'semantic_lower_case':semantics[0],'semantic_upper_case':semantics[1],
                          'semantic_covered_count_lower':counts[semantics[0]],'semantic_covered_count_upper':counts[semantics[1]],
                          'semantic_coverage_rate_lower':rate(counts[semantics[0]],denominator),'semantic_coverage_rate_upper':rate(counts[semantics[1]],denominator),
                          **{'combined_'+k:v for k,v in combined.items()},
                          'change_vs_A_count':counts[case]-counts['A'],
                          'change_vs_A_pp':100*(counts[case]-counts['A'])/denominator if denominator else None})
                        if case!='A':
                            da=bycase['A'].distance_m.to_numpy(dtype=float);dc=bycase[case].distance_m.to_numpy(dtype=float)
                            paired=np.isfinite(da)&np.isfinite(dc)&bycase['A'].distance_context_valid.to_numpy(dtype=bool)&bycase[case].distance_context_valid.to_numpy(dtype=bool)
                            weight=weights[paired];pair_count=float(weight.sum());delta=dc[paired]-da[paired]
                            mean_delta=float(np.dot(weight,delta)/pair_count) if pair_count else None
                            detours.append({**common,**groupmeta,'case':case,'paired_context_valid_count':pair_count,
                              'paired_share_of_denominator':rate(pair_count,denominator),'mean_added_distance_m':mean_delta,
                              'mean_added_time_min':mean_delta/(speed['kmh']*1000/60) if mean_delta is not None else None,
                              'no_mapped_route_count_A':float(weights[~np.isfinite(da)].sum()),
                              'no_mapped_route_count_case':float(weights[~np.isfinite(dc)].sum()),
                              'finite_but_context_uncertified_count_case':float(weights[np.isfinite(dc)&~bycase[case].distance_context_valid.to_numpy(dtype=bool)].sum())})
                        if allocation=='area_uniform' and imputation=='include_all':
                            sb=served[semantics[0]];su=served[semantics[1]]
                            for n,gid in enumerate(local.index):
                                spatial.append({'city_id':code,'grid_id':gid,'experiment_id':speed['speed_id']+'_'+case,
                                  'entrance_scenario':evidence,'group_id':group['group_id'],'unit':group['unit'],
                                  'denominator_count':weights[n],'covered_count':weights[n] if served[case][n] else 0.,
                                  'semantic_covered_count_lower':weights[n] if sb[n] else 0.,
                                  'semantic_covered_count_upper':weights[n] if su[n] else 0.,
                                  'allocation_covered_count_lower':count[n] if inside[n] and served[case][n] else 0.,
                                  'allocation_covered_count_upper':count[n] if served[case][n] else 0.})
                    loss=allocation_bounds(count,inside,served['A']&~served['C'],served['A']&~served['B'])
                    effects.append({**common,**groupmeta,'A_count':counts['A'],'B_count':counts['B'],'C_count':counts['C'],
                      'definite_loss_count':counts['A']-counts['C'],'potential_loss_count':counts['A']-counts['B'],
                      'vegetation_sensitive_count':counts['C']-counts['B'],
                      'definite_loss_rate':rate(counts['A']-counts['C'],denominator),'potential_loss_rate':rate(counts['A']-counts['B'],denominator),
                      'vegetation_sensitive_rate':rate(counts['C']-counts['B'],denominator),
                      'exploratory_X_count':counts['X'],'exploratory_sensitive_count':counts['X']-counts['B'],
                      **{'loss_with_allocation_'+k:v for k,v in loss.items()}})
    coverage=pd.DataFrame(groups);effect=pd.DataFrame(effects);detour=pd.DataFrame(detours)
    dims=['city_id','speed_id','case','entrance_scenario','allocation','imputation']
    refs=coverage[dims+['group_id','coverage_rate']].rename(columns={'group_id':'equity_reference_group','coverage_rate':'equity_reference_rate'})
    coverage=coverage.merge(refs,on=dims+['equity_reference_group'],validate='many_to_one')
    coverage['equity_gap_pp']=100*(coverage.coverage_rate-coverage.equity_reference_rate)
    baseline=cfg['baseline'];keys=['city_id','speed_id','case','group_id']
    selected=coverage[(coverage.entrance_scenario==baseline['entrance'])&(coverage.allocation==baseline['allocation'])&(coverage.imputation==baseline['imputation'])]
    benchmark=selected[keys+['denominator','covered_count','coverage_rate']].rename(columns={n:'baseline_'+n for n in ['denominator','covered_count','coverage_rate']})
    coverage=coverage.merge(benchmark,on=keys,validate='many_to_one')
    coverage['sensitivity_change_count']=coverage.covered_count-coverage.baseline_covered_count
    coverage['sensitivity_denominator_change_count']=coverage.denominator-coverage.baseline_denominator
    coverage['sensitivity_change_pp']=100*(coverage.coverage_rate-coverage.baseline_coverage_rate)
    sensitivity=coverage.groupby(keys,as_index=False).agg(coverage_rate_min=('coverage_rate','min'),coverage_rate_max=('coverage_rate','max'),
      covered_count_min=('covered_count','min'),covered_count_max=('covered_count','max'))
    sensitivity['interpretation']='sensitivity envelope across declared policies; not confidence interval or physical-access bound'
    reference=cfg['default_speed_id'];comparison=next(s['speed_id'] for s in cfg['speeds'] if s['speed_id']!=reference)
    join=['city_id','case','entrance_scenario','allocation','imputation','group_id','unit']
    speed_diff=coverage[coverage.speed_id==comparison][join+['denominator','covered_count','coverage_rate']].merge(
      coverage[coverage.speed_id==reference][join+['denominator','covered_count','coverage_rate']],on=join,suffixes=('_comparison','_reference'),validate='one_to_one')
    speed_diff['covered_count_difference']=speed_diff.covered_count_comparison-speed_diff.covered_count_reference
    speed_diff['coverage_pp_difference']=100*(speed_diff.coverage_rate_comparison-speed_diff.coverage_rate_reference)
    speed_diff['reference_speed_id']=reference;speed_diff['comparison_speed_id']=comparison
    key=['city_id','grid_id','case','entrance_scenario']
    changed=experiments[experiments.speed_id==comparison][key+['distance_m','served']].merge(
      experiments[experiments.speed_id==reference][key+['distance_m','served']],on=key,suffixes=('_comparison','_reference'),validate='one_to_one')
    changed['speed_only_classification_change']=changed.served_comparison!=changed.served_reference
    changed['gains_access_at_comparison_speed']=changed.served_comparison&~changed.served_reference
    changed['reference_speed_id']=reference;changed['comparison_speed_id']=comparison
    gains=changed[changed.speed_only_classification_change].merge(cells,on=['city_id','grid_id'],validate='many_to_one')
    gains=gpd.GeoDataFrame(gains,geometry='geometry',crs=cells.crs)
    for group in cfg['groups']:gains['affected_'+group['group_id']]=group_counts(gains,group)*gains.cell_fraction_in_city
    files=[]
    tables={'grid_scenarios':experiments,'group_coverage':coverage,'cooling_effects':effect,'distance_changes':detour,
      'speed_differences':speed_diff,'speed_changed_grids':changed,'spatial_group_coverage':pd.DataFrame(spatial)}
    tables['sensitivity_summary']=sensitivity
    for name,g in tables.items():
        path=out/(name+'.parquet');g.to_parquet(path,index=False);files.append(path)
        if name in ['group_coverage','cooling_effects','distance_changes','speed_differences','sensitivity_summary']:
            path=out/(name+'.csv');g.to_csv(path,index=False);files.append(path)
    path=out/'population_grids.parquet';cells.to_parquet(path,index=False);files.append(path)
    path=out/'speed_changed_only.parquet';gains.to_parquet(path,index=False);files.append(path)
    path=out/'speed_changed_only.csv';gains.drop(columns='geometry').to_csv(path,index=False);files.append(path)
    return files,{'grid_experiment_records':len(experiments),'equity_rows':len(coverage),'spatial_group_records':len(spatial),
      'speeds':[s['kmh'] for s in cfg['speeds']],'core_experiments_per_city':6,'exploratory_experiments_per_city':2,
      'graph_rebuilt':False,'population_origin_changed':False}
