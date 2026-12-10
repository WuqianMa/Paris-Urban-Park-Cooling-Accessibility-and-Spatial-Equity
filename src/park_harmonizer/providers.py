"""Source adapters own field names; harmonizers consume normalized interfaces."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Protocol, runtime_checkable
import geopandas as gpd
import pandas as pd
import pyogrio
from shapely.geometry import Polygon
from .common import frame, json_text, text

@runtime_checkable
class StudyAreaProvider(Protocol):
    def load(self,crs: str) -> gpd.GeoDataFrame: ...

@runtime_checkable
class ParksProvider(Protocol):
    def load(self,aoi,crs: str) -> tuple[gpd.GeoDataFrame,pd.DataFrame,dict]: ...

@runtime_checkable
class PopulationProvider(Protocol):
    def load(self,aoi,crs: str) -> gpd.GeoDataFrame: ...

@runtime_checkable
class VegetationProvider(Protocol):
    def tiles(self) -> list[Path]: ...
    def footprint(self): ...

@dataclass
class LocalStudyAreas:
    config: dict
    root: Path
    def load(self,crs):
        c=self.config;f=c['fields'];rows=[]
        for role,key in [('municipality','municipalities'),('subdivision','children')]:
            if not c.get(key):continue
            data=gpd.read_file(self.root/c[key]).to_crs(crs)
            for _,r in data.iterrows():
                rows.append({'authority_code':text(r[f['code']]),'name':text(r[f['name']]),
                  'parent_code':None if role=='municipality' else text(r[f['child_parent']]),
                  'admin_level':role,'provider_id':c['provider_id'],'geometry':r.geometry})
        return frame(rows,crs)

@dataclass
class LocalParks:
    config: dict
    root: Path
    def load(self,aoi,crs):
        c=self.config;f=c['fields'];g=gpd.read_file(self.root/c['path']).to_crs(crs)
        null=g.geometry.isna()|g.geometry.is_empty
        quarantine=g.loc[null].drop(columns='geometry').copy()
        quarantine['reason']='source_geometry_missing_or_empty; no spatial location invented'
        hits=g.geometry.intersects(aoi)
        # If any part intersects, retain all parts of that source entity before union.
        entity_ids=set(g.loc[hits,f['entity_id']].dropna().astype(str))
        selected=g[g[f['entity_id']].astype(str).isin(entity_ids)].copy()
        rows=[]
        for _,r in selected.iterrows():
            attributes={k:(None if not isinstance(v,(dict,list)) and pd.isna(v) else v)
                        for k,v in r.items() if k!='geometry'}
            rows.append({'source_record_id':text(r[f['row_id']]),'source_entity_id':text(r[f['entity_id']]),
              'source_name':text(r[f['name']]),'source_city_code':text(r[f['city_code']]),
              'opening_code':text(r[f['opening']]),'fee_code':text(r[f['fee']]),
              'reported_part_area_m2':r[f['part_area_m2']], 'reported_total_area_ha':r[f['total_area_ha']],
              'reported_open_area_ha':r[f['open_area_ha']], 'provider_id':c['provider_id'],
              'source_attributes_json':json_text(attributes),'geometry':r.geometry})
        summary={'regional_source_records':len(g),'selected_records_in_complete_entities':len(rows),
          'regional_unlocated_records':len(quarantine),'selection':'geometry intersects union of study buffers; complete entity parts retained before union'}
        return frame(rows,crs),quarantine,summary

@dataclass
class LocalPopulation:
    config: dict
    root: Path
    def load(self,aoi,crs):
        c=self.config;p=self.root/c['path'];info=pyogrio.read_info(p)
        bbox=gpd.GeoSeries([aoi],crs=crs).to_crs(info['crs']).iloc[0].bounds
        source=gpd.read_file(p,bbox=bbox).to_crs(crs)
        source=source[source.intersects(aoi)].copy()
        out=gpd.GeoDataFrame(geometry=source.geometry,crs=crs)
        for name,column in c['fields'].items():out[name]=source[column].values
        # Preserve every supplied attribute without coercing counts to integers.
        for name in source.columns:
            if name!='geometry':out['src__'+name]=source[name].values
        out['provider_id']=c['provider_id'];out['observation_year']=c['observation_year']
        out['native_grid_side_m']=c.get('native_grid_side_m')
        return out.reset_index(drop=True)

@dataclass
class LocalOffsetRaster:
    config: dict
    root: Path
    def tiles(self):return sorted(self.root.glob(self.config['tiles_glob']))
    def footprint(self):
        doc=json.loads((self.root/self.config['footprint']).read_text())
        if self.config['footprint_format']=='esri_json_rings':
            # The acquired item has one outer ring; reject unhandled topology.
            rings=doc['geometry']['rings']
            if len(rings)!=1:raise ValueError('Provider footprint has multiple rings; configure a GeoJSON footprint instead')
            return Polygon(rings[0])
        return gpd.read_file(self.root/self.config['footprint']).to_crs(self.config['source_crs']).geometry.union_all()

PROVIDERS={'local_vector_study_areas':LocalStudyAreas,'local_vector_parks':LocalParks,
           'local_vector_population':LocalPopulation,'local_offset_raster':LocalOffsetRaster}

def build_provider(config,root):
    if config['type'] not in PROVIDERS:raise ValueError('Unsupported provider type: '+config['type'])
    return PROVIDERS[config['type']](config,Path(root))
