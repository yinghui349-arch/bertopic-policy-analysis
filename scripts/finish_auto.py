"""Publish an evidence-checked, illustrated exploration without changing the frozen fit."""
from __future__ import annotations

import argparse
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

from check_interpretation import check,note
from run_auto import read,write,signs,verify,table
from auto_figures import render_snapshot
from auto_report import render


def finish(bundle,review_path,out):
    bundle,review_path,out=Path(bundle).resolve(),Path(review_path).resolve(),Path(out).resolve()
    if out.exists() or out==bundle or bundle in out.parents:
        raise ValueError('Choose a new delivery directory outside the immutable source run')
    review=read(review_path)
    checked=check(bundle,review)
    report=copy.deepcopy(verify(bundle))
    out.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix='auto-delivery-',dir=out.parent) as tmp:
        stage=Path(tmp)/'delivery'
        stage.mkdir()
        write(stage/'evidence.json',checked)
        write(stage/'agent-review.json',review)
        (stage/'interpretation.html').write_text(note(checked),encoding='utf-8')
        visualization=render_snapshot(stage/'visualization',bundle,read(bundle/'documents.json'),
                                      read(bundle/'units.json'),read(bundle/'model.json'),review)
        report['topic_visualization']=visualization
        if visualization['status'].startswith(('blocked','partial')):
            report['status']='limited'
            report['limitations'].append(visualization['reason'])
        report['agent_interpretation']=dict(question=review['question'],read_units=len(review['read_units']),
                                           total_units=len(read(bundle/'units.json')),claims=checked['claims'],
                                           limitations=review['limitations'])
        cards={c['topic']:c for c in review.get('clusters',[])}
        for topic in report['topics']:
            card=cards.get(topic['topic'],{})
            topic.update(label=card.get('label','待核'),boundary=card.get('boundary','待核'),
                          artifact_status=card.get('artifact_status','uncertain'))
        for chart in report['charts']:
            fields=['label','cue','value','denominator'] if chart.get('kind')=='matrix' else ['label','value']
            table(stage/(chart['id']+'.csv'),fields,chart['rows'])
        write(stage/'report.json',report)
        render(report,stage)
        write(stage/'manifest.json',dict(version='1.2.0',kind='reviewed_auto_delivery',publication_ready=False,
                                         source_fingerprint=checked['fingerprint'],source_run=str(bundle),files=signs(stage)))
        verify_delivery(stage)
        stage.rename(out)
    return report


def verify_delivery(folder):
    folder=Path(folder)
    manifest=read(folder/'manifest.json')
    if (manifest.get('kind')!='reviewed_auto_delivery' or manifest.get('publication_ready') is not False
            or signs(folder)!=manifest['files']):
        raise ValueError('Delivery files missing or changed')
    evidence=read(folder/'evidence.json')
    if evidence['fingerprint']!=manifest['source_fingerprint']:
        raise ValueError('Delivery source fingerprint mismatch')
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle',type=Path,nargs='?')
    parser.add_argument('review',type=Path,nargs='?')
    parser.add_argument('--out',type=Path)
    parser.add_argument('--verify',type=Path)
    args=parser.parse_args()
    try:
        if args.verify:
            verify_delivery(args.verify)
        else:
            if not args.bundle or not args.review or not args.out:
                parser.error('provide RUN REVIEW --out NEW_DELIVERY')
            report=finish(args.bundle,args.review,args.out)
            print('Illustrated exploration: '+report['topic_visualization']['status']+'. No model promotion.')
    except (OSError,KeyError,TypeError,ValueError) as exc:
        print(f'Error: {exc}',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    sys.exit(main())
