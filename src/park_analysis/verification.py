"""Independent checks of real outputs and native-node route examples."""
from __future__ import annotations

import json
import math
import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, MultiLineString
from shapely.ops import nearest_points, substring
from park_harmonizer.common import frame

def verify_outputs(phase1a,b,c,registry):
    checks=[]
    def check(name,value):checks.append({'name':name,'passed':bool(value)})
    chars=gpd.read_parquet(b/'park_characterization.parquet')
    for r in chars.itertuples():
        check('area_partition:'+r.park_id,abs(r.total_park_area_m2-r.confirmed_high_area_m2-r.confirmed_non_high_area_m2-r.valid_zero_background_area_m2-r.unknown_observation_area_m2)<.001)
        check('lower_bound:'+r.park_id,abs(r.high_coverage_lower-r.confirmed_high_area_m2/r.total_park_area_m2)<1e-12)
        check('upper_bound:'+r.park_id,abs(r.high_coverage_upper-min(1.,(r.confirmed_high_area_m2+r.unknown_observation_area_m2+r.valid_zero_background_area_m2)/r.total_park_area_m2))<1e-12)
        low,high=r.high_coverage_lower,r.high_coverage_upper
        expected=[]
        if low<.25:expected.append('Low')
        if high>=.25 and low<=.5:expected.append('Moderate')
        if high>.5:expected.append('High')
        check('whole_interval_category:'+r.park_id,json.loads(r.possible_categories_json)==expected and bool(r.classification_uncertain)==(len(expected)>1) and (pd.isna(r.definitive_category) if len(expected)>1 else r.definitive_category==expected[0]))
    edges=gpd.read_parquet(c/'walking_edges.parquet');nodes=gpd.read_parquet(c/'walking_nodes.parquet')
    dest=gpd.read_parquet(c/'eligible_destinations.parquet');entrances=gpd.read_parquet(c/'entrances.parquet')
    pop=gpd.read_parquet(c/'population_accessibility.parquet');source=gpd.read_parquet(phase1a/'global/population_grids.parquet').set_index('grid_id')
    check('positive_route_lengths',(edges.length_m>0).all());check('original_osm_topology_nodes',set(edges.u)|set(edges.v)==set(nodes.node_id))
    check('one_hectare_component_eligibility',np.array_equal(dest.primary_eligible,dest.area_m2>=10000))
    costs=gpd.read_parquet(c/'network_node_accessibility.parquet')
    check('reusable_node_costs_have_all_graph_nodes',set(costs.node_id)==set(nodes.node_id))
    check('node_cost_observed_scenario_monotone',(costs.primary_distance_m.fillna(np.inf)<=costs.observed_only_distance_m.fillna(np.inf)+1e-8).all())
    check('node_cost_all_size_scenario_monotone',(costs.all_sizes_distance_m.fillna(np.inf)<=costs.primary_distance_m.fillna(np.inf)+1e-8).all())
    check('entrance_parent_ids',set(entrances.destination_id)<=set(dest.destination_id))
    check('all_entrance_attachments_resolved',entrances.network_node_id.notna().all() if entrances.edge_id.isna().all() else ((entrances.network_node_id.notna())|entrances.edge_id.isin(edges.edge_id)).all())
    shapes=dest.set_index('destination_id').geometry
    inferred=entrances[entrances.evidence=='inferred_path_boundary_crossing']
    check('inferred_entries_on_source_boundaries',all(r.geometry.distance(shapes[r.destination_id].boundary)<.001 for r in inferred.itertuples()))
    observed=entrances[entrances.evidence.str.startswith('observed_')]
    check('observed_entries_have_original_osm_tags',observed.osm_node_id.notna().all()&observed.source_tags_json.notna().all())
    check('unique_city_cell_records',not pop.duplicated(['extraction_city_id','grid_id']).any())
    check('fragment_area_field_matches_geometry',np.allclose(pop.geometry_area_m2,pop.area,atol=.001))
    for col in ['population','households','poor_households','income_level_sum']+[n for n in source if n.startswith('age_') and n!='age_sum_minus_population']:
        check('source_count_unchanged:'+col,np.allclose(pop[col],source.loc[pop.grid_id,col].values,equal_nan=True))
        check('explicit_area_allocation:'+col,np.allclose(pop['allocated_'+col],pop[col]*pop.cell_fraction_in_city,equal_nan=True))
    for col in ['imputed_200m','imputed_1km']:
        check('imputation_preserved:'+col,np.array_equal(pop[col].values,source.loc[pop.grid_id,col].values))
    check('cross_city_fraction_no_double_allocation',(pop.groupby('grid_id').cell_fraction_in_city.sum()<=1+1e-8).all())
    check('observed_only_not_more_accessible',((pop.primary_distance_m.fillna(np.inf))<=(pop.observed_only_distance_m.fillna(np.inf))+.00001).all())
    check('all_sizes_not_less_accessible',((pop.all_sizes_distance_m.fillna(np.inf))<=(pop.primary_distance_m.fillna(np.inf))+.00001).all())
    check('five_minute_subset_of_ten',(~pop.primary_served_5min|pop.primary_served_10min).all())
    check('slow_speed_subset_of_normal',(~pop.primary_served_10min_slow_speed|pop.primary_served_10min).all())
    check('no_unattached_origin_claimed_served',not pop.loc[pop.snapped_edge_id.isna(),'primary_served_10min'].any())
    check('buffer_sufficient_for_eight_hundred_metre_routes',(pop.boundary_context_margin_m>800).all())
    check('no_cooling_class_dependency_in_population_output',not any('cooling' in col or 'category' in col for col in pop.columns))
    return {'checks':checks,'passed_count':sum(x['passed'] for x in checks),'failed_count':sum(not x['passed'] for x in checks)}

def verify_route_examples(phase1a,c,registry):
    """Use NetworkX's independent source-to-goal search and export actual route geometries."""
    edges=gpd.read_parquet(c/'walking_edges.parquet');lookup=edges.set_index('edge_id')
    entries=gpd.read_parquet(c/'entrances.parquet');eligible=entries[entries.primary_eligible]
    dest=gpd.read_parquet(c/'eligible_destinations.parquet').set_index('destination_id')
    origins=gpd.read_parquet(c/'population_origins.parquet');areas=gpd.read_parquet(phase1a/'global/study_areas.parquet')
    graph=nx.DiGraph();goal='GOAL';start='ORIGIN'
    def arc(u,v,cost,**attrs):
        if not graph.has_edge(u,v) or cost<graph[u][v]['cost']:graph.add_edge(u,v,cost=cost,**attrs)
    for e in edges.itertuples():
        if e.forward:arc(e.u,e.v,e.length_m,kind='network',edge_id=e.edge_id,backward=False)
        if e.backward:arc(e.v,e.u,e.length_m,kind='network',edge_id=e.edge_id,backward=True)
    on_edge={}
    for i,e in eligible.iterrows():
        if pd.notna(e.network_node_id):arc(int(e.network_node_id),goal,e.terminal_connector_m,kind='destination',entry=i)
        else:
            edge=lookup.loc[e.edge_id];f=e.edge_fraction
            if edge.forward:arc(int(edge.u),goal,f*edge.length_m+e.terminal_connector_m,kind='destination',entry=i)
            if edge.backward:arc(int(edge.v),goal,(1-f)*edge.length_m+e.terminal_connector_m,kind='destination',entry=i)
            on_edge.setdefault(e.edge_id,[]).append((i,e))
    rows=[];checks=[]
    for city in registry['cities']:
        code=str(city['insee']);local=origins[origins.extraction_city_id==code]
        candidates=[('outside_city_entrance',local[local.primary_served_10min&local.primary_outside_city_entrance.fillna(False)]),
          ('inferred_entries_change_access',local[local.primary_served_10min&~local.observed_only_served_10min]),
          ('tagged_entry_access',local[local.observed_only_served_10min])]
        used=set()
        for purpose,subset in candidates:
            subset=subset[~subset.grid_id.isin(used)]
            if subset.empty:continue
            origin=subset.iloc[0];used.add(origin.grid_id);edge=lookup.loc[origin.snapped_edge_id];f=origin.snap_fraction
            if start in graph:graph.remove_node(start)
            if edge.forward:arc(start,int(edge.v),origin.connector_length_m+(1-f)*edge.length_m,kind='origin')
            if edge.backward:arc(start,int(edge.u),origin.connector_length_m+f*edge.length_m,kind='origin')
            for idx,e in on_edge.get(origin.snapped_edge_id,[]):
                if (e.edge_fraction>=f and edge.forward) or (e.edge_fraction<=f and edge.backward):
                    arc(start,goal,origin.connector_length_m+abs(e.edge_fraction-f)*edge.length_m+e.terminal_connector_m,kind='direct',entry=idx)
            cost,path=nx.single_source_dijkstra(graph,start,target=goal,weight='cost')
            segments=[];projected=edge.geometry.interpolate(f,normalized=True)
            if origin.connector_length_m>1e-8:segments.append(LineString([origin.geometry,projected]))
            last_entry=None
            def partial(line,a,b):
                piece=substring(line,a,b,normalized=True)
                if piece.geom_type=='LineString' and piece.length>1e-8:segments.append(piece)
            for u,v in zip(path,path[1:]):
                data=graph[u][v];kind=data['kind']
                if kind=='network':
                    line=lookup.loc[data['edge_id']].geometry
                    segments.append(LineString(list(line.coords)[::-1]) if data['backward'] else line)
                elif kind=='origin':partial(edge.geometry,f,1. if v==edge.v else 0.)
                elif kind in ['destination','direct']:
                    idx=data['entry'];last_entry=entries.loc[idx]
                    if pd.isna(last_entry.network_node_id):
                        final_edge=lookup.loc[last_entry.edge_id]
                        partial(final_edge.geometry,f if kind=='direct' else 0. if u==final_edge.u else 1.,last_entry.edge_fraction)
                        end=final_edge.geometry.interpolate(last_entry.edge_fraction,normalized=True)
                        if end.distance(last_entry.geometry)>1e-8:segments.append(LineString([end,last_entry.geometry]))
                    if last_entry.boundary_gap_m>1e-8:
                        boundary=dest.loc[last_entry.destination_id].geometry.boundary
                        segments.append(LineString([last_entry.geometry,nearest_points(last_entry.geometry,boundary)[1]]))
            route=MultiLineString(segments)
            checks.append({'city_id':code,'grid_id':origin.grid_id,'purpose':purpose,'passed':bool(abs(cost-origin.primary_distance_m)<.001 and abs(route.length-cost)<.001),
              'independent_networkx_distance_m':cost,'reported_distance_m':origin.primary_distance_m,'geometry_length_m':route.length})
            rows.append({'city_id':code,'grid_id':origin.grid_id,'purpose':purpose,'distance_m':cost,
              'entrance_id':last_entry.entrance_id,'entrance_evidence':last_entry.evidence,'park_id':last_entry.park_id,
              'osm_node_path_json':json.dumps([int(n) for n in path if n not in [start,goal]]),'geometry':route})
    result=frame(rows,edges.crs);rp=c/'verified_route_examples.parquet';result.to_parquet(rp,index=False)
    return [rp],{'checks':checks,'passed_count':sum(x['passed'] for x in checks),'failed_count':sum(not x['passed'] for x in checks)}
