from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

def sha256(path: Path) -> str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def json_text(value: Any) -> str:
    return json.dumps(value,ensure_ascii=False,sort_keys=True,default=str)

def text(value: Any) -> str | None:
    if value is None or (not isinstance(value,(list,dict)) and pd.isna(value)):return None
    return str(value).strip()

def polygonal(geometry):
    """Repair only derived geometry; retain every polygon component, no buffering."""
    if not isinstance(geometry,BaseGeometry) or geometry.is_empty:return None
    g=shapely.make_valid(geometry) if not geometry.is_valid else geometry
    parts=[]
    def collect(v):
        if isinstance(v,Polygon):parts.append(v)
        elif hasattr(v,'geoms'):
            for child in v.geoms:collect(child)
    collect(g)
    if not parts:return None
    merged=shapely.union_all(parts)
    return MultiPolygon([merged]) if isinstance(merged,Polygon) else merged

def geometry_key(g) -> str:
    return hashlib.sha256(shapely.to_wkb(shapely.normalize(g))).hexdigest()

def frame(rows,crs):
    return gpd.GeoDataFrame(rows,geometry='geometry',crs=crs)

def clean_number(value):
    x=pd.to_numeric(value,errors='coerce')
    return float(x) if pd.notna(x) and np.isfinite(x) else None

def file_inventory(paths,root):
    return {str(p.relative_to(root)):{'bytes':p.stat().st_size,'sha256':sha256(p)} for p in paths}
