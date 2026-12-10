"""Measured stage execution and checksummed, content-addressed derived caching."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import platform
import resource
import threading
import time
from pathlib import Path
import psutil
from .common import json_text, sha256

def fingerprint(payload):return hashlib.sha256(json_text(payload).encode()).hexdigest()

class Benchmark:
    def __init__(self):self.stages=[];self.process=psutil.Process();self.begin=time.perf_counter()
    @contextmanager
    def stage(self,name):
        started=time.perf_counter();cpu=time.process_time();stop=threading.Event()
        peak=[self.process.memory_info().rss]
        def watch():
            while not stop.wait(0.02):
                try:peak[0]=max(peak[0],self.process.memory_info().rss)
                except psutil.Error:pass
        thread=threading.Thread(target=watch,daemon=True);thread.start();record={'name':name}
        try:yield record
        finally:
            stop.set();thread.join();peak[0]=max(peak[0],self.process.memory_info().rss)
            record.update({'wall_seconds':time.perf_counter()-started,'cpu_seconds':time.process_time()-cpu,
              'sampled_process_peak_rss_bytes':peak[0],'rss_sampling_interval_seconds':0.02})
            self.stages.append(record)
    def result(self):
        high=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return {'total_wall_seconds':time.perf_counter()-self.begin,'stages':self.stages,
          'process_high_water_rss_bytes':high if platform.system()=='Darwin' else high*1024,
          'memory_definition':'OS process RSS high-water mark; per-stage RSS sampled every 20 ms. Includes interpreter, libraries and resident file pages; excludes the separate API-recovery process.',
          'hardware':{'platform':platform.platform(),'cpus':psutil.cpu_count(),'ram_bytes':psutil.virtual_memory().total}}

class StageCache:
    def __init__(self,root,directory):self.root=Path(root);self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
    def load(self,name,key):
        path=self.directory/(name+'.json')
        if not path.exists():return None
        record=json.loads(path.read_text())
        if record['fingerprint']!=key:return None
        for item in record['outputs']:
            p=self.root/item['path']
            if not p.exists() or sha256(p)!=item['sha256']:return None
        return record
    def save(self,name,key,outputs,metadata):
        record={'fingerprint':key,'outputs':[{'path':str(p.relative_to(self.root)),'bytes':p.stat().st_size,'sha256':sha256(p)} for p in outputs], 'metadata':metadata}
        dest=self.directory/(name+'.json');temp=dest.with_suffix('.json.part')
        temp.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n');temp.replace(dest)
        return record
