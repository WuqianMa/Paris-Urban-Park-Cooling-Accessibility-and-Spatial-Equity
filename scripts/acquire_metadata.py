"""Acquire only small service contracts required to reconstruct the GIS workflow."""
from urllib.parse import urlencode
import yaml
from acquire import ROOT,fetch

def resources():
    cfg=yaml.safe_load((ROOT/'config/sources.yaml').read_text())
    base=cfg['sources']['vegetation_service']
    result={'apur_service.html':base+'?f=pjson','apur_item1.json':base+'/1?f=pjson'}
    for layer,name in [('commune','ign_commune_schema'),('arrondissement_municipal','ign_arr_schema')]:
        result[name+'.xml']='https://data.geopf.fr/wfs/ows?'+urlencode({'SERVICE':'WFS','VERSION':'2.0.0','REQUEST':'DescribeFeatureType','TYPENAMES':cfg['admin_layer_prefix']+':'+layer})
    return result

def main():
    for name,url in resources().items():fetch(url,'data/raw/metadata/'+name,max_bytes=1000000)

if __name__=='__main__':main()
