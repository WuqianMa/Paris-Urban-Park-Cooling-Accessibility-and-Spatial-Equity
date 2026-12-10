"""Conventional tagged pedestrian profile; original OSM nodes are the topology."""
from __future__ import annotations

from collections import Counter
import json
import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, Point
from park_harmonizer.common import frame

def access_allowed(tags,cfg,node=False):
    foot=tags.get('foot');access=tags.get('access')
    allowed=set(cfg['allowed_access'])
    if any(k.endswith(':conditional') and (k.startswith('foot') or k.startswith('oneway:foot')) for k in tags) or (not foot and tags.get('access:conditional')):return False,'conditional_access_unresolved'
    if tags.get('locked')=='yes':return False,'locked'
    if foot and foot not in allowed:return False,'explicit_foot_'+foot
    if not foot and access and access not in allowed:return False,'explicit_access_'+access
    if node:
        barrier=tags.get('barrier')
        if barrier and barrier not in cfg['passable_node_barriers'] and not foot:return False,'unverified_node_barrier_'+barrier
    return True,'explicit_foot_override' if foot and access and access not in allowed else 'allowed'

def way_profile(tags,cfg):
    h=tags.get('highway')
    if not h:return False,False,'not_highway'
    if h in cfg['forbidden_highways']:return False,False,'forbidden_highway_'+h
    if tags.get('area')=='yes':return False,False,'area_highway_not_a_route'
    if h not in cfg['default_highways'] and not (h in cfg['explicit_foot_only_highways'] and tags.get('foot') in cfg['allowed_access']):
        return False,False,'unsupported_or_foot_not_explicit_'+h
    allowed,reason=access_allowed(tags,cfg)
    if not allowed:return False,False,reason
    forward=tags.get('oneway:foot') not in ['-1','reverse'] and tags.get('foot:forward') in [None]+cfg['allowed_access']
    backward=tags.get('oneway:foot') not in ['yes','1','true'] and tags.get('foot:backward') in [None]+cfg['allowed_access']
    return forward,backward,reason

def surface_level(tags):
    return tags.get('layer','0'),tags.get('bridge','no') not in ['no','false','0'],tags.get('tunnel','no') not in ['no','false','0']

def passable_tagged_nodes(nodes,cfg):
    keep=[]
    for r in nodes.itertuples():
        tags=json.loads(r.tags_json);allowed,_=access_allowed(tags,cfg,node=True)
        if allowed and (tags.get('barrier') in cfg['passable_node_barriers'] or tags.get('entrance') not in [None,'no','emergency','service']):keep.append(r.Index)
    return nodes.loc[keep].copy()

def build_network(out,cfg,clock):
    ways=gpd.read_parquet(out/'source_ways.parquet');tagged=gpd.read_parquet(out/'source_tagged_nodes.parquet')
    node_tags={int(r.osm_node_id):json.loads(r.tags_json) for r in tagged.itertuples()}
    blocked_nodes={n:access_allowed(t,cfg,node=True)[1] for n,t in node_tags.items() if not access_allowed(t,cfg,node=True)[0]}
    rows=[];audit=[];counts=Counter()
    for row in ways.itertuples():
        tags=json.loads(row.tags_json);forward,backward,reason=way_profile(tags,cfg)
        if not forward and not backward:
            if tags.get('highway'):counts[reason]+=1;audit.append({'osm_way_id':row.osm_way_id,'reason':reason})
            continue
        ids=json.loads(row.node_ids_json);coords=list(row.geometry.coords);layer,bridge,tunnel=surface_level(tags)
        for i,(u,v) in enumerate(zip(ids,ids[1:])):
            if u==v or coords[i]==coords[i+1]:counts['zero_length_segments']+=1;continue
            if u in blocked_nodes or v in blocked_nodes:counts['blocked_node_segments']+=1;continue
            line=LineString([coords[i],coords[i+1]])
            rows.append({'edge_id':str(row.osm_way_id)+':'+str(i),'osm_way_id':row.osm_way_id,'u':u,'v':v,
              'forward':forward,'backward':backward,'length_m':line.length,'highway':tags['highway'],
              'foot':tags.get('foot'),'access':tags.get('access'),'opening_hours':tags.get('opening_hours'),
              'layer':layer,'bridge':bridge,'tunnel':tunnel,'source_oneway_vehicle':tags.get('oneway'),
              'source_oneway_foot':tags.get('oneway:foot'),'access_basis':reason,'geometry':line})
    edges=frame(rows,ways.crs)
    barriers=ways[ways.tags_json.map(lambda s:json.loads(s).get('barrier') in cfg['blocking_linear_barriers'])].copy()
    gates=passable_tagged_nodes(tagged,cfg);gate_tree=shapely.STRtree(gates.geometry.values) if len(gates) else None
    rejected=set()
    if len(barriers):
        tree=shapely.STRtree(barriers.geometry.values);pairs=tree.query(edges.geometry.values,predicate='intersects')
        for i,j in zip(*pairs):
            edge=edges.iloc[i];btags=json.loads(barriers.iloc[j].tags_json)
            if edge.bridge or edge.tunnel or edge.layer!=btags.get('layer','0'):continue
            intersection=edge.geometry.intersection(barriers.geometry.iloc[j])
            if intersection.is_empty:continue
            if gate_tree is not None:
                # All intersections must be close to a mapped passable gate, not just one.
                if intersection.geom_type in ['Point','MultiPoint']:
                    points=[intersection] if intersection.geom_type=='Point' else list(intersection.geoms)
                    if all(p.distance(gates.geometry.iloc[gate_tree.nearest(p)])<=cfg['gate_gap_tolerance_m'] for p in points):continue
                else:
                    covered=gates.geometry.iloc[gate_tree.query(intersection.buffer(cfg['gate_gap_tolerance_m']))].buffer(cfg['gate_gap_tolerance_m']).union_all()
                    if intersection.difference(covered).is_empty:continue
            rejected.add(i)
    if rejected:
        for i in sorted(rejected):audit.append({'osm_way_id':int(edges.iloc[i].osm_way_id),'edge_id':edges.iloc[i].edge_id,'reason':'mapped_linear_barrier_without_passage'})
        edges=edges.drop(index=sorted(rejected)).reset_index(drop=True)
    counts['mapped_linear_barrier_segments_excluded']=len(rejected)
    restrictions=json.loads((out/'source_foot_restrictions.json').read_text())
    relevant=[r for r in restrictions if any(m['type']=='w' and m['ref'] in set(edges.osm_way_id) for m in r['members'])]
    # Explicit pedestrian turn relations need arrival-way state. Never silently ignore them.
    if relevant:raise ValueError('Explicit pedestrian turn restriction requires stateful adapter: '+str([r['osm_relation_id'] for r in relevant]))
    graph=nx.Graph();locations={}
    for r in edges.itertuples():
        graph.add_edge(r.u,r.v);locations[r.u]=r.geometry.coords[0];locations[r.v]=r.geometry.coords[-1]
    components=sorted(nx.connected_components(graph),key=len,reverse=True)
    comp={n:i for i,ns in enumerate(components) for n in ns}
    nodes=frame([{'node_id':n,'component_id':comp[n],'degree':graph.degree(n),'geometry':Point(xy)} for n,xy in locations.items()],ways.crs)
    edges['component_id']=edges.u.map(comp)
    ep=out/'walking_edges.parquet';np_=out/'walking_nodes.parquet';ap=out/'restriction_audit.csv';vp=out/'network_validation.json'
    edges.to_parquet(ep,index=False);nodes.to_parquet(np_,index=False);pd.DataFrame(audit).to_csv(ap,index=False)
    result={'nodes':len(nodes),'physical_segments':len(edges),'directed_arcs':int(edges.forward.sum()+edges.backward.sum()),
      'weak_components':len(components),'largest_component_nodes':len(components[0]),'component_sizes':list(map(len,components)),
      'excluded_counts':dict(counts),'blocked_tagged_nodes':len(blocked_nodes),'passable_tagged_gate_or_entrance_nodes':len(gates),
      'relevant_explicit_foot_turn_restrictions':len(relevant),'regional_explicit_foot_turn_restrictions':len(restrictions),
      'policy':'Vehicle oneway ignored; oneway:foot and directional foot enforced; mode-specific foot overrides generic access; unknown conditional access excluded. No geometric junctions invented at grade-separated crossings.',
      'checks':{'all_lengths_positive':bool((edges.length_m>0).all()),'no_missing_endpoints':set(edges.u)|set(edges.v)==set(nodes.node_id),
        'no_forbidden_highway':not edges.highway.isin(cfg['forbidden_highways']).any(),
        'no_blocked_node_endpoints':not ((set(edges.u)|set(edges.v))&set(blocked_nodes)),
        'unique_physical_segment_ids':edges.edge_id.is_unique}}
    vp.write_text(json.dumps(result,indent=2)+'\n')
    if not all(result['checks'].values()):raise ValueError('Network invariant failed')
    return [ep,np_,ap,vp],{k:result[k] for k in ['nodes','physical_segments','directed_arcs','weak_components','largest_component_nodes']}
