"""Extract mainland GPKG once, with disk budget, CRC checking and SHA-256."""
import json
import shutil
import time
import zipfile
from acquire import ROOT, CFG, checksum, now

def main():
    start=time.monotonic()
    src=ROOT/'data/raw/filosofi/Filosofi2021_carreaux_200m_gpkg.zip'
    dest=ROOT/'data/unpacked/filosofi/carreaux_200m_met.gpkg'
    record=ROOT/'data/inspection/filosofi_unpack.json'
    if dest.exists() and record.exists():
        old=json.loads(record.read_text())
        if old.get('sha256'):
            assert checksum(dest)==old['sha256']
            print('Cached mainland GeoPackage, verified');return
        # Migration of initial extraction record; ZIP member CRC was checked by zipfile during extraction.
        old.update({'sha256':checksum(dest),'archive_sha256':checksum(src),'path':str(dest.relative_to(ROOT))})
        record.write_text(json.dumps(old,indent=2)+'\n');return
    with zipfile.ZipFile(src) as z:
        member=z.getinfo('carreaux_200m_met.gpkg')
        assert member.file_size<2*1024**3, 'Unpacked member exceeds 2 GiB budget'
        assert shutil.disk_usage(ROOT).free-member.file_size>CFG['min_free_disk_bytes']
        dest.parent.mkdir(parents=True,exist_ok=True)
        part=dest.with_suffix('.gpkg.part')
        with z.open(member) as a,part.open('wb') as b:shutil.copyfileobj(a,b,1024*1024)
        assert part.stat().st_size==member.file_size
        part.rename(dest)
    record.parent.mkdir(parents=True,exist_ok=True)
    record.write_text(json.dumps({'path':str(dest.relative_to(ROOT)),'member':member.filename,
      'bytes':member.file_size,'compressed_bytes':member.compress_size,'sha256':checksum(dest),
      'archive_sha256':checksum(src),'extracted_at':now(),'duration_s':round(time.monotonic()-start,3),
      'reason':'Indexed read-only spatial queries; original national ZIP retained once'},indent=2)+'\n')

if __name__=='__main__': main()
