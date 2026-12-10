"""Real-data invariants and independent queries on the accepted cached network."""
import json
import math
import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
from park_harmonizer.common import geometry_key

def validate_outputs(phase1c,out,cfg,registry):
    checks=[]
    def check(name,value):checks.append({'name':name,'passed':bool(value)})
    components=gpd.read_parquet(out/'destination_cooling.parquet')
    source=gpd.read_parquet(phase1c/'eligible_destinations.parquet').set_index('destination_id')
    entries=gpd.read_parquet(phase1c/'entrances.parquet').set_index('entrance_id')
    for r in components.itertuples():
        check('same_routing_geometry:'+r.destination_id,r.geometry.equals(source.loc[r.destination_id].geometry) and geometry_key(r.geometry)==r.routing_geometry_sha256)
        check('accessible_area_denominator:'+r.destination_id,abs(r.total_park_area_m2-r.geometry.area)<.001 and abs(r.accessible_area_m2-r.geometry.area)<.001)
        check('exclusive_area_partition:'+r.destination_id,abs(r.total_park_area_m2-r.confirmed_high_area_m2-r.confirmed_non_high_area_m2-r.valid_zero_background_area_m2-r.unknown_observation_area_m2)<.001)
        check('strict_thresholds:'+r.destination_id,r.case_B==(r.high_coverage_lower>.5) and r.case_C==(r.high_coverage_upper>.5) and r.case_X==(r.exploratory_high_coverage_upper>.5))
    targets={case:set(components.loc[components['case_'+case],'destination_id']) for case in 'ABCX'}
    check('destination_sets_B_X_C_A_nested',targets['B']<=targets['X']<=targets['C']<=targets['A'])
    d=pd.read_parquet(out/'grid_distances.parquet');s=pd.read_parquet(out/'grid_scenarios.parquet');coverage=pd.read_parquet(out/'group_coverage.parquet')
    p=gpd.read_parquet(out/'population_grids.parquet');old=gpd.read_parquet(phase1c/'population_accessibility.parquet').rename(columns={'extraction_city_id':'city_id'})
    keys=['city_id','grid_id'];baseline=old.set_index(keys)
    for evidence,prefix in [('tagged_and_inferred','primary'),('tagged_only','observed_only')]:
        a=d[(d['case']=='A')&(d.entrance_scenario==evidence)].set_index(keys)
        check('A_distances_reused_exactly:'+evidence,np.array_equal(a.distance_m,baseline.loc[a.index,prefix+'_distance_m'],equal_nan=True))
    pivot=d.pivot(index=keys+['entrance_scenario'],columns='case',values='distance_m').fillna(np.inf)
    check('distance_order_A_C_X_B',(pivot.A<=pivot.C+1e-8).all() and (pivot.C<=pivot.X+1e-8).all() and (pivot.X<=pivot.B+1e-8).all())
    for case in 'ABCX':
        ids=d[(d['case']==case)&d.entrance_id.notna()].entrance_id
        check('roots_in_correct_destination_set:'+case,set(entries.loc[ids,'destination_id'])<=targets[case])
    key=keys+['entrance_scenario','case']
    slow=s[s.speed_id=='s3p6'].set_index(key);fast=s[s.speed_id=='s4p8'].set_index(key).reindex(slow.index)
    check('speeds_share_identical_distances',np.array_equal(slow.distance_m,fast.distance_m,equal_nan=True))
    check('faster_never_loses_access',(~slow.served|fast.served).all())
    check('strict_reference_cutoff',np.array_equal(slow.served,slow.distance_m.notna()&(slow.distance_m<600)))
    check('strict_comparison_cutoff',np.array_equal(fast.served,fast.distance_m.notna()&(fast.distance_m<800)))
    check('pure_speed_change_window',np.array_equal(fast.served&~slow.served,(slow.distance_m>=600)&(slow.distance_m<800)))
    served=s.pivot(index=keys+['speed_id','entrance_scenario'],columns='case',values='served')
    check('all_speeds_access_A_C_X_B',(~served.B|served.X).all() and (~served.X|served.C).all() and (~served.C|served.A).all())
    check('six_core_experiments_every_grid',s[s.core_matrix].groupby(keys+['entrance_scenario']).experiment_id.nunique().eq(6).all())
    check('complete_uniform_schema_no_duplicate_rows',not s.duplicated(key+['speed_id']).any())
    check('unattached_origins_never_served',not s.loc[s.origin_attachment_status!='attached_with_model_connector','served'].any())
    check('all_served_routes_within_protected_context',s.loc[s.served,'distance_context_valid'].all())
    dims=['city_id','speed_id','entrance_scenario','allocation','imputation','group_id']
    c=coverage.pivot(index=dims,columns='case',values='covered_count')
    check('every_group_covered_counts_A_C_X_B',(c.A+1e-6>=c.C).all() and (c.C+1e-6>=c.X).all() and (c.X+1e-6>=c.B).all())
    stable=['city_id','entrance_scenario','allocation','imputation','group_id']
    check('denominators_identical_between_cases_and_speeds',coverage.groupby(stable).denominator.nunique().eq(1).all())
    zero=coverage.denominator==0
    check('zero_denominator_rates_null',coverage.loc[zero,'coverage_rate'].isna().all())
    check('rates_in_unit_interval',coverage.coverage_rate.dropna().between(-1e-12,1+1e-12).all())
    check('all_allocation_count_bounds_contain_estimates',((coverage.covered_count>=coverage.allocation_count_lower-1e-6)&(coverage.covered_count<=coverage.allocation_count_upper+1e-6)).all())
    nonzero=coverage[~zero]
    check('allocation_rate_bounds_contain_estimates',((nonzero.coverage_rate>=nonzero.allocation_rate_lower-1e-10)&(nonzero.coverage_rate<=nonzero.allocation_rate_upper+1e-10)).all())
    check('combined_rate_bounds_contain_estimates',((nonzero.coverage_rate>=nonzero.combined_rate_lower-1e-10)&(nonzero.coverage_rate<=nonzero.combined_rate_upper+1e-10)).all())
    for group in cfg['groups']:
        check('units:'+group['group_id'],set(coverage.loc[coverage.group_id==group['group_id'],'unit'])=={group['unit']})
    closure=['city_id','speed_id','case','entrance_scenario','allocation','imputation']
    for field in ['denominator','covered_count']:
        wide=coverage.pivot(index=closure,columns='group_id',values=field)
        ages=[g['group_id'] for g in cfg['groups'] if g['group_id'].startswith('age_')]
        check('age_groups_close_to_population:'+field,np.allclose(wide[ages].sum(axis=1),wide.population,atol=1e-6))
        check('poor_plus_nonpoor_close_to_households:'+field,np.allclose(wide.poor_households+wide.nonpoor_households,wide.households,atol=1e-6))
    source_counts=['population','households','poor_households']+[g['field'] for g in cfg['groups'] if g['field'].startswith('age_')]
    local=p.set_index(keys)
    for col in source_counts+['imputed_200m','imputed_1km']:
        check('source_field_preserved:'+col,np.array_equal(local[col],baseline.loc[local.index,col],equal_nan=False))
    fractions=p.groupby('grid_id').cell_fraction_in_city.sum();centroids=p.groupby('grid_id').centroid_allocation_factor.sum()
    check('area_fractions_do_not_double_allocate',(fractions<=1+1e-8).all())
    check('centroid_allocation_never_double_assigns',(centroids<=1).all())
    speed_diff=pd.read_parquet(out/'speed_differences.parquet')
    check('speed_denominators_identical',np.array_equal(speed_diff.denominator_reference,speed_diff.denominator_comparison))
    check('speed_count_gains_nonnegative',(speed_diff.covered_count_difference>=-1e-6).all())
    check('speed_pp_gains_nonnegative',(speed_diff.coverage_pp_difference.dropna()>=-1e-10).all())
    effects=pd.read_parquet(out/'cooling_effects.parquet')
    check('loss_and_sensitivity_identities',np.allclose(effects.definite_loss_count,effects.A_count-effects.C_count) and np.allclose(effects.potential_loss_count,effects.A_count-effects.B_count) and np.allclose(effects.vegetation_sensitive_count,effects.C_count-effects.B_count))
    result={'passed_count':sum(x['passed'] for x in checks),'failed_count':sum(not x['passed'] for x in checks),'checks':checks}
    return result

def independent_queries(phase1c,out):
    """Temporary reference solver from cached edges; no topology extraction/rebuild."""
    edges=gpd.read_parquet(phase1c/'walking_edges.parquet');lookup=edges.set_index('edge_id',drop=False)
    entries=gpd.read_parquet(phase1c/'entrances.parquet');components=gpd.read_parquet(out/'destination_cooling.parquet')
    origins=gpd.read_parquet(phase1c/'population_origins.parquet').rename(columns={'extraction_city_id':'city_id'}).set_index(['city_id','grid_id'])
    distances=pd.read_parquet(out/'grid_distances.parquet');graph=nx.DiGraph();goal='GOAL';start='ORIGIN'
    def arc(u,v,cost):
        if not graph.has_edge(u,v) or cost<graph[u][v]['cost']:graph.add_edge(u,v,cost=cost)
    for e in edges.itertuples():
        if e.forward:arc(e.u,e.v,e.length_m)
        if e.backward:arc(e.v,e.u,e.length_m)
    checks=[]
    for evidence in ['tagged_and_inferred','tagged_only']:
        for case in 'BCX':
            if goal in graph:graph.remove_node(goal)
            target=set(components.loc[components['case_'+case],'destination_id']);subset=entries[entries.destination_id.isin(target)]
            if evidence=='tagged_only':subset=subset[subset.evidence.str.startswith('observed_')]
            on_edge={}
            for entry in subset.itertuples():
                if pd.notna(entry.network_node_id):arc(int(entry.network_node_id),goal,entry.terminal_connector_m)
                else:
                    edge=lookup.loc[entry.edge_id];f=entry.edge_fraction
                    if edge.forward:arc(int(edge.u),goal,f*edge.length_m+entry.terminal_connector_m)
                    if edge.backward:arc(int(edge.v),goal,(1-f)*edge.length_m+entry.terminal_connector_m)
                    on_edge.setdefault(entry.edge_id,[]).append((f,entry.terminal_connector_m))
            selected=distances[(distances.entrance_scenario==evidence)&(distances['case']==case)&distances.distance_m.notna()]
            for city,local in selected.groupby('city_id'):
                sample=local.iloc[(local.distance_m-700).abs().argmin()]
                origin=origins.loc[(city,sample.grid_id)];edge=lookup.loc[origin.snapped_edge_id];f=origin.snap_fraction
                if start in graph:graph.remove_node(start)
                if edge.forward:arc(start,int(edge.v),origin.connector_length_m+(1-f)*edge.length_m)
                if edge.backward:arc(start,int(edge.u),origin.connector_length_m+f*edge.length_m)
                for ef,terminal in on_edge.get(origin.snapped_edge_id,[]):
                    if (ef>=f and edge.forward) or (ef<=f and edge.backward):arc(start,goal,origin.connector_length_m+abs(ef-f)*edge.length_m+terminal)
                value=nx.shortest_path_length(graph,start,goal,weight='cost')
                checks.append({'city_id':city,'case':case,'entrance_scenario':evidence,'grid_id':sample.grid_id,
                  'reference_distance_m':value,'cached_distance_m':sample.distance_m,'passed':bool(abs(value-sample.distance_m)<.001)})
    return {'checks':checks,'passed_count':sum(c['passed'] for c in checks),'failed_count':sum(not c['passed'] for c in checks),
      'interpretation':'Independent source-to-target queries over the accepted cached weighted topology, not a physical field audit.'}
