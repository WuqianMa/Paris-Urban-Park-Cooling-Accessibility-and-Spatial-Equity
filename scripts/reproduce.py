"""Show or execute the ordered acquisition and processing plan. Dry run is default."""
import argparse,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PLAN=[('acquire_metadata.py',[]),('acquire_core.py',[]),('unpack_filosofi.py',[]),('acquire_vegetation.py',[]),('recover_apur_masks.py',[]),('run_phase1a.py',[]),('verify_phase1a_rasters.py',[]),('run_phase1bc.py',[]),('run_phase1de.py',[]),('run_park_size.py',[])]
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');p.add_argument('--from-step',choices=[x[0] for x in PLAN]);args=p.parse_args()
    plan=PLAN[next((i for i,x in enumerate(PLAN) if x[0]==args.from_step),0):]
    print(json.dumps({'executes':args.execute,'commands':[['python','scripts/'+s,*flags] for s,flags in plan]},indent=2),flush=True)
    if args.execute:
        for script,flags in plan:subprocess.run([sys.executable,str(ROOT/'scripts'/script),*flags],cwd=ROOT,check=True)
if __name__=='__main__':main()
