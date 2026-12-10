"""Budgeted HTTP acquisition; immutable successful raw files and atomic sidecars.

CLI: .venv/bin/python scripts/acquire.py URL relative/destination [--id ID]
All network acquisition in this project should use fetch(), including metadata.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests
import yaml

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / 'config/sources.yaml').read_text())['budgets']
SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'UrbanParkResearch/1.0 (research proof of concept)'

def now():
    return datetime.now(ZoneInfo('Europe/Paris')).isoformat()

def checksum(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()

def event(record):
    p = ROOT / 'data/acquisition_events.jsonl'
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('a') as f:
        f.write(json.dumps(record, ensure_ascii=False) + '\n')

def raw_size():
    roots = [ROOT / 'data/raw']
    return sum(p.stat().st_size for r in roots if r.exists() for p in r.rglob('*')
               if p.is_file() and (r.name != 'literature' or p.suffix == '.pdf'))

def fetch(url, dest, resource_id=None, max_bytes=None):
    dest = ROOT / dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    sidecar = Path(str(dest) + '.download.json')
    limit = min(max_bytes or CFG['max_resource_bytes'], CFG['max_resource_bytes'])
    start = time.monotonic()
    record = {'id': resource_id or dest.stem, 'source_url': url,
              'path': str(dest.relative_to(ROOT)), 'started_at': now()}
    if dest.exists():
        if not sidecar.exists():
            raise RuntimeError(f'Refusing to overwrite untracked file: {dest}')
        old = json.loads(sidecar.read_text())
        if old.get('source_url') != url or checksum(dest) != old['sha256']:
            raise RuntimeError(f'Cache URL or checksum mismatch: {dest}')
        event({**record, 'status': 'CACHED', 'duration_s': time.monotonic()-start})
        return old
    part = Path(str(dest) + '.part')
    statepath = Path(str(part) + '.json')
    for attempt in range(1, CFG['retries'] + 1):
        try:
            # HEAD is advisory; streamed bytes remain strictly bounded.
            head = SESSION.head(url, timeout=30, allow_redirects=True)
            length = head.headers.get('Content-Length')
            expected = int(length) if length and length.isdigit() else None
            validator = head.headers.get('ETag') or head.headers.get('Last-Modified')
            previous = json.loads(statepath.read_text()) if statepath.exists() else {}
            if part.exists() and (previous.get('source_url') != url or
                    not validator or previous.get('validator') != validator):
                part.unlink()
            offset = part.stat().st_size if part.exists() else 0
            disk = shutil.disk_usage(ROOT)
            budget_left = CFG['max_total_raw_bytes'] - raw_size() + offset
            record.update({'head_status': head.status_code, 'expected_bytes': expected,
                           'free_disk_before_bytes': disk.free, 'budget_left_bytes': budget_left})
            if expected and expected > limit:
                raise ValueError(f'Resource exceeds per-resource budget: {expected} > {limit}')
            if expected and expected > budget_left:
                raise ValueError(f'Resource exceeds total raw budget: {expected} > {budget_left}')
            if disk.free - (expected or limit) < CFG['min_free_disk_bytes']:
                raise ValueError('Insufficient reserved disk space')
            headers = {'Range': f'bytes={offset}-', 'If-Range': validator} if offset and validator else {}
            with SESSION.get(url, headers=headers, stream=True,
                             timeout=(30, CFG['request_timeout_seconds'])) as r:
                r.raise_for_status()
                if offset and r.status_code == 206:
                    if not r.headers.get('Content-Range', '').startswith(f'bytes {offset}-'):
                        raise RuntimeError('Invalid Content-Range; refusing corrupt resume')
                    mode = 'ab'
                else:
                    offset, mode = 0, 'wb'
                statepath.write_text(json.dumps({'source_url': url, 'validator': validator}))
                count = offset
                with part.open(mode) as f:
                    for chunk in r.iter_content(1024 * 1024):
                        if chunk:
                            count += len(chunk)
                            if count > min(limit, budget_left):
                                raise ValueError('Stream exceeded configured download budget')
                            # Share the raw-data budget across concurrent processes.
                            lockpath=ROOT/'data/.acquisition_budget.lock'
                            lockpath.parent.mkdir(parents=True,exist_ok=True)
                            with lockpath.open('a') as lock:
                                fcntl.flock(lock,fcntl.LOCK_EX)
                                if raw_size()+len(chunk)>CFG['max_total_raw_bytes']:
                                    raise ValueError('Concurrent downloads exceeded total raw budget')
                                f.write(chunk)
                                f.flush()
                                fcntl.flock(lock,fcntl.LOCK_UN)
                if expected and not r.headers.get('Content-Encoding') and count != expected:
                    raise IOError(f'Truncated/mutated resource: {count} != {expected}')
                record.update({'final_url': r.url, 'content_type': r.headers.get('Content-Type'),
                               'etag': r.headers.get('ETag'), 'last_modified': r.headers.get('Last-Modified')})
            part.rename(dest)
            statepath.unlink(missing_ok=True)
            record.update({'status': 'DOWNLOADED', 'acquired_at': now(), 'bytes': dest.stat().st_size,
                           'sha256': checksum(dest), 'duration_s': round(time.monotonic()-start, 3), 'attempt': attempt})
            sidecar.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n')
            event(record)
            print(f"{record['status']} {record['path']} {record['bytes']} bytes", flush=True)
            return record
        except Exception as exc:
            event({**record, 'status': 'FAILED_ATTEMPT', 'attempt': attempt, 'error': str(exc),
                   'duration_s': round(time.monotonic()-start, 3), 'at': now()})
            if isinstance(exc, ValueError) or attempt == CFG['retries']:
                raise
            time.sleep(min(2 ** attempt, 8))

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url')
    parser.add_argument('destination')
    parser.add_argument('--id')
    args = parser.parse_args()
    fetch(args.url, args.destination, args.id)
