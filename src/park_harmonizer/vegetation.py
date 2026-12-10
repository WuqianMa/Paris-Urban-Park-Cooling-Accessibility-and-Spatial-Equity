"""Explicit offset decoding; unknown/background/source-NoData remain distinct."""
from __future__ import annotations

from enum import IntFlag
import json
from pathlib import Path
import lerc
import numpy as np
import rasterio
from rasterio.features import geometry_mask
from shapely.geometry import box, mapping
from .common import frame, sha256

class Flag(IntFlag):
    AMBIGUOUS_ZERO_WITHOUT_MASK=1
    SOURCE_NODATA=2
    OUTSIDE_SOURCE_FOOTPRINT=4
    VALID_NUMERIC_ZERO_BACKGROUND=8
    NONFINITE=16
    ZERO_DECODED_HEIGHT_UNVERIFIED=32
    UNRECOGNIZED_ENCODING=64
    NEGATIVE_RAW_VALUE=128
    SOURCE_MASK_SNAPSHOT_CONFLICT=256

def decode_height(raw,ranges,source_valid=None,inside_footprint=None):
    raw=np.asarray(raw)
    height=np.full(raw.shape,np.nan,dtype='float32')
    ownership=np.zeros(raw.shape,dtype='uint8');encoding=np.zeros(raw.shape,dtype='uint8')
    flags=np.zeros(raw.shape,dtype='uint16');finite=np.isfinite(raw)
    flags[~finite]|=int(Flag.NONFINITE);flags[finite&(raw<0)]|=int(Flag.NEGATIVE_RAW_VALUE)
    eligible=finite&(raw>=0)
    if source_valid is not None:
        valid=np.asarray(source_valid,dtype=bool)
        if valid.shape!=raw.shape:raise ValueError('Source mask shape mismatch')
        flags[~valid]|=int(Flag.SOURCE_NODATA)
        flags[~valid&finite&(raw>0)]|=int(Flag.SOURCE_MASK_SNAPSHOT_CONFLICT)
        eligible&=valid
    if inside_footprint is not None:
        inside=np.asarray(inside_footprint,dtype=bool)
        if inside.shape!=raw.shape:raise ValueError('Footprint mask shape mismatch')
        flags[~inside]|=int(Flag.OUTSIDE_SOURCE_FOOTPRINT);eligible&=inside
    zero=eligible&(raw==0)
    if source_valid is None:
        flags[zero]|=int(Flag.AMBIGUOUS_ZERO_WITHOUT_MASK)
    else:
        flags[zero]|=int(Flag.VALID_NUMERIC_ZERO_BACKGROUND)
    # A source-valid zero is recorded as a background category, not measured canopy height.
    eligible&=raw!=0
    assigned=np.zeros(raw.shape,dtype=bool)
    for rule in ranges:
        low=raw>=rule['minimum'] if rule['minimum_inclusive'] else raw>rule['minimum']
        selected=eligible&low&(raw<rule['maximum_exclusive'])
        if np.any(selected&assigned):raise ValueError('Overlapping height-encoding ranges')
        height[selected]=raw[selected]-rule['offset']
        ownership[selected]=rule['ownership'];encoding[selected]=rule['encoding_class'];assigned|=selected
    flags[eligible&~assigned]|=int(Flag.UNRECOGNIZED_ENCODING)
    flags[assigned&(height==0)]|=int(Flag.ZERO_DECODED_HEIGHT_UNVERIFIED)
    return {'height_m':height,'ownership':ownership,'encoding_class':encoding,'quality_flags':flags}

def source_mask(path,shape):
    result=lerc.decode(path.read_bytes())
    if not isinstance(result,tuple) or result[0]!=0:raise ValueError('Invalid source LERC')
    _,array,valid=result
    mask=np.ones(np.asarray(array).squeeze().shape,dtype=bool) if valid is None else np.asarray(valid,dtype=bool).squeeze()
    if mask.shape!=shape:raise ValueError('LERC mask is not aligned with the raw tile')
    return mask

def harmonize_tiles(provider,cfg,destination,root):
    destination.mkdir(parents=True,exist_ok=True);footprint=provider.footprint();rows=[]
    expected_crs=rasterio.crs.CRS.from_string(cfg['source_crs'])
    masks={p.stem:p for p in root.glob(cfg.get('source_masks_glob','__none__'))}
    for path in provider.tiles():
        with rasterio.open(path) as src:
            if src.count!=1 or src.dtypes[0]!='float32':raise ValueError('Expected numeric one-band F32 raster')
            if src.crs!=expected_crs:raise ValueError('Raster CRS differs from configured footprint CRS; no implicit reprojection')
            raw=src.read(1);mask_path=masks.get(path.stem)
            valid=source_mask(mask_path,raw.shape) if mask_path else None
            inside=np.ones(raw.shape,dtype=bool) if footprint.covers(box(*src.bounds)) else geometry_mask([mapping(footprint)],out_shape=raw.shape,transform=src.transform,invert=True)
            decoded=decode_height(raw,cfg['encoding_ranges'],valid,inside)
            if np.any(decoded['quality_flags']&int(Flag.SOURCE_MASK_SNAPSHOT_CONFLICT)):
                raise ValueError('Source mask conflicts with frozen positive heights; do not merge source snapshots')
            profile=src.profile.copy();profile.update(driver='GTiff',compress='deflate',tiled=True,blockxsize=256,blockysize=256)
            files={}
            for kind,array,dtype,count,nodata in [
                ('height',decoded['height_m'],'float32',1,np.nan),
                ('labels',np.stack([decoded['ownership'],decoded['encoding_class']]),'uint8',2,None),
                ('flags',decoded['quality_flags'],'uint16',1,None)]:
                out=destination/f'{path.stem}_{kind}.tif';pr={**profile,'dtype':dtype,'count':count,'nodata':nodata}
                with rasterio.open(out,'w',**pr) as dst:
                    dst.write(array if count>1 else array[np.newaxis,:,:])
                    dst.update_tags(schema_version='1.0.0',provider_id=cfg['provider_id'],observation_year=cfg['observation_year'],
                      source_path=str(path.relative_to(root)),source_mask_path=str(mask_path.relative_to(root)) if mask_path else 'not_recovered',
                      missingness='Source NoData is unknown vegetation, never zero vegetation',
                      flag_definitions=json.dumps({f.name:int(f) for f in Flag}))
                    if kind=='labels':dst.set_band_description(1,'ownership: 0 unknown, 1 private, 2 public');dst.set_band_description(2,'encoding class: 0 unknown/background, 1 private, 2 public, 3 outside MGP')
                    elif kind=='height':dst.set_band_description(1,'decoded positive/encoded-zero height_m; consult quality flags')
                    else:dst.set_band_description(1,'quality flags bitfield')
                files[kind+'_path']=str(out.relative_to(root))
            h=decoded['height_m'];finite=h[np.isfinite(h)]
            row={'observation_id':cfg['provider_id']+':'+path.stem,'provider_id':cfg['provider_id'],
              'observation_year':cfg['observation_year'],'source_path':str(path.relative_to(root)),
              'source_sha256':sha256(path),'source_mask_path':str(mask_path.relative_to(root)) if mask_path else None,
              'source_mask_recovered':mask_path is not None,'height_min_m':float(finite.min()) if finite.size else None,
              'height_max_m':float(finite.max()) if finite.size else None,'resolution_m':src.res[0],
              'width':src.width,'height':src.height,'pixel_count':raw.size,
              'decoded_numeric_pixel_count':int(np.isfinite(h).sum()),'canopy_percentage_permitted':False,
              **files,'geometry':box(*src.bounds)}
            for flag in Flag:row[flag.name.lower()+'_count']=int(np.sum((decoded['quality_flags']&int(flag))!=0))
            rows.append(row)
    return frame(rows,expected_crs)
