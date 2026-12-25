"""Adapt a frozen auto fit to the existing static renderer; never promote a model."""
from __future__ import annotations

from collections import Counter,defaultdict
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf-8')


def table(path,fields,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        wr=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore')
        wr.writeheader()
        wr.writerows(rows)


def export_snapshot(destination,run_folder,docs,units,model,review=None):
    destination.mkdir(parents=True,exist_ok=False)
    source=Path(run_folder)/model['artifacts']['directory']
    for name in ['topics.json','display_projection.csv','display_projection.json']:
        if (source/name).is_file():
            shutil.copyfile(source/name,destination/name)
    write(destination/'run.json',dict(embedding_cache=dict(cache_sha256=model['settings']['embedding_sha256'])))
    write(destination/'study-contract.json',dict(assurance_level='exploratory',route='long-document' if any(u['route']=='long-document' for u in units) else 'network-short',
                                               adapter_only=True,claim_scope='exploratory_only',permitted_for_final_selection=False))
    counts=Counter(model['assignments'])
    cards={r['topic']:r for r in (review or {}).get('clusters',[])}
    catalog=[]
    for topic,count in sorted(counts.items()):
        card=cards.get(topic,{})
        status=card.get('artifact_status','uncertain')
        if status not in {'artifact','substantive','uncertain'}:
            raise ValueError('Unsupported artifact_status in reviewed topic card')
        catalog.append(dict(topic_id=topic,topic_uid=f'auto-pilot:t{topic}',
                            label=card.get('label',f'候选簇 {topic}' if topic!=-1 else '未归类'),
                            artifact_status=status,span_count=count,boundary=card.get('boundary','尚未原文复核'),
                            review_status='agent_exploratory' if card else 'pending_original_text_review'))
    table(destination/'topic-catalog.csv',['topic_id','topic_uid','label','artifact_status','span_count','boundary','review_status'],catalog)
    assignments=[]
    parent_weights=defaultdict(Counter)
    for unit,t,prob in zip(units,model['assignments'],model['probabilities'],strict=True):
        weight=sum(not c.isspace() for c in unit['text'])
        assignments.append(dict(unit_id=unit['unit_id'],topic_id=t,topic_uid=f'auto-pilot:t{t}',
                                parent_doc_id=unit['parent_doc_id'],valid_chars=weight,membership=prob))
        parent_weights[unit['parent_doc_id']][t]+=weight
    table(destination/'assignments.csv',['unit_id','topic_id','topic_uid','parent_doc_id','valid_chars','membership'],assignments)
    table(destination/'document-inventory.csv',['doc','year','group','tier','title','source'],
          [dict(doc=d['document_id'],year=d['year'],group=d['group'],tier=d.get('tier',''),title=d.get('title',''),source=d['source']) for d in docs])
    parents=[]
    for parent,weights in parent_weights.items():
        total=sum(weights.values())
        for t,weight in weights.items():
            parents.append(dict(parent_doc_id=parent,topic_id=t,topic_uid=f'auto-pilot:t{t}',valid_chars=weight,
                                analyzed_parent_chars=total,within_parent_share=weight/total))
    table(destination/'parent-topic-distribution.csv',['parent_doc_id','topic_id','topic_uid','valid_chars','analyzed_parent_chars','within_parent_share'],parents)
    return catalog


def render_snapshot(folder,run_folder,docs,units,model,review=None):
    if model.get('status')!='fitted':
        return dict(status='not_applicable',reason='No fitted topic snapshot',figures=[])
    if not model.get('artifacts'):
        return dict(status='blocked_missing_inputs',reason='旧试跑没有保存向量、词权重和投影，需从原文重新运行；禁止捏造坐标或权重。',figures=[])
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=False)
    catalog=export_snapshot(folder/'inputs',run_folder,docs,units,model,review)
    requested=['keywords','map','prevalence','similarity','concentration']
    blocked=[]
    if not any(r['artifact_status']!='artifact' and r['topic_id']!=-1 for r in catalog):
        blocked.append(dict(id='keywords',reason='原文复核后没有可作为重点展示的实质/待核簇，不能强制命名格式簇。'))
    if not all((folder/'inputs'/name).is_file() for name in ['display_projection.csv','display_projection.json']):
        blocked.append(dict(id='map',reason=model['artifacts'].get('projection_reason','缺少冻结投影及其来源。')))
    available=[name for name in requested if name not in {r['id'] for r in blocked}]
    command=[sys.executable,'-X','utf8','-B',str(Path(__file__).with_name('plot_topics.py')),
             str(folder/'inputs'),'--candidate','auto-pilot','--provisional','--figures',*available,
             '--out',str(folder/'figures'),'--unit-label','政策片段','--notebooks']
    highlights=(review or {}).get('figure_highlights')
    if highlights is not None:
        eligible={r['topic_id'] for r in catalog if r['topic_id']!=-1 and r['artifact_status']!='artifact'}
        if (not isinstance(highlights,list) or not 1<=len(highlights)<=8 or len(set(highlights))!=len(highlights)
                or any(type(t) is not int or t not in eligible for t in highlights)):
            raise ValueError('figure_highlights must name one to eight existing non-artifact cluster IDs')
        command.extend(['--highlight',','.join(map(str,highlights))])
    try:
        result=subprocess.run(command,capture_output=True,text=True,encoding='utf-8',timeout=240,check=False)
        if result.returncode:
            raise ValueError(result.stderr.strip()[-1200:] or result.stdout.strip()[-1200:] or 'renderer failed')
        manifest=json.loads((folder/'figures/render-manifest.json').read_text(encoding='utf-8'))
    except (ImportError,OSError,ValueError,subprocess.TimeoutExpired) as exc:
        status=dict(status='blocked_render_error',reason=f'{type(exc).__name__}: {exc}',
                    figures=[],requested=requested,inputs_preserved=True)
        write(folder/'status.json',status)
        return status
    from figure_delivery import FIGURE_TEXT
    from plot_topics import FIGURE_NAMES
    figures=[]
    for name,parameters in manifest['figures'].items():
        stem=FIGURE_NAMES[name]
        png=folder/'figures'/f'{stem}.png'
        figures.append(dict(id=name,png=str(png.relative_to(folder.parent)).replace('\\','/'),
                            svg=str((folder/'figures'/f'{stem}.svg').relative_to(folder.parent)).replace('\\','/'),
                            data=str((folder/'figures'/f'{stem}.csv').relative_to(folder.parent)).replace('\\','/'),
                            title=stem.split('_',1)[1],caption=FIGURE_TEXT[name][1],
                            semantic_status='agent_exploratory_review' if review else 'pending_original_text_review',
                            sha256=hashlib.sha256(png.read_bytes()).hexdigest()))
    reason='原文复核后的探索图，未作正式模型选择。' if review else '候选簇诊断图；名称待原文复核，不能据此确定主题含义。'
    if blocked:
        reason+=' 部分图阻塞：'+'；'.join(r['id']+' '+r['reason'] for r in blocked)
    status=dict(status='partial_missing_inputs' if blocked else 'rendered',reason=reason,
                figures=figures,requested=requested,blocked=blocked,provisional=True,publication_ready=False)
    write(folder/'status.json',status)
    return status
