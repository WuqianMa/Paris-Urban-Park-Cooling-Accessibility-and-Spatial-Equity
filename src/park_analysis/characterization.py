"""Exact-area park statistics with semantic uncertainty carried into bounds."""
from __future__ import annotations

import json
from pathlib import Path
import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.windows import Window, from_bounds
import shapely
from shapely.geometry import box

CATEGORIES=('Low','Moderate','High')

def category(value):
    # Exact endpoints follow the accepted Paris/APUR definition; never round.
    return 'Low' if value<.25 else 'Moderate' if value<=.5 else 'High'

def interval_categories(lower,upper):
    if not 0<=lower<=upper<=1:raise ValueError('Coverage interval must lie in [0,1]')
    possible=[]
    if lower<.25:possible.append('Low')
    if upper>=.25 and lower<=.5:possible.append('Moderate')
    if upper>.5:possible.append('High')
    return possible

def fractional_pixel_weights(geometry,transform,shape):
    """Full interior pixels are cheap; intersect boundary pixels exactly, including holes."""
    mask=rasterize([(geometry,1)],out_shape=shape,transform=transform,fill=0,dtype='uint8')
    boundary=rasterize([(geometry.boundary,1)],out_shape=shape,transform=transform,fill=0,
                       all_touched=True,dtype='uint8').astype(bool)
    pixel_area=abs(transform.a*transform.e)
    weights=mask.astype('float64')*pixel_area
    rows,cols=np.nonzero(boundary)
    if len(rows):
        x=transform.c+cols*transform.a;y=transform.f+rows*transform.e
        cells=shapely.box(x,y+transform.e,x+transform.a,y)
        weights[rows,cols]=shapely.area(shapely.intersection(cells,geometry))
    return weights

def summarize_park(geometry,index,root,threshold=8):
    total=geometry.area
    area={name:0. for name in ['confirmed_high_area_m2','confirmed_non_high_area_m2',
      'valid_zero_background_area_m2','source_nodata_area_m2','other_invalid_area_m2','raster_coverage_area_m2']}
    diagnostics={name:0. for name in ['encoded_zero_height_area_m2','unrecognized_encoding_area_m2',
      'private_confirmed_height_area_m2','public_confirmed_height_area_m2']}
    tile_count=0
    for tile in index[index.intersects(geometry)].itertuples():
        clipped=geometry.intersection(tile.geometry)
        if clipped.area<=0:continue
        with rasterio.open(root/tile.height_path) as h, rasterio.open(root/tile.flags_path) as f, rasterio.open(root/tile.labels_path) as lab:
            window=from_bounds(*clipped.bounds,transform=h.transform)
            left=max(0,int(np.floor(window.col_off)));top=max(0,int(np.floor(window.row_off)))
            right=min(h.width,int(np.ceil(window.col_off+window.width)));bottom=min(h.height,int(np.ceil(window.row_off+window.height)))
            if right<=left or bottom<=top:continue
            w=Window(left,top,right-left,bottom-top);height=h.read(1,window=w);flags=f.read(1,window=w)
            owner=lab.read(1,window=w);weights=fractional_pixel_weights(clipped,h.window_transform(w),height.shape)
        # Encoded zero heights (flag32) are unverified, not confirmed non-high vegetation.
        invalid=(flags&np.uint16(1|2|4|16|32|64|128|256))!=0
        observed=np.isfinite(height)&~invalid
        high=observed&(height>threshold);nonhigh=observed&(height<=threshold)
        zero=((flags&8)!=0)&~invalid;nodata=(flags&2)!=0
        other=~(high|nonhigh|zero|nodata)
        for key,selection in [('confirmed_high_area_m2',high),('confirmed_non_high_area_m2',nonhigh),
          ('valid_zero_background_area_m2',zero),('source_nodata_area_m2',nodata),('other_invalid_area_m2',other)]:
            area[key]+=float(weights[selection].sum())
        area['raster_coverage_area_m2']+=float(weights.sum());tile_count+=1
        for key,selection in [('encoded_zero_height_area_m2',(flags&32)!=0),('unrecognized_encoding_area_m2',(flags&64)!=0),
          ('private_confirmed_height_area_m2',observed&(owner==1)),('public_confirmed_height_area_m2',observed&(owner==2))]:
            diagnostics[key]+=float(weights[selection].sum())
    if area['raster_coverage_area_m2']>total+max(.001,total*1e-8):raise ValueError('Raster footprints overlap or pixel area is double-counted')
    outside=max(0.,total-area['raster_coverage_area_m2'])
    unknown_observation=area['source_nodata_area_m2']+area['other_invalid_area_m2']+outside
    unknown_status=unknown_observation+area['valid_zero_background_area_m2']
    lower=min(1.,max(0.,area['confirmed_high_area_m2']/total))
    upper=min(1.,max(lower,(area['confirmed_high_area_m2']+unknown_status)/total))
    possible=interval_categories(lower,upper)
    # Exploratory assumption changes NoData/valid-zero only, never uncovered/other-invalid.
    scenario_upper=min(1.,(area['confirmed_high_area_m2']+area['other_invalid_area_m2']+outside)/total)
    scenario_possible=interval_categories(lower,max(lower,scenario_upper))
    return {'total_park_area_m2':total,**area,**diagnostics,'outside_prepared_raster_area_m2':outside,
      'unknown_observation_area_m2':unknown_observation,'unknown_high_status_area_m2':unknown_status,
      'positive_valid_height_area_m2':area['confirmed_high_area_m2']+area['confirmed_non_high_area_m2'],
      'raster_coverage_fraction':area['raster_coverage_area_m2']/total,
      'confirmed_height_fraction':(area['confirmed_high_area_m2']+area['confirmed_non_high_area_m2'])/total,
      'high_coverage_lower':lower,'high_coverage_upper':upper,'interval_width':upper-lower,
      'possible_categories_json':json.dumps(possible),'definitive_category':possible[0] if len(possible)==1 else None,
      'classification_uncertain':len(possible)!=1,'tiles_intersected':tile_count,
      'exploratory_scenario_label':'UNVALIDATED: source NoData and valid-zero background assumed nonvegetation',
      'exploratory_high_coverage_lower':lower,'exploratory_high_coverage_upper':max(lower,scenario_upper),
      'exploratory_possible_categories_json':json.dumps(scenario_possible),
      'exploratory_category':scenario_possible[0] if len(scenario_possible)==1 else None,
      'semantic_uncertainty_preserved':True,'height_accuracy_independently_validated':False}

def characterize(root,phase1a,out,cfg,clock):
    if cfg['height_threshold_m']!=8 or cfg['categories']!={'low_below':.25,'moderate_through':.5}:
        raise ValueError('This phase preserves the accepted >8 m, <25%, 25–50%, >50% definitions')
    parks=gpd.read_parquet(phase1a/'global/parks.parquet');index=gpd.read_parquet(phase1a/'global/vegetation_observations.parquet')
    if abs(index.area.sum()-index.geometry.union_all().area)>.01:raise ValueError('Overlapping raster tile footprints')
    rows=[]
    for n,p in enumerate(parks.itertuples()):
        stats=summarize_park(p.geometry,index,root,cfg['height_threshold_m'])
        rows.append({'park_id':p.park_id,'names_json':p.names_json,'opening_status':p.opening_status,
          'fee_status':p.fee_status,'geometry':p.geometry,**stats})
        if n%100==0:print('Characterized',n+1,'/',len(parks),flush=True)
    result=gpd.GeoDataFrame(rows,crs=parks.crs);out.mkdir(parents=True,exist_ok=True)
    path=out/'park_characterization.parquet';result.to_parquet(path,index=False)
    return [path],{'park_count':len(result),'robust_count':int((~result.classification_uncertain).sum()),'uncertain_count':int(result.classification_uncertain.sum())}
