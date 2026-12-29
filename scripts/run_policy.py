"""Start the policy-first Agent workflow; leave explicit semantic coding tasks."""
import argparse
from pathlib import Path
import subprocess
import sys
from policy_tools import prepare,read,write

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--config',type=Path,default=Path(__file__).resolve().parents[1]/'assets/instrument-config.json')
    args,extra=p.parse_known_args()
    if args.out.exists():p.error('Use a new output directory')
    args.out.mkdir(parents=True)
    command=[sys.executable,'-X','utf8','-B',str(Path(__file__).with_name('run_auto.py')),str(args.input),'--out',str(args.out/'corpus'),*extra]
    result=subprocess.run(command,check=False)
    if result.returncode:raise SystemExit(result.returncode)
    prepare(args.out/'corpus',read(args.config),args.out/'coding')
    write(args.out/'policy-workflow.json',dict(version='1.3.0',status='awaiting_agent_coding',
          next='Read references/policy-instrument-atlas.md. Complete coding/bundle.json and coverage.json, then build and interpret the atlas in the same Agent task.',
          extraction_is_not_semantic_coding=True))
    print('Prepared corpus and per-unit coding tasks. Agent must finish coding, atlas build and interpretation.')

if __name__=='__main__':main()
