"""Recover original source-validity masks only; U8 LERC values are discarded.

No additional height dataset is used. Three Float32/U8 mask comparisons gate
the small, budgeted requests on the existing native tile grid.
"""
import json
from urllib.parse import urlencode
import geopandas as gpd
import lerc
import numpy as np
import rasterio
import yaml
from acquire import ROOT, fetch, now

BASE='https://carto2.apur.org/apur/rest/services/OPENDATA/HAUTEUR_VEGETATION_2021/ImageServer/exportImage'

def params(bounds,size):
    return {'bbox':','.join(map(str,bounds)),'bboxSR':2154,'imageSR':2154,'size':size,
      'format':'lerc','lercVersion':2,'pixelType':'U8','compressionTolerance':0,
      'interpolation':'RSP_NearestNeighbor','renderingRule':'{"rasterFunction":"None"}',
      'mosaicRule':json.dumps({'mosaicMethod':'esriMosaicLockRaster','lockRasterIds':[1]}),'f':'image'}

def decode(path):
    result=lerc.decode(path.read_bytes())
    if not isinstance(result,tuple) or result[0]!=0:raise ValueError('Not a valid LERC source response')
    _,data,mask=result;data=np.asarray(data).squeeze()
    return data,np.ones(data.shape,dtype=bool) if mask is None else np.asarray(mask,dtype=bool).squeeze()

def main():
    cfg=yaml.safe_load((ROOT/'config/phase1a.yaml').read_text())['providers']['vegetation']
    # Bounded format gate from this acquisition, independent of old diagnostics.
    tiles=sorted(ROOT.glob(cfg['tiles_glob']))
    if not tiles:raise FileNotFoundError('Acquire native numeric vegetation tiles first')
    comparisons=[]
    selected=tiles[::max(1,len(tiles)//3)][:3]
    for tile in selected:
        with rasterio.open(tile) as d:
            x,y=d.xy(d.height//2,d.width//2)
        bounds=[x-64,y-64,x+64,y+64]
        masks=[]
        for kind in ['F32','U8']:
            options=params(bounds,'128,128');options['pixelType']=kind
            name=f'data/raw/phase1a_apur/gates/{tile.stem}_{kind}.lerc'
            fetch(BASE+'?'+urlencode(options),name,max_bytes=200000)
            masks.append(decode(ROOT/name)[1])
        if not np.array_equal(*masks):raise ValueError('Pixel type conversion changed the source mask')
        comparisons.append({'tile':tile.name,'float32_u8_masks_identical':True})
    rows=[];directory=ROOT/'data/raw/phase1a_apur/masks';directory.mkdir(parents=True,exist_ok=True)
    for tile in sorted(ROOT.glob(cfg['tiles_glob'])):
        current=sum(p.stat().st_size for p in directory.glob('*.lerc'))
        with rasterio.open(tile) as d:
            name='data/raw/phase1a_apur/masks/'+tile.stem+'.lerc'
            dest=ROOT/name
            if not dest.exists() and current+4_000_000>cfg['source_mask_recovery_budget_bytes']:
                raise ValueError('Mask recovery would exceed the 128 MiB phase-specific budget')
            fetch(BASE+'?'+urlencode(params(d.bounds,f'{d.width},{d.height}')),name,max_bytes=4_000_000)
            values,valid=decode(dest);old=d.read(1)
            if valid.shape!=old.shape:raise ValueError('Mask shape mismatch')
            invalid_positive=int(np.sum((old>0)&~valid))
            if invalid_positive:raise ValueError('New source mask invalidates existing positive values; snapshot mismatch')
            rows.append({'tile':str(tile.relative_to(ROOT)),'mask_source':name,'bytes':dest.stat().st_size,
              'valid_zero_count':int(np.sum((old==0)&valid)), 'source_nodata_count':int(np.sum(~valid)),
              'positive_invalid_count':invalid_positive,'shape':list(valid.shape)})
            print(tile.stem,rows[-1]['bytes'],'bytes',flush=True)
    result={'tested_at':now(),'source':'APUR primary raster 1 at native 1 m',
      'mask_method':'Lossless LERC source validity bitmask; quantized U8 numeric values discarded, original F32 heights retained',
      'mask_equivalence_tests':comparisons,'tiles':rows,'total_bytes':sum(r['bytes'] for r in rows),
      'valid_zero_count':sum(r['valid_zero_count'] for r in rows),
      'source_nodata_count':sum(r['source_nodata_count'] for r in rows),
      'remaining_semantics':'Source-invalid pixels inside footprint may be excluded nonvegetation and/or missing observations; not interpreted as zero vegetation.'}
    report=ROOT/'data/inspection';report.mkdir(parents=True,exist_ok=True)
    (report/'apur_mask_recovery.json').write_text(json.dumps(result,indent=2)+'\n')
    print('Mask recovery complete:',result['total_bytes'],'bytes',flush=True)

if __name__=='__main__':main()
