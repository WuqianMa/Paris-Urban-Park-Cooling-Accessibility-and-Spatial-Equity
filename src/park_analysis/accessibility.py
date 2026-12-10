"""Conventional distance-to-public-space routing, separate from cooling classes."""
from __future__ import annotations

from collections import defaultdict
import heapq
import json
import math
import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points
from park_harmonizer.common import frame, geometry_key
from .walking import access_allowed, surface_level

def destinations(parts,parks,cfg):
    eligible=parts[parts.opening_status.isin(cfg['eligible_opening_statuses'])&parts.fee_status.isin(cfg['eligible_fee_statuses'])]
    names=parks.set_index('park_id').names_json.to_dict();rows=[]
    for pid,group in eligible.groupby('park_id',sort=True):
        union=group.geometry.union_all()
        for component in shapely.get_parts(union):
            if component.area<=0:continue
            rows.append({'destination_id':pid+':'+geometry_key(component)[:20],'park_id':pid,'names_json':names[pid],
              'area_m2':component.area,'primary_eligible':component.area>=cfg['minimum_connected_space_area_m2'],
              'eligibility':'source_open_free; minimum applies to connected polygon, not sum of disconnected patches',
              'geometry':component})
    return frame(rows,parts.crs)

class ObstacleChecker:
    def __init__(self,ways,tagged,cfg):
        self.cfg=cfg;rows=[];passages=[]
        for r in ways.itertuples():
            t=json.loads(r.tags_json);layer,bridge,tunnel=surface_level(t)
            if layer!='0' or bridge or tunnel:continue
            kind='fence' if t.get('barrier') in cfg['blocking_linear_barriers'] else 'water_or_rail' if t.get('waterway') in ['river','canal'] or t.get('railway') in ['rail','light_rail'] else 'motorway' if t.get('highway') in cfg['forbidden_highways'][:4] else None
            if kind:rows.append((r.geometry,kind))
        self.geoms=[r[0] for r in rows];self.kinds=[r[1] for r in rows];self.tree=shapely.STRtree(self.geoms)
        for r in tagged.itertuples():
            t=json.loads(r.tags_json)
            if access_allowed(t,cfg,node=True)[0] and (t.get('barrier') in cfg['passable_node_barriers'] or t.get('railway')=='level_crossing'):
                passages.append(r.geometry)
        self.passages=passages;self.gates=shapely.STRtree(passages) if passages else None
    def clear(self,line):
        if line.length<1e-7:return True
        for i in self.tree.query(line,predicate='intersects'):
            inter=line.intersection(self.geoms[i])
            if inter.is_empty:continue
            points=[inter] if inter.geom_type=='Point' else list(inter.geoms) if inter.geom_type=='MultiPoint' else []
            if points and self.gates is not None and all(p.distance(self.passages[self.gates.nearest(p)])<=self.cfg['gate_gap_tolerance_m'] for p in points):continue
            return False
        return True

def point_crossings(intersection):
    if intersection.is_empty:return []
    if intersection.geom_type=='Point':return [intersection]
    if intersection.geom_type in ['MultiPoint','GeometryCollection']:
        return [p for child in intersection.geoms for p in point_crossings(child)]
    # A path lying on a boundary is not itself evidence of entering the park.
    return []

def identify_entrances(dest,edges,nodes,tagged,cfg,checker):
    graph_nodes=nodes.set_index('node_id');tree=shapely.STRtree(edges.geometry.values)
    known=[];all_tagged=[]
    for r in tagged.itertuples():
        t=json.loads(r.tags_json)
        if not access_allowed(t,cfg,node=True)[0]:continue
        if t.get('barrier') in cfg['entrance_barrier_types']:
            known.append(r.Index)
        if t.get('barrier') in cfg['entrance_barrier_types'] or t.get('entrance') not in [None,'no','emergency','service']:
            all_tagged.append(r.Index)
    gates=tagged.loc[known];gate_tree=shapely.STRtree(gates.geometry.values)
    marked=tagged.loc[all_tagged];marked_tree=shapely.STRtree(marked.geometry.values)
    rows=[];rejected=[]
    for d in dest.itertuples():
        boundary=d.geometry.boundary;observed=[]
        for j in gate_tree.query(boundary.buffer(cfg['observed_entrance_boundary_tolerance_m']),predicate='intersects'):
            g=gates.iloc[j];point=g.geometry;gap=point.distance(boundary)
            if gap>cfg['observed_entrance_boundary_tolerance_m']:continue
            boundary_point=nearest_points(point,boundary)[1]
            terminal=LineString([point,boundary_point])
            if not checker.clear(terminal):rejected.append({'destination_id':d.destination_id,'osm_node_id':int(g.osm_node_id),'reason':'terminal_connector_blocked'});continue
            node=int(g.osm_node_id);edge_id=None;fraction=None;snap=0.
            if node not in graph_nodes.index:
                candidates=tree.query(point.buffer(cfg['observed_entrance_snap_m']))
                candidates=sorted(candidates,key=lambda i:point.distance(edges.geometry.iloc[i]))
                match=None
                for i in candidates:
                    edge=edges.iloc[i];projected=edge.geometry.interpolate(edge.geometry.project(point))
                    if projected.distance(point)<=cfg['observed_entrance_snap_m'] and checker.clear(LineString([point,projected])):
                        match=i;break
                if match is None:rejected.append({'destination_id':d.destination_id,'osm_node_id':node,'reason':'no_valid_network_attachment'});continue
                edge=edges.iloc[match];fraction=edge.geometry.project(point)/edge.length_m;edge_id=edge.edge_id
                snap=point.distance(edge.geometry);node=None
            rows.append({'destination_id':d.destination_id,'park_id':d.park_id,'primary_eligible':d.primary_eligible,
              'evidence':'observed_osm_gate_tag','osm_node_id':int(g.osm_node_id),'source_tags_json':g.tags_json,
              'park_association':'inferred_by_boundary_proximity; not field verified','boundary_gap_m':gap,
              'terminal_connector_m':gap+snap,'network_node_id':node,'edge_id':edge_id,'edge_fraction':fraction,
              'network_snap_m':snap,'geometry':point})
            observed.append(point)
        for i in tree.query(boundary,predicate='intersects'):
            edge=edges.iloc[i]
            if edge.geometry.intersection(d.geometry.buffer(-1e-6)).length<=1e-6:continue
            for point in point_crossings(edge.geometry.intersection(boundary)):
                if any(point.distance(p)<=cfg['observed_entrance_snap_m'] for p in observed):continue
                evidence='inferred_path_boundary_crossing';osm_id=None;tags=None
                hits=marked_tree.query(point.buffer(cfg['observed_entrance_snap_m']))
                if len(hits):
                    j=min(hits,key=lambda k:point.distance(marked.geometry.iloc[k]));g=marked.iloc[j]
                    if point.distance(g.geometry)<=cfg['observed_entrance_snap_m']:
                        evidence='observed_osm_entrance_tag_near_crossing';osm_id=int(g.osm_node_id);tags=g.tags_json
                rows.append({'destination_id':d.destination_id,'park_id':d.park_id,'primary_eligible':d.primary_eligible,
                  'evidence':evidence,'osm_node_id':osm_id,'source_tags_json':tags,
                  'park_association':'inferred_boundary_intersection; not field verified','boundary_gap_m':0.,
                  'terminal_connector_m':0.,'network_node_id':None,'edge_id':edge.edge_id,
                  'edge_fraction':edge.geometry.project(point)/edge.length_m,'network_snap_m':0.,'geometry':point})
    result=frame(rows,edges.crs)
    result['position_key']=result.geometry.map(lambda p:f'{p.x:.3f}:{p.y:.3f}')
    result=result.drop_duplicates(['destination_id','position_key','evidence']).drop(columns='position_key').reset_index(drop=True)
    result['osm_node_id']=result.osm_node_id.astype('Int64');result['network_node_id']=result.network_node_id.astype('Int64')
    result['entrance_id']=['entry:'+str(i) for i in range(len(result))]
    return result,pd.DataFrame(rejected)

def reverse_adjacency(edges):
    reverse=defaultdict(list)
    for e in edges.itertuples():
        if e.forward:reverse[e.v].append((e.u,e.length_m))
        if e.backward:reverse[e.u].append((e.v,e.length_m))
    return reverse

def route_field(edges,entrances,reverse):
    """Virtual edge positions seed endpoint costs; preserve explicit walking direction."""
    lookup=edges.set_index('edge_id');dist={};root={};queue=[];on_edge=defaultdict(list)
    def seed(n,cost,entry):
        if cost<dist.get(n,float('inf')):
            dist[n]=cost;root[n]=entry;heapq.heappush(queue,(cost,n,entry))
    for i,e in entrances.iterrows():
        terminal=e.terminal_connector_m
        if pd.notna(e.network_node_id):seed(int(e.network_node_id),terminal,i)
        else:
            edge=lookup.loc[e.edge_id];f=e.edge_fraction
            if edge.forward:seed(int(edge.u),terminal+f*edge.length_m,i)
            if edge.backward:seed(int(edge.v),terminal+(1-f)*edge.length_m,i)
            on_edge[e.edge_id].append((f,terminal,i))
    while queue:
        cost,node,entry=heapq.heappop(queue)
        if cost!=dist.get(node) or entry!=root.get(node):continue
        for previous,length in reverse.get(node,[]):
            candidate=cost+length
            if candidate<dist.get(previous,float('inf')):
                dist[previous]=candidate;root[previous]=entry;heapq.heappush(queue,(candidate,previous,entry))
    return dist,root,on_edge

def distance_from_position(edge,f,field):
    distances,roots,on_edge=field;candidates=[]
    if edge.forward and edge.v in distances:candidates.append(((1-f)*edge.length_m+distances[edge.v],roots[edge.v]))
    if edge.backward and edge.u in distances:candidates.append((f*edge.length_m+distances[edge.u],roots[edge.u]))
    for dest_f,terminal,entry in on_edge.get(edge.edge_id,[]):
        if (dest_f>=f and edge.forward) or (dest_f<=f and edge.backward):candidates.append((abs(dest_f-f)*edge.length_m+terminal,entry))
    return min(candidates) if candidates else (float('inf'),None)

def attach_origin(point,edges,tree,checker,cfg):
    hits=tree.query(point.buffer(cfg['origin_snap_limit_m']))
    hits=sorted(hits,key=lambda i:point.distance(edges.geometry.iloc[i]))
    tested=0
    for i in hits:
        e=edges.iloc[i]
        if e.bridge or e.tunnel or e.layer!='0':continue
        distance=point.distance(e.geometry)
        if distance>cfg['origin_snap_limit_m']:continue
        tested+=1
        if tested>cfg['origin_candidate_count_limit']:break
        fraction=e.geometry.project(point)/e.length_m;projected=e.geometry.interpolate(fraction,normalized=True)
        connector=LineString([point,projected])
        if checker.clear(connector):return i,fraction,distance,connector,'attached_with_model_connector'
    return None,None,None,None,'no_unblocked_surface_attachment_within_limit'

def allocate_population(population,boundary,code,rule):
    """Explicit uniform-density assumption; preserve unallocated source values alongside it."""
    if rule!='uniform_within_native_cell_area_interpolation':raise ValueError('Unsupported population allocation rule')
    cells=population[population.intersects(boundary)].copy();cells['source_cell_area_m2']=cells.area
    cells.geometry=cells.geometry.intersection(boundary);cells=cells[cells.area>1e-8].copy()
    cells['geometry_area_m2']=cells.area;cells['intersection_area_m2']=cells.area
    cells['cell_fraction_in_city']=(cells.area/cells.source_cell_area_m2).clip(0,1)
    cells['extraction_city_id']=code;cells['allocation_rule']=rule
    count_columns=['population','households','poor_households','income_level_sum']+[c for c in population if c.startswith('age_') and c!='age_sum_minus_population']
    for col in count_columns:cells['allocated_'+col]=cells[col]*cells.cell_fraction_in_city
    return cells

def assess_accessibility(root,phase1a,out,cfg,registry,clock):
    net=cfg['network'];access=cfg['accessibility']
    edges=gpd.read_parquet(out/'walking_edges.parquet');nodes=gpd.read_parquet(out/'walking_nodes.parquet')
    tagged=gpd.read_parquet(out/'source_tagged_nodes.parquet');ways=gpd.read_parquet(out/'source_ways.parquet')
    parks=gpd.read_parquet(phase1a/'global/parks.parquet');parts=gpd.read_parquet(phase1a/'global/park_parts.parquet')
    areas=gpd.read_parquet(phase1a/'global/study_areas.parquet');buffers=gpd.read_parquet(phase1a/'global/study_buffers.parquet')
    population=gpd.read_parquet(phase1a/'global/population_grids.parquet')
    with clock.stage('eligible_spaces_and_entrances'):
        dest=destinations(parts,parks,access);checker=ObstacleChecker(ways,tagged,net)
        entrances,rejected=identify_entrances(dest,edges,nodes,tagged,net,checker)
        dest['in_preparation_extent']=dest.intersects(buffers.geometry.union_all())
        dest['entrance_count']=dest.destination_id.map(entrances.groupby('destination_id').size()).fillna(0).astype(int)
        dest['observed_tagged_entrance_count']=dest.destination_id.map(entrances[entrances.evidence.str.startswith('observed_')].groupby('destination_id').size()).fillna(0).astype(int)
    files=[]
    for name,g in [('eligible_destinations',dest),('entrances',entrances)]:
        path=out/(name+'.parquet');g.to_parquet(path,index=False);files.append(path)
    path=out/'rejected_entrance_candidates.csv';rejected.to_csv(path,index=False);files.append(path)
    with clock.stage('multi_source_routing'):
        reverse=reverse_adjacency(edges)
        subsets={'primary':entrances[entrances.primary_eligible],
          'observed_only':entrances[entrances.primary_eligible&entrances.evidence.str.startswith('observed_')],
          'all_sizes':entrances}
        fields={name:route_field(edges,subset,reverse) for name,subset in subsets.items()}
    node_costs=nodes[['node_id','component_id','geometry']].copy()
    for name,(costs,roots,_) in fields.items():
        node_costs[name+'_distance_m']=node_costs.node_id.map(costs)
        node_costs[name+'_entrance_id']=node_costs.node_id.map(roots).map(entrances.entrance_id.to_dict())
    path=out/'network_node_accessibility.parquet';node_costs.to_parquet(path,index=False);files.append(path)
    tree=shapely.STRtree(edges.geometry.values);all_origins=[];all_fragments=[];connectors=[];summary={}
    for city in registry['cities']:
        code=str(city['insee'])
        with clock.stage('city:'+code+':accessibility') as benchmark:
            boundary=areas[(areas.authority_code==code)&(areas.admin_level=='municipality')].geometry.iloc[0]
            buffer=buffers[buffers.city_id==code].geometry.iloc[0]
            parks_intersecting_city=set(parks.loc[parks.intersects(boundary),'park_id'])
            cells=allocate_population(population,boundary,code,access['population_allocation'])
            records=[]
            for row in cells.itertuples():
                point=row.geometry.representative_point();i,f,connector_m,connector,state=attach_origin(point,edges,tree,checker,net)
                record={'grid_id':row.grid_id,'extraction_city_id':code,'allocation_rule':access['population_allocation'],
                  'cell_fraction_in_city':row.cell_fraction_in_city,'population':row.population,'allocated_population':row.allocated_population,
                  'imputed_200m':row.imputed_200m,'imputed_1km':row.imputed_1km,'origin_model':access['origin'],
                  'origin_attachment_status':state,'connector_length_m':connector_m,'snapped_edge_id':None,
                  'snap_fraction':f,'component_id':None,'boundary_context_margin_m':point.distance(buffer.boundary),'geometry':point}
                for name,field in fields.items():
                    distance,entry=(float('inf'),None) if i is None else distance_from_position(edges.iloc[i],f,field)
                    if math.isfinite(distance):distance+=connector_m
                    record[name+'_distance_m']=distance if math.isfinite(distance) else None
                    record[name+'_entrance_id']=entrances.iloc[entry].entrance_id if entry is not None else None
                    record[name+'_park_id']=entrances.iloc[entry].park_id if entry is not None else None
                    record[name+'_outside_city_entrance']=bool(not boundary.covers(entrances.geometry.iloc[entry])) if entry is not None else None
                    record[name+'_park_buffer_only']=entrances.iloc[entry].park_id not in parks_intersecting_city if entry is not None else None
                    for minutes in access['thresholds_minutes']:
                        record[f'{name}_served_{minutes}min']=bool(distance<minutes*access['walking_speed_kmh']*1000/60)
                    if name=='primary':
                        record['primary_served_10min_slow_speed']=bool(distance<access['primary_minutes']*access['sensitivity_speed_kmh']*1000/60)
                        record['primary_entrance_evidence']=entrances.iloc[entry].evidence if entry is not None else None
                if i is not None:
                    record['snapped_edge_id']=edges.iloc[i].edge_id;record['component_id']=int(edges.iloc[i].component_id)
                    connectors.append({'grid_id':row.grid_id,'extraction_city_id':code,'length_m':connector_m,'geometry':connector})
                records.append(record)
            origins=frame(records,areas.crs)
            metrics=origins.drop(columns=['geometry','population','allocated_population','imputed_200m','imputed_1km','allocation_rule','cell_fraction_in_city'])
            cells=cells.merge(metrics,on=['grid_id','extraction_city_id'],validate='one_to_one')
            all_origins.append(origins);all_fragments.append(cells)
            denominator=float(cells.allocated_population.sum());imputed=cells.imputed_200m.fillna(False)
            city_dest=dest[dest.intersects(boundary)];local_dest=dest[dest.intersects(buffer)]
            values={'allocated_fiscal_population_model':denominator,'cells':len(cells),'imputed_cells':int(imputed.sum()),
              'imputed_allocated_population':float(cells.loc[imputed,'allocated_population'].sum()),
              'unattached_cells':int(origins.snapped_edge_id.isna().sum()),
              'unattached_allocated_population':float(cells.loc[cells.snapped_edge_id.isna(),'allocated_population'].sum()),
              'public_free_components_intersecting_city':len(city_dest),'primary_components_intersecting_city':int(city_dest.primary_eligible.sum()),
              'primary_components_in_buffer':int(local_dest.primary_eligible.sum()),
              'entrance_evidence_counts_in_buffer':entrances[entrances.intersects(buffer)].evidence.value_counts().to_dict(),
              'network_extent_sufficient_for_threshold':bool((origins.boundary_context_margin_m>access['primary_minutes']*access['walking_speed_kmh']*1000/60).all())}
            for col in [c for c in cells if '_served_' in c]:
                count=float(cells.loc[cells[col],'allocated_population'].sum());values[col]={'population_model':count,'share':count/denominator if denominator else None}
            served=cells.primary_served_10min
            values['served_via_outside_city_entrance_population']=float(cells.loc[served&cells.primary_outside_city_entrance.fillna(False),'allocated_population'].sum())
            values['served_by_park_entirely_outside_city_population']=float(cells.loc[served&cells.primary_park_buffer_only.fillna(False),'allocated_population'].sum())
            values['no_primary_route_in_graph_allocated_population']=float(cells.loc[cells.primary_distance_m.isna(),'allocated_population'].sum())
            summary[code]=values;benchmark['cells']=len(cells)
    for name,g in [('population_accessibility',gpd.GeoDataFrame(pd.concat(all_fragments,ignore_index=True),crs=areas.crs)),
      ('population_origins',gpd.GeoDataFrame(pd.concat(all_origins,ignore_index=True),crs=areas.crs)),('origin_connectors',frame(connectors,areas.crs))]:
        path=out/(name+'.parquet');g.to_parquet(path,index=False);files.append(path)
    validation={'city_summary':summary,'destination_components':len(dest),'primary_destination_components':int(dest.primary_eligible.sum()),
      'entrances':len(entrances),'entrance_evidence_counts':entrances.evidence.value_counts().to_dict(),
      'rejected_observed_gate_candidates':len(rejected),'primary_components_without_entrances':int((~dest[dest.primary_eligible].destination_id.isin(entrances.destination_id)).sum()),
      'primary_components_without_entrances_in_preparation_extent':int((dest.primary_eligible&dest.in_preparation_extent&(dest.entrance_count==0)).sum()),
      'limitations':['Observed means an OSM tag, not a field audit. Park association and short terminal connections are inferred.',
        'Inferred path crossings are a mapped-access scenario, not confirmed gates. Observed-only results are supplied separately.',
        'Daytime static access; opening-hours, signal delays, slopes, wheelchair suitability and actual residential entrances are not modeled.',
        'Source missing/disconnected routes are not evidence of physical absence of public access.',
        'Population is area-interpolated fiscal population at fragment representative points; these are not official municipal totals.']}
    path=out/'accessibility_summary.json';path.write_text(json.dumps(validation,indent=2)+'\n');files.append(path)
    return files,{'cities':len(summary),'destination_components':len(dest),'entrances':len(entrances),'population_fragments':sum(len(f) for f in all_fragments)}
