"""Read every written raster and independently verify decoding and mask semantics."""
import json
from pathlib import Path
import sys
import time

import geopandas as gpd
import lerc
import numpy as np
import rasterio
from rasterio.features import geometry_mask
from shapely.geometry import Polygon, box
import yaml

ROOT=Path(__file__).resolve().parents[1]

def main():
    begin=time.perf_counter()
    cfg=yaml.safe_load((ROOT/'config/phase1a.yaml').read_text())
    index=gpd.read_parquet(ROOT/cfg['output_dir']/'global/vegetation_observations.parquet')
    fp=json.loads((ROOT/cfg['providers']['vegetation']['footprint']).read_text())
    footprint=Polygon(fp['geometry']['rings'][0]);checks=[];totals={}
    def check(name,value):checks.append({'name':name,'passed':bool(value)})
    for row in index.itertuples():
        with rasterio.open(ROOT/row.source_path) as source, rasterio.open(ROOT/row.height_path) as h, \
             rasterio.open(ROOT/row.flags_path) as f, rasterio.open(ROOT/row.labels_path) as lab:
            raw=source.read(1);height=h.read(1);flags=f.read(1);labels=lab.read()
            check(row.observation_id+':alignment',all(d.crs==source.crs and d.transform==source.transform and d.shape==source.shape for d in [h,f,lab]))
            check(row.observation_id+':storage_types',h.dtypes==('float32',) and f.dtypes==('uint16',) and lab.dtypes==('uint8','uint8') and np.isnan(h.nodata))
            decoded=lerc.decode((ROOT/row.source_mask_path).read_bytes());assert isinstance(decoded,tuple) and decoded[0]==0
            valid=np.ones(raw.shape,dtype=bool) if decoded[2] is None else np.asarray(decoded[2],dtype=bool).squeeze()
            inside=np.ones(raw.shape,dtype=bool) if footprint.covers(box(*source.bounds)) else geometry_mask([footprint],out_shape=raw.shape,transform=source.transform,invert=True)
            check(row.observation_id+':source_nodata_mask',np.array_equal((flags&2)!=0,~valid))
            check(row.observation_id+':source_nodata_has_no_height_or_ownership',np.isnan(height[~valid]).all() and (labels[:,~valid]==0).all())
            zero=valid&inside&(raw==0)
            check(row.observation_id+':valid_zeros_distinct',np.array_equal((flags&8)!=0,zero) and np.isnan(height[zero]).all())
            expected=np.full(raw.shape,np.nan,dtype='float32');owner=np.zeros(raw.shape,dtype='uint8');encoding=owner.copy()
            for rule in cfg['providers']['vegetation']['encoding_ranges']:
                lower=raw>=rule['minimum'] if rule['minimum_inclusive'] else raw>rule['minimum']
                mask=valid&inside&np.isfinite(raw)&(raw>0)&lower&(raw<rule['maximum_exclusive'])
                expected[mask]=raw[mask]-rule['offset'];owner[mask]=rule['ownership'];encoding[mask]=rule['encoding_class']
            check(row.observation_id+':offset_decoding_roundtrip',np.array_equal(height,expected,equal_nan=True))
            check(row.observation_id+':ownership_roundtrip',np.array_equal(labels[0],owner) and np.array_equal(labels[1],encoding))
            check(row.observation_id+':no_undefined_quality_bits',not np.any(flags&np.uint16(~511&65535)))
            for name in ['valid_numeric_zero_background','source_nodata','unrecognized_encoding','source_mask_snapshot_conflict']:
                bit={'valid_numeric_zero_background':8,'source_nodata':2,'unrecognized_encoding':64,'source_mask_snapshot_conflict':256}[name]
                count=int(np.sum((flags&bit)!=0));totals[name]=totals.get(name,0)+count
                check(row.observation_id+':index_count:'+name,count==getattr(row,name+'_count'))
    result={'tiles_read':len(index),'passed_count':sum(c['passed'] for c in checks),
      'failed_count':sum(not c['passed'] for c in checks),'wall_seconds':time.perf_counter()-begin,
      'full_tile_pixel_counts_not_city_statistics':totals,'checks':checks}
    dest=ROOT/cfg['report_dir']/'raster_roundtrip_validation.json';dest.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='checks'},indent=2))
    return bool(result['failed_count'])

if __name__=='__main__':sys.exit(main())
