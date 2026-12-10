"""Download deduplicated native-resolution numeric APUR tiles after test-tile QA.

Configurable municipalities/buffer; no height decoding or park statistics here.
"""
import json
import math
from urllib.parse import urlencode
import geopandas as gpd
import numpy as np
import rasterio
from shapely.geometry import box
import yaml
from acquire import ROOT, CFG, fetch

def inspect(path):
    with rasterio.open(path) as d:
        a=d.read(1,masked=True);v=a.compressed();v=v[np.isfinite(v)]
        assert d.count==1 and d.dtypes[0]=='float32', 'Not numeric one-band F32 height data'
        assert d.crs.to_epsg()==2154
        assert abs(d.res[0]-1)<1e-6 and abs(d.res[1]-1)<1e-6
        assert len(v)>0 and float(v.min())>=0 and float(v.max())<=3100.01
        return {'path':str(path.relative_to(ROOT)), 'count':d.count,'dtype':d.dtypes[0],
                'crs':str(d.crs),'resolution_m':list(d.res),'bounds':list(d.bounds),
                'nodata':d.nodata,'mask_flags':str(d.mask_flag_enums),
                'tiff_unmasked_pixels':len(v),'source_validity_mask_verified':False,
                'min':float(v.min()),'max':float(v.max()),
                'zero_pixels':int(np.sum(v==0)), 'above_200_pixels':int(np.sum((v>=200)&(v<1000))),
                'above_1100_pixels':int(np.sum(v>=1100))}

def main():
    source=yaml.safe_load((ROOT/'config/sources.yaml').read_text())
    cities=yaml.safe_load((ROOT/'config/cities.yaml').read_text())
    meta=json.loads((ROOT/'data/raw/metadata/apur_service.html').read_text())
    assert meta['bandCount']==1 and meta['pixelType']=='F32' and meta['pixelSizeX']==1
    assert CFG['raster_resolution_m']==1
    test_params={'bbox':','.join(map(str,source['vegetation_test_bbox_l93'])),
      'bboxSR':2154,'imageSR':2154,'size':'256,256','format':'tiff','pixelType':'F32',
      'interpolation':'RSP_NearestNeighbor','renderingRule':'{"rasterFunction":"None"}',
      'f':'image','noDataInterpretation':'esriNoDataMatchAny'}
    fetch(source['sources']['vegetation_service']+'/exportImage?'+urlencode(test_params),
          'data/raw/vegetation/test_256m.tif')
    test=inspect(ROOT/'data/raw/vegetation/test_256m.tif')
    # Check source values before larger downloads; preserve NoData evidence.
    with rasterio.open(ROOT/'data/raw/vegetation/test_256m.tif') as ds:
        data=ds.read(1)
        choices={'zero':tuple(np.argwhere(data==0)[0]),'positive':np.unravel_index(data.argmax(),data.shape)}
        for key,(row,col) in choices.items():
            x,y=ds.xy(int(row),int(col))
            args={'f':'json','geometry':json.dumps({'x':x,'y':y,'spatialReference':{'wkid':2154}}),
                  'geometryType':'esriGeometryPoint'}
            if key=='positive':args['pixelSize']=json.dumps({'x':1,'y':1,'spatialReference':{'wkid':2154}})
            args.update({'returnGeometry':'false','renderingRule':'{"rasterFunction":"None"}'})
            name=f'data/raw/metadata/apur_identify_{key}.json'
            fetch(source['sources']['vegetation_service']+'/identify?'+urlencode(args),name)
            value=json.loads((ROOT/name).read_text()).get('value')
            if key=='positive':
                assert np.isclose(float(value),float(data[row,col]),atol=0.005), 'TIFF/source numeric mismatch'
    out=ROOT/'data/inspection';out.mkdir(parents=True,exist_ok=True)
    (out/'vegetation_test.json').write_text(json.dumps(test,indent=2))
    g=gpd.read_file(ROOT/'data/raw/admin/communes_2026.geojson').to_crs(2154)
    assert set(g.code_insee)=={c['insee'] for c in cities['cities']}
    aoi=g.geometry.buffer(cities['buffer_m']).union_all()
    origin=meta['extent'];ox,oy=origin['xmin'],origin['ymin']
    side=CFG['raster_tile_pixels'];xmin,ymin,xmax,ymax=aoi.bounds
    tiles=[]
    for i in range(math.floor((xmin-ox)/side),math.ceil((xmax-ox)/side)):
        for j in range(math.floor((ymin-oy)/side),math.ceil((ymax-oy)/side)):
            bounds=[ox+i*side,oy+j*side,ox+(i+1)*side,oy+(j+1)*side]
            if box(*bounds).intersects(aoi): tiles.append((i,j,bounds))
    assert len(tiles)<=CFG['max_raster_tiles'], 'Tile count exceeds budget'
    plan={'resolution_m':1,'tile_pixels':side,'buffer_m':cities['buffer_m'],
          'origin':[ox,oy],'count':len(tiles),'max_uncompressed_bytes':len(tiles)*side*side*4,
          'tiles':[{'i':i,'j':j,'bounds':b} for i,j,b in tiles]}
    (out/'vegetation_plan.json').write_text(json.dumps(plan,indent=2))
    print('Planned',len(tiles),'unique tiles; uncompressed bound',plan['max_uncompressed_bytes'],flush=True)
    inspected=[]
    for i,j,bounds in tiles:
        params={'bbox':','.join(map(str,bounds)),'bboxSR':2154,'imageSR':2154,
                'size':f'{side},{side}','format':'tiff','pixelType':'F32',
                'interpolation':'RSP_NearestNeighbor','compression':'LZ77',
                'renderingRule':json.dumps({'rasterFunction':'None'}),'f':'image'}
        dest=f'data/raw/vegetation/tiles/x{i:03d}_y{j:03d}.tif'
        try:
            fetch(source['sources']['vegetation_service']+'/exportImage?'+urlencode(params),dest,
                  resource_id=f'apur_x{i}_y{j}',max_bytes=side*side*4+200000)
            inspected.append(inspect(ROOT/dest))
        except Exception as e:
            inspected.append({'path':dest,'error':str(e)})
            print('TILE_FAILED',dest,e,flush=True)
        (out/'vegetation_tiles.json').write_text(json.dumps(inspected,indent=2))

if __name__=='__main__': main()
