"""Reuse accepted graph/origins and A distances; route only distinct target subsets."""
import math
import geopandas as gpd
import numpy as np
import pandas as pd
from park_analysis.accessibility import reverse_adjacency, route_field, distance_from_position

def cached_field(nodes,entries,prefix):
    ids=entries.entrance_id.to_dict();reverse_ids={v:k for k,v in ids.items()}
    good=nodes[prefix+'_distance_m'].notna()
    costs=dict(zip(nodes.loc[good,'node_id'],nodes.loc[good,prefix+'_distance_m']))
    roots={n:reverse_ids[e] for n,e in zip(nodes.loc[good,'node_id'],nodes.loc[good,prefix+'_entrance_id'])}
    on_edge={}
    for i,e in entries[entries.network_node_id.isna()].iterrows():
        on_edge.setdefault(e.edge_id,[]).append((e.edge_fraction,e.terminal_connector_m,i))
    return costs,roots,on_edge

def compute_distances(phase1c,out,clock):
    components=gpd.read_parquet(out/'destination_cooling.parquet')
    edges=gpd.read_parquet(phase1c/'walking_edges.parquet');edge_lookup=edges.set_index('edge_id',drop=False)
    entries=gpd.read_parquet(phase1c/'entrances.parquet');entries=entries[entries.primary_eligible].copy()
    origins=gpd.read_parquet(phase1c/'population_origins.parquet')
    nodes=gpd.read_parquet(phase1c/'network_node_accessibility.parquet')
    reverse=None;rows=[];node_output=nodes[['node_id','component_id','geometry']].copy()
    computed=0;aliases=[]
    for evidence,prefix in [('tagged_and_inferred','primary'),('tagged_only','observed_only')]:
        available=entries if evidence=='tagged_and_inferred' else entries[entries.evidence.str.startswith('observed_')]
        fields={};known_sets={};base=cached_field(nodes,available,prefix)
        for case in 'ABCX':
            target=set(components.loc[components['case_'+case],'destination_id'])
            subset=available[available.destination_id.isin(target)]
            key=tuple(sorted(subset.entrance_id))
            if case=='A':field=base;basis='reused_phase1c_A_node_costs'
            elif key in known_sets:field=fields[known_sets[key]];basis='reused_identical_entry_subset:'+known_sets[key];aliases.append(evidence+':'+case)
            else:
                if reverse is None:reverse=reverse_adjacency(edges)
                with clock.stage('route_subset:'+evidence+':'+case):field=route_field(edges,subset,reverse)
                computed+=1;basis='new_destination_subset_on_unchanged_graph'
            fields[case]=field;known_sets[key]=case
            node_output[evidence+'_'+case+'_distance_m']=node_output.node_id.map(field[0])
            node_output[evidence+'_'+case+'_entrance_id']=node_output.node_id.map(field[1]).map(entries.entrance_id.to_dict())
            for o in origins.itertuples():
                if case=='A':
                    distance=getattr(o,prefix+'_distance_m');entry_id=getattr(o,prefix+'_entrance_id')
                    distance=float(distance) if pd.notna(distance) else None
                elif pd.isna(o.snapped_edge_id):distance=None;entry_id=None
                else:
                    distance,idx=distance_from_position(edge_lookup.loc[o.snapped_edge_id],o.snap_fraction,field)
                    if math.isfinite(distance):distance+=o.connector_length_m;entry_id=entries.loc[idx,'entrance_id']
                    else:distance=None;entry_id=None
                rows.append({'city_id':o.extraction_city_id,'grid_id':o.grid_id,'entrance_scenario':evidence,'case':case,
                  'distance_m':distance,'entrance_id':entry_id,'routing_basis':basis,
                  'distance_context_valid':bool(distance is not None and distance<o.boundary_context_margin_m),
                  'origin_attachment_status':o.origin_attachment_status,'snapped_edge_id':o.snapped_edge_id,
                  'connector_length_m':o.connector_length_m,'boundary_context_margin_m':o.boundary_context_margin_m})
    distances=pd.DataFrame(rows);dp=out/'grid_distances.parquet';np_=out/'node_distances.parquet'
    distances.to_parquet(dp,index=False);node_output.to_parquet(np_,index=False)
    return [dp,np_],{'new_target_fields_computed':computed,'identical_subsets_reused':aliases,
      'A_cached_distances_reused':True,'origin_resnapping':False,'walking_graph_rebuilt':False,
      'speed_dependent_routing':False,'distance_records':len(distances)}
