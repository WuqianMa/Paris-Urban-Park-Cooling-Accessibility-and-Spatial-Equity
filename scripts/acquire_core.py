"""Acquire reusable regional/core source files; no park assessment processing."""
from urllib.parse import urlencode
import json
import yaml
from acquire import ROOT, fetch

def wfs(layer, filter_xml, filename):
    params={'SERVICE':'WFS','VERSION':'2.0.0','REQUEST':'GetFeature','TYPENAMES':layer,
            'OUTPUTFORMAT':'application/json','SRSNAME':'EPSG:4326','FILTER':filter_xml}
    fetch('https://data.geopf.fr/wfs/ows?'+urlencode(params),filename)

def eq(prop,value):
    return f'<fes:PropertyIsEqualTo><fes:ValueReference>{prop}</fes:ValueReference><fes:Literal>{value}</fes:Literal></fes:PropertyIsEqualTo>'

if __name__ == '__main__':
    # Field names confirmed against DescribeFeatureType, not guessed silently.
    schema=(ROOT/'data/raw/metadata/ign_commune_schema.xml').read_text()
    assert 'name="code_insee"' in schema
    cities=yaml.safe_load((ROOT/'config/cities.yaml').read_text())['cities']
    prefix=yaml.safe_load((ROOT/'config/sources.yaml').read_text())['admin_layer_prefix']
    terms=''.join(eq('code_insee',c['insee']) for c in cities)
    if len(cities)>1: terms='<fes:Or>'+terms+'</fes:Or>'
    f='<fes:Filter xmlns:fes="http://www.opengis.net/fes/2.0">'+terms+'</fes:Filter>'
    wfs(prefix+':commune',f,'data/raw/admin/communes_2026.geojson')
    schema=(ROOT/'data/raw/metadata/ign_arr_schema.xml').read_text()
    assert 'name="code_insee_de_la_commune_de_rattach"' in schema
    terms=''.join(eq('code_insee_de_la_commune_de_rattach',c['insee']) for c in cities)
    if len(cities)>1:terms='<fes:Or>'+terms+'</fes:Or>'
    f='<fes:Filter xmlns:fes="http://www.opengis.net/fes/2.0">'+terms+'</fes:Filter>'
    wfs(prefix+':arrondissement_municipal',f,'data/raw/admin/municipal_arrondissements_2026.geojson')
    downloads={
      'parks/ipr_regional.geojson':'https://data.iledefrance.fr/api/explore/v2.1/catalog/datasets/espaces-verts-et-boises-surfaciques-ouverts-ou-en-projets-douverture-au-public/exports/geojson',
      'cooling/paris_reference.geojson':'https://opendata.paris.fr/api/explore/v2.1/catalog/datasets/ilots-de-fraicheur-espaces-verts-frais/exports/geojson',
      'filosofi/Filosofi2021_carreaux_200m_gpkg.zip':'https://www.insee.fr/fr/statistiques/fichier/8735162/Filosofi2021_carreaux_200m_gpkg.zip',
      'osm/ile-de-france-261208.osm.pbf':'https://download.geofabrik.de/europe/france/ile-de-france/ile-de-france-261208.osm.pbf',
      'osm/ile-de-france-261208.osm.pbf.md5':'https://download.geofabrik.de/europe/france/ile-de-france/ile-de-france-261208.osm.pbf.md5',
      'osm/ile-de-france.geojson':'https://download.geofabrik.de/europe/france/ile-de-france.geojson',
    }
    for dest,url in downloads.items():
        fetch(url,'data/raw/'+dest)
