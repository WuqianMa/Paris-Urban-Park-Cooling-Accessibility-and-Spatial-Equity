"""Do not leak GIS CLI arguments into the standalone static dashboard builder."""
import runpy
import subprocess
import sys
from pathlib import Path

def test_size_wrapper_starts_builder_with_its_own_argument_list(monkeypatch):
    from park_size import pipeline
    calls=[]
    monkeypatch.setattr(pipeline,'main',lambda:calls.append('processing_already_validated'))
    monkeypatch.setattr(subprocess,'run',lambda args,check:calls.append((args,check)))
    monkeypatch.setattr(sys,'argv',['run_park_size.py','--run-label','example'])
    monkeypatch.setattr(sys,'path',list(sys.path))
    script=Path(__file__).resolve().parents[1]/'scripts/run_park_size.py'
    runpy.run_path(str(script),run_name='__main__')
    assert calls[0]=='processing_already_validated'
    assert calls[1]==([sys.executable,str(script.with_name('build_dashboard.py'))],True)
