"""Release acquisition can start from service contracts, without private diagnostics."""
from pathlib import Path
from types import SimpleNamespace
import runpy,sys,json
from urllib.parse import urlparse,parse_qs
import yaml
ROOT=Path(__file__).resolve().parents[1]

def test_core_acquisition_uses_registry_for_municipalities_and_children(tmp_path,monkeypatch):
    metadata=tmp_path/'data/raw/metadata';metadata.mkdir(parents=True)
    (metadata/'ign_commune_schema.xml').write_text('<x name="code_insee"/>')
    (metadata/'ign_arr_schema.xml').write_text('<x name="code_insee_de_la_commune_de_rattach"/>')
    config=tmp_path/'config';config.mkdir()
    (config/'cities.yaml').write_text(yaml.safe_dump({'cities':[{'name':'Cachan','insee':'94016'}]}))
    (config/'sources.yaml').write_text('admin_layer_prefix: ADMINEXPRESS-COG.2026\n')
    calls=[];monkeypatch.setitem(sys.modules,'acquire',SimpleNamespace(ROOT=tmp_path,fetch=lambda url,dest:calls.append((url,dest))))
    runpy.run_path(str(ROOT/'scripts/acquire_core.py'),run_name='__main__')
    wfs=[(parse_qs(urlparse(u).query),p) for u,p in calls if 'GetFeature' in u]
    assert len(wfs)==2
    assert all('94016' in q['FILTER'][0] and '75056' not in q['FILTER'][0] for q,_ in wfs)
    assert wfs[1][1]=='data/raw/admin/municipal_arrondissements_2026.geojson'
    assert 'code_insee_de_la_commune_de_rattach' in wfs[1][0]['FILTER'][0]
    assert all('research/' not in p for _,p in calls)

def test_reconstruction_plan_is_nonexecuting_by_default(monkeypatch,capsys):
    monkeypatch.setattr(sys,'argv',['reproduce.py'])
    module=runpy.run_path(str(ROOT/'scripts/reproduce.py'),run_name='__main__')
    plan=json.loads(capsys.readouterr().out)
    assert plan['executes'] is False
    assert len(plan['commands'])==10
    assert all((ROOT/c[1]).is_file() for c in plan['commands'])
