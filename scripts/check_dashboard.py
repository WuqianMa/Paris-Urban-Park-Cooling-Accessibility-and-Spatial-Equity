"""Check a served static dashboard and one registry city without GIS dependencies."""
import argparse,hashlib,json
from urllib.request import urlopen

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--url',default='http://127.0.0.1:8000');p.add_argument('--city',default='94016');args=p.parse_args()
    count=0
    def get(path):
        nonlocal count
        with urlopen(args.url.rstrip('/')+'/'+path,timeout=30) as response:
            assert response.status==200
            body=response.read();count+=1
        return body
    html=get('').decode();assert 'research findings' in html.lower() and 'OpenStreetMap' in html
    for path in ['styles.css','research.css','app.mjs','model.mjs','research.mjs','research-model.mjs']:assert get(path)
    manifest=json.loads(get('data/bundle_manifest.json'));catalog=json.loads(get('data/catalog.json'))
    city=next(c for c in catalog['cities'] if c['city_id']==args.city)
    for name in [city['aggregate_asset'],city['scenario_asset'],city['size_difference_asset'],'accessible_components.geojson','population_grids.geojson','study_areas.geojson','source_licences.json','provenance.json']:
        body=get('data/'+name);assert hashlib.sha256(body).hexdigest()==manifest['files'][name]['sha256']
    grid=json.loads(get('data/'+city['scenario_asset']));rows=[dict(zip(grid['columns'],r)) for r in grid['rows']]
    core={e['experiment_id'] for e in catalog['experiments'] if e['core_matrix']};assert len(core)==12
    by_grid={}
    for row in rows:
        if row['experiment_id'] in core:by_grid.setdefault((row['grid_index'],row['entrance_scenario']),set()).add(row['experiment_id'])
    assert len(by_grid)==city['grid_count']*len(catalog['controls']['entrances'])
    assert all(v==core for v in by_grid.values())
    context=json.loads(get('data/research_context.json'));assert context['initial_geometry_audit']['eligible_components']>0
    print(json.dumps({'city':city['name'],'city_id':args.city,'http_requests_passed':count,'core_scenarios':12,'grid_count':city['grid_count'],'private_files_required':False},indent=2))
if __name__=='__main__':main()
