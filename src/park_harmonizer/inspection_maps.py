"""Real projected-layer inspection maps; no web basemap or cooling scores."""
from __future__ import annotations

from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap, LogNorm
from matplotlib.patches import Patch
import geopandas as gpd
import numpy as np
import rasterio
from rasterio.merge import merge
from rasterio.features import geometry_mask
from shapely.geometry import box

OPEN_COLORS={'open':'#238b45','agreement':'#80b1d3','restricted':'#df9f20','closed':'#777777','planned':'#ad609f','unknown':'#333333','mixed':'#8562a8'}

def decorate(ax,bounds,title):
    ax.set_title(title,loc='left',fontweight='bold',fontsize=11,pad=10)
    ax.set_xlim(bounds[0],bounds[2]);ax.set_ylim(bounds[1],bounds[3]);ax.set_aspect('equal')
    ax.ticklabel_format(style='plain',useOffset=False);ax.tick_params(labelsize=7)
    ax.set_xlabel('Lambert-93 easting (m)',fontsize=8);ax.set_ylabel('Northing (m)',fontsize=8)
    ax.grid(color='#d6dbe0',alpha=.35,linewidth=.4)
    x=bounds[0]+.04*(bounds[2]-bounds[0]);y=bounds[1]+.045*(bounds[3]-bounds[1])
    length=500 if bounds[2]-bounds[0]<8000 else 2000
    ax.plot([x,x+length],[y,y],color='#202b36',lw=3);ax.text(x,y+.012*(bounds[3]-bounds[1]),f'{length/1000:g} km',fontsize=8)
    ax.annotate('',xy=(.94,.96),xytext=(.94,.90),xycoords='axes fraction',
                arrowprops={'arrowstyle':'-|>','color':'#253746'})
    ax.text(.94,.97,'N',transform=ax.transAxes,ha='center',fontsize=10)

def make_city_map(root,outdir,code,name,vectors,index):
    areas=vectors['study_areas'];municipal=areas[areas.admin_level=='municipality']
    bounds=tuple(vectors['study_buffers'].total_bounds)
    fig,axes=plt.subplots(2,2,figsize=(14,11.4),constrained_layout=True)
    fig.set_facecolor('#f6f8fa')
    fig.suptitle(f'{name} · {code} | Phase 1A geospatial inspection',fontsize=20,fontweight='bold',x=.04,ha='left')
    for ax in axes.flat:ax.set_facecolor('#edf0f3')
    ax=axes[0,0]
    vectors['study_buffers'].boundary.plot(ax=ax,color='#64748b',linestyle='--',linewidth=.7)
    for status,color in OPEN_COLORS.items():
        subset=vectors['park_parts'][vectors['park_parts'].opening_status==status]
        if len(subset):subset.plot(ax=ax,color=color,edgecolor=color,linewidth=.15,alpha=.8)
    areas.boundary.plot(ax=ax,color='#263746',linewidth=.5)
    municipal.boundary.plot(ax=ax,color='#172b4d',linewidth=1.1)
    handles=[Patch(color=c,label=k) for k,c in OPEN_COLORS.items() if k in set(vectors['park_parts'].opening_status)]
    ax.legend(handles=handles,loc='upper left',fontsize=7,title='Source opening status',title_fontsize=8,framealpha=.95)
    decorate(ax,bounds,'A  Parks, parts and administrative boundaries')

    ax=axes[0,1];pop=vectors['population_city_intersections']
    values=pop.population.to_numpy();positive=values[values>0]
    norm=LogNorm(vmin=max(1,float(positive.min())),vmax=float(positive.max())) if len(positive) else None
    pop.plot(ax=ax,column='population',cmap='YlOrRd',norm=norm,linewidth=0,legend=True,
             legend_kwds={'label':'Persons per original full fiscal cell (log scale)','shrink':.78})
    imputed=pop[pop.imputed_200m.fillna(False)]
    if len(imputed):imputed.plot(ax=ax,facecolor='none',edgecolor='#2f3640',hatch='////',linewidth=.2)
    municipal.boundary.plot(ax=ax,color='#172b4d',linewidth=1)
    ax.legend(handles=[Patch(facecolor='none',edgecolor='#2f3640',hatch='////',label='Imputed source cell'),
                       Patch(color='#edf0f3',label='No published cell / outside city')],loc='upper left',fontsize=7)
    decorate(ax,bounds,'B  Fiscal population 2021 · counts remain unallocated')

    selected=index[index.intersects(box(*bounds))]
    # Display sampling only: nearest-neighbor at 10 m; analytical outputs stay 1 m.
    opened=[]
    try:
        datasets=[rasterio.open(root/p) for p in selected.height_path];opened+=datasets
        heights,transform=merge(datasets,bounds=bounds,res=10,nodata=np.nan,resampling=rasterio.enums.Resampling.nearest)
        datasets2=[rasterio.open(root/p) for p in selected.flags_path];opened+=datasets2
        flags,_=merge(datasets2,bounds=bounds,res=10,nodata=65535,dtype='uint16',resampling=rasterio.enums.Resampling.nearest)
        labels_ds=[rasterio.open(root/p) for p in selected.labels_path];opened+=labels_ds
        labels,_=merge(labels_ds,bounds=bounds,res=10,nodata=255,dtype='uint8',resampling=rasterio.enums.Resampling.nearest)
    finally:
        for d in opened:d.close()
    extent=(transform.c,transform.c+heights.shape[2]*transform.a,transform.f+heights.shape[1]*transform.e,transform.f)
    domain=geometry_mask(list(vectors['study_buffers'].geometry),out_shape=flags.shape[1:],transform=transform,invert=True)
    f=flags[0];covered=(f!=65535)&domain
    heights[0,~covered]=np.nan
    ax=axes[1,0];background=np.full(f.shape,np.nan)
    background[covered&((f&2)!=0)]=1; background[covered&((f&8)!=0)]=0
    ax.imshow(np.ma.masked_invalid(background),extent=extent,origin='upper',cmap=ListedColormap(['#f3dfaa','#c3cbd3']),vmin=0,vmax=1,interpolation='nearest')
    image=ax.imshow(np.ma.masked_invalid(heights[0]),extent=extent,origin='upper',cmap='viridis',vmin=0,
                    vmax=float(np.nanmax(heights)) if np.isfinite(heights).any() else 1,interpolation='nearest')
    fig.colorbar(image,ax=ax,shrink=.78,label='Decoded height (m); source accuracy unvalidated')
    municipal.boundary.plot(ax=ax,color='#e24a33',linewidth=.9)
    ax.legend(handles=[Patch(color='#f3dfaa',label='Source-valid numeric zero (background)'),
      Patch(color='#c3cbd3',label='Source NoData: vegetation unknown'),
      Patch(color='#edf0f3',label='Outside prepared extent / tiles')],loc='upper left',fontsize=7)
    decorate(ax,bounds,'C  Vegetation heights and recovered source missingness')

    ax=axes[1,1];owner=labels[0].astype('float32');owner[~covered|((f&2)!=0)]=np.nan
    owner[covered&((f&8)!=0)]=0
    ax.imshow(np.ma.masked_invalid(background),extent=extent,origin='upper',cmap=ListedColormap(['#f3dfaa','#c3cbd3']),vmin=0,vmax=1,interpolation='nearest')
    ax.imshow(np.ma.masked_invalid(owner),extent=extent,origin='upper',cmap=ListedColormap(['#f3dfaa','#8369b5','#21918c']),vmin=-.5,vmax=2.5,interpolation='nearest')
    municipal.boundary.plot(ax=ax,color='#172b4d',linewidth=.9)
    ax.legend(handles=[Patch(color='#8369b5',label='Private vegetation encoding'),Patch(color='#21918c',label='Public vegetation encoding'),
      Patch(color='#f3dfaa',label='Valid zero / ownership unknown'),Patch(color='#c3cbd3',label='Source NoData / unknown'),
      Patch(color='#edf0f3',label='Outside prepared extent / tiles')],loc='upper left',fontsize=7)
    decorate(ax,bounds,'D  Ownership evidence · not park-opening status')
    fig.supxlabel('Sources: IGN ADMIN EXPRESS 2026 · IPR BEV mixed dates · INSEE Filosofi 2021 · APUR/IGN vegetation 2021.\n'
      'Raster panels: 10 m nearest-neighbor display of 1 m outputs. Dashed extent = 1 km preparation buffer, not a catchment.\n'
      'Population polygons are clipped for display; counts belong to original cells. Source NoData is never zero vegetation. No canopy % or cooling class.',
      fontsize=8,color='#34465a')
    outdir.mkdir(parents=True,exist_ok=True);path=outdir/f'{code}_inspection.png'
    fig.savefig(path,dpi=180,facecolor=fig.get_facecolor());plt.close(fig)
    return path
