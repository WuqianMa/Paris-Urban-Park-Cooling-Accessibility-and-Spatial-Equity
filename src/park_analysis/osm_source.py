"""One cached pass over the already acquired PBF; preserve source topology/tags."""
from __future__ import annotations

from collections import Counter
import json
import geopandas as gpd
import osmium
import pandas as pd
from pyproj import Transformer
import shapely
from shapely.geometry import LineString, Point, Polygon
from park_harmonizer.common import frame, json_text

class Extract(osmium.SimpleHandler):
    def __init__(self,aoi,crs):
        super().__init__();self.aoi=aoi;self.project=Transformer.from_crs(4326,crs,always_xy=True).transform
        self.bbox=gpd.GeoSeries([aoi],crs=crs).to_crs(4326).total_bounds
        self.ways=[];self.nodes=[];self.restrictions=[];self.counts=Counter()
        shapely.prepare(self.aoi)
    def node(self,n):
        self.counts['nodes_scanned']+=1
        if not n.location.valid():return
        x,y=n.location.lon,n.location.lat
        if not (self.bbox[0]<=x<=self.bbox[2] and self.bbox[1]<=y<=self.bbox[3]):return
        if not (n.tags.get('barrier') or n.tags.get('entrance') or n.tags.get('foot') or n.tags.get('access') or n.tags.get('foot:conditional') or n.tags.get('access:conditional') or n.tags.get('crossing') or n.tags.get('railway')=='level_crossing'):return
        point=Point(*self.project(x,y))
        if not self.aoi.covers(point):return
        self.nodes.append({'osm_node_id':n.id,'tags_json':json_text(dict(n.tags)),'geometry':point})
    def way(self,w):
        self.counts['ways_scanned']+=1
        if not (w.tags.get('highway') or w.tags.get('barrier') or w.tags.get('waterway') in ['river','canal'] or w.tags.get('railway') in ['rail','light_rail']):return
        if len(w.nodes)<2:return
        if not all(n.location.valid() for n in w.nodes):self.counts['invalid_way_locations']+=1;return
        xs=[n.lon for n in w.nodes];ys=[n.lat for n in w.nodes]
        if max(xs)<self.bbox[0] or min(xs)>self.bbox[2] or max(ys)<self.bbox[1] or min(ys)>self.bbox[3]:return
        xx,yy=self.project(xs,ys);line=LineString(zip(xx,yy))
        if not self.aoi.intersects(line):return
        self.ways.append({'osm_way_id':w.id,'node_ids_json':json.dumps([n.ref for n in w.nodes]),
          'tags_json':json_text(dict(w.tags)),'geometry':line})
    def relation(self,r):
        self.counts['relations_scanned']+=1
        if r.tags.get('type') in ['restriction','restriction:foot'] and (r.tags.get('type')=='restriction:foot' or any(k.startswith('restriction:foot') for k,v in r.tags)):
            self.restrictions.append({'osm_relation_id':r.id,'tags':dict(r.tags),
              'members':[{'type':m.type,'ref':m.ref,'role':m.role} for m in r.members]})

def extract_osm(root,pbf,aoi,out,crs):
    handler=Extract(aoi,crs);handler.apply_file(str(pbf),locations=True,idx='flex_mem')
    out.mkdir(parents=True,exist_ok=True)
    ways=frame(handler.ways,crs);nodes=frame(handler.nodes,crs)
    wp=out/'source_ways.parquet';np=out/'source_tagged_nodes.parquet';rp=out/'source_foot_restrictions.json'
    ways.to_parquet(wp,index=False);nodes.to_parquet(np,index=False)
    # Relations are initially regional; graph stage restricts these to extracted ways.
    rp.write_text(json.dumps(handler.restrictions,indent=2)+'\n')
    return [wp,np,rp],dict(handler.counts)|{'local_ways':len(ways),'local_tagged_nodes':len(nodes),'regional_explicit_foot_turn_restrictions':len(handler.restrictions)}
