"""Use cached all-size conventional costs; compute changed target fields only."""
import math
import geopandas as gpd
import numpy as np
import pandas as pd
from park_analysis.accessibility import reverse_adjacency,route_field,distance_from_position
from park_equity.routing import cached_field

def distances(c,out,clock):
    components=gpd.read_parquet(out/'destination_cooling.parquet')
    edges=gpd.read_parquet(c/'walking_edges.parquet');lookup=edges.set_index('edge_id',drop=False)
    entries=gpd.read_parquet(c/'entrances.parquet');origins=gpd.read_parquet(c/'population_origins.parquet')
    nodes=gpd.read_parquet(c/'network_node_accessibility.parquet');reverse=None;rows=[]
    node_out=nodes[['node_id','component_id','geometry']].copy();computed=0
    for evidence in ['tagged_and_inferred','tagged_only']:
        available=entries if evidence=='tagged_and_inferred' else entries[entries.evidence.str.startswith('observed_')]
        known={}
        for case in 'ABCX':
            target=set(components.loc[components['case_'+case],'destination_id']);subset=available[available.destination_id.isin(target)]
            key=tuple(sorted(subset.entrance_id));reused=case=='A' and evidence=='tagged_and_inferred'
            if reused:field=cached_field(nodes,available,'all_sizes');basis='reused_phase1c_all_sizes_A'
            elif key in known:field=known[key];basis='identical_target_subset'
            else:
                if reverse is None:reverse=reverse_adjacency(edges)
                with clock.stage('route_subset:'+evidence+':'+case):field=route_field(edges,subset,reverse)
                computed+=1;basis='new_subset_on_accepted_cached_edges'
            known[key]=field
            node_out[evidence+'_'+case+'_distance_m']=node_out.node_id.map(field[0])
            node_out[evidence+'_'+case+'_entrance_id']=node_out.node_id.map(field[1]).map(entries.entrance_id.to_dict())
            for o in origins.itertuples():
                if reused:
                    d=o.all_sizes_distance_m;eid=o.all_sizes_entrance_id;d=float(d) if pd.notna(d) else None
                elif pd.isna(o.snapped_edge_id):d=None;eid=None
                else:
                    d,idx=distance_from_position(lookup.loc[o.snapped_edge_id],o.snap_fraction,field)
                    if math.isfinite(d):d+=o.connector_length_m;eid=entries.loc[idx,'entrance_id']
                    else:d=None;eid=None
                rows.append({'city_id':o.extraction_city_id,'grid_id':o.grid_id,'entrance_scenario':evidence,'case':case,
                  'distance_m':d,'entrance_id':eid,'routing_basis':basis,'distance_context_valid':bool(d is not None and d<o.boundary_context_margin_m),
                  'origin_attachment_status':o.origin_attachment_status,'snapped_edge_id':o.snapped_edge_id,
                  'connector_length_m':o.connector_length_m,'boundary_context_margin_m':o.boundary_context_margin_m})
    dp=out/'grid_distances.parquet';np_=out/'node_distances.parquet'
    pd.DataFrame(rows).to_parquet(dp,index=False);node_out.to_parquet(np_,index=False)
    return [dp,np_],{'new_target_fields':computed,'conventional_all_sizes_cached':True,'graph_rebuilt':False,'origins_resnapped':False}
