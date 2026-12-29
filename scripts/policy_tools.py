"""Evidence-linked policy instrument atlas. Python 3.10+; plot requires matplotlib.

prepare consumes run_auto output; build consumes reviewed policy-coding/1.
Semantic coding is performed by the invoking Agent, never by substring counting.
"""
import argparse
from collections import defaultdict, Counter
import csv
import hashlib
import html
import json
from pathlib import Path
import shutil

from validate_policy_bundle import validate, require

FIELDS = ('instrument', 'goal', 'actor', 'stage', 'target')

def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))

def write(p, value):
    Path(p).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')

def fingerprint(bundle):
    return hashlib.sha256(json.dumps(bundle, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

def prepare(run, config, out):
    from run_auto import verify
    verify(run)
    docs, units = read(run/'documents.json'), read(run/'units.json')
    require(not out.exists(), 'Use a new output directory')
    out.mkdir(parents=True)
    (out/'sources').mkdir()
    ds=[]
    for d in docs:
        name='sources/'+d['document_id']+'.txt'
        (out/name).write_text(d['text'],encoding='utf-8')
        ds.append(dict(document_id=d['document_id'],source_path=name,source=d['source']))
    us=[dict(unit_id=u['unit_id'],document_id=u['parent_doc_id'],start=u['start_offset'],end=u['end_offset']) for u in units]
    bundle=dict(schema_version='policy-coding/1',config=config,documents=ds,units=us,evidence=[],runs=[],assertions=[],relations=[])
    write(out/'bundle.json',bundle)
    write(out/'coverage.json',dict(scope='full_registered_units',reviews=[]))
    tasks=[dict(unit_id=u['unit_id'],document_id=u['parent_doc_id'],start=u['start_offset'],end=u['end_offset'],
                text=u['text'],heading=u.get('heading',''),required_fields=list(FIELDS)) for u in units]
    with (out/'coding-tasks.jsonl').open('w',encoding='utf-8') as f:
        for t in tasks:f.write(json.dumps(t,ensure_ascii=False)+'\n')
    write(out/'preparation.json',dict(source_run=str(run.resolve()),source_fingerprint=read(run/'profile.json')['fingerprint'],
                                   status='awaiting_agent_coding',units=len(us),documents=len(ds)))

def analyze(bundle, base, coverage):
    checked=validate(bundle,base)
    cfg=bundle['config']; atlas=cfg['instrument_atlas']
    tools=atlas['tools']; require(bool(tools),'Define instrument_atlas.tools')
    require(set(tools)==set(cfg['codebook']['fields']['instrument']['labels']),'Tool taxonomy and labels must match')
    require(all(v.get('label') and v.get('family') for v in tools.values()),'Each tool needs label and family')
    units={u['unit_id']:u for u in bundle['units']}; docs={d['document_id']:d for d in bundle['documents']}
    require(coverage.get('scope')=='full_registered_units','Declare full registered coding scope')
    reviews=coverage.get('reviews',[])
    require(len(reviews)==len(units) and len({r['unit_id'] for r in reviews})==len(units),'Every unit needs one review record')
    for r in reviews:
        require(r['unit_id'] in units and r.get('reviewer_id') and set(FIELDS)<=set(r.get('reviewed_fields',[])),'Incomplete unit review')
        require({'serves','uses','located_at','targets'}<=set(r.get('reviewed_relations',[])),'Review relation absence as well as field presence')
    aa={a['assertion_id']:a for a in bundle['assertions']}
    eligible={i:aa[i] for i in checked['eligible_assertion_ids']}
    # A completed review must explicitly account for each field, including absence/uncertainty.
    accounted={(a['unit_id'],a['field_id']) for a in aa.values() if a['review_status']!='rejected'}
    require(all((u,f) in accounted for u in units for f in FIELDS),'Missing field states; record absence/NA/uncertainty explicitly')
    doc_of=lambda a:units[a['unit_id']]['document_id']
    support_doc={i:doc_of(a) for i,a in aa.items()}
    support_doc.update({r['relation_id']:doc_of(aa[r['source_id']]) for r in bundle['relations']})
    tool_docs={t:set() for t in tools}; family_docs=defaultdict(set); goal_docs=defaultdict(set)
    assertions_by_tool=defaultdict(list)
    for ident,a in eligible.items():
        if a['field_id']=='instrument':
            require(a['value'] in tools,'Unknown tool')
            tool_docs[a['value']].add(doc_of(a)); family_docs[tools[a['value']]['family']].add(doc_of(a)); assertions_by_tool[a['value']].append(ident)
        if a['field_id']=='goal' and a['evidence_basis']=='explicit':goal_docs[a['value']].add(doc_of(a))
    # Unknown/unreviewed presence is not an observed absence. Refuse biased rates.
    unresolved=[a['assertion_id'] for a in aa.values() if a['review_status']!='rejected' and a['field_id'] in {'instrument','goal'} and
                (a['state']=='uncertain' or a['review_status'] in {'unreviewed','uncertain'} or
                 (a['state']=='present' and a['review_status']=='confirmed' and a['evidence_basis']=='inferred'))]
    require(not unresolved,'Resolve instrument/goal uncertainty before atlas rates: '+','.join(unresolved[:10]))
    for u in units:
        for f in ('instrument','goal'):
            states={a['state'] for a in aa.values() if a['unit_id']==u and a['field_id']==f and a['review_status']=='confirmed'}
            require(bool(states) and not ('present' in states and len(states)>1),'Missing or conflicting final field decision')
    rows=[]
    def add(view,group,tool,numer,denom,support=()):
        numer=set(numer);denom=set(denom)
        require(numer<=denom,'Numerator outside denominator')
        rows.append(dict(view=view,group=str(group),tool=tool,numerator=len(numer),denominator=len(denom),
                         value=100*len(numer)/len(denom) if denom else None,
                         document_ids=sorted(numer),denominator_ids=sorted(denom),support_ids=sorted(i for i in set(support) if support_doc.get(i) in numer)))
    all_docs=set(docs)
    for t,ids in tool_docs.items():add('coverage','全部文件',t,ids,all_docs,assertions_by_tool[t])
    for f in dict.fromkeys(t['family'] for t in tools.values()):add('family','全部文件',f,family_docs[f],all_docs,[i for t in tools if tools[t]['family']==f for i in assertions_by_tool[t]])
    missing={}
    for view,key in [('topic','topic'),('period','period')]:
        # Partial metadata must not silently disappear from denominators.
        if not all(d.get(key) for d in docs.values()):missing[view]='需要每份文件经核查的 '+key+'；未从文件名猜测或用片段主题代替文件主题';continue
        groups=sorted({str(d[key]) for d in docs.values()})
        if key=='period':
            order=atlas.get('period_order',[])
            require(set(order)==set(groups) and len(order)==len(groups),'period_order must list all periods exactly once')
            groups=order
        for g in groups:
            den={d for d in docs if str(docs[d][key])==g}
            for t in tools:add(view,g,t,den&tool_docs[t],den,assertions_by_tool[t])
    relsets=defaultdict(set); relids=defaultdict(list)
    relation_types={'serves':('instrument','goal','goal'), 'uses':('actor','instrument','actor'),
                    'located_at':('instrument','stage','stage'),'targets':('instrument','target','target')}
    for r in bundle['relations']:
        if r['relation_type'] not in relation_types:continue
        sf,tf,view=relation_types[r['relation_type']]
        a,b=aa[r['source_id']],aa[r['target_id']]
        require(a['field_id']==sf and b['field_id']==tf,'Invalid atlas relation endpoint types')
        require(doc_of(a)==doc_of(b),'Atlas relations must be within a document')
        if r['relation_id'] not in checked['eligible_relation_ids'] or r['evidence_basis']!='explicit':continue
        if view=='goal' and b['evidence_basis']!='explicit':continue
        tool=a['value'] if sf=='instrument' else b['value']; group=b['value'] if sf=='instrument' else a['value']
        relsets[view,group,tool].add(doc_of(a));relids[view,group,tool].append(r['relation_id'])
    goals=cfg['codebook']['fields']['goal'].get('labels',sorted(goal_docs))
    for goal in goals:
        for t in tools:add('goal',goal,t,relsets['goal',goal,t],goal_docs[goal],relids['goal',goal,t])
    periods=atlas.get('period_order',[])
    if 'period' not in missing:
        for p in periods:
            pdocs={d for d in docs if docs[d]['period']==p}
            for g in goals:
                for t in tools:add('goal_period',p+' | '+g,t,relsets['goal',g,t]&pdocs,goal_docs[g]&pdocs,relids['goal',g,t])
        indexed={(r['group'],r['tool']):r for r in rows if r['view']=='goal_period'}
        for p,q in zip(periods,periods[1:]):
            for g in goals:
                for t in tools:
                    a,b=indexed[p+' | '+g,t],indexed[q+' | '+g,t]
                    rows.append(dict(view='delta',group=p+' → '+q+' | '+g,tool=t,
                        value=b['value']-a['value'] if a['value'] is not None and b['value'] is not None else None,
                        before=a,after=b))
    else:missing['delta']='需要完整时期元数据与 period_order'
    for view,field in [('actor','actor'),('stage','stage'),('target','target')]:
        groups=sorted({k[1] for k in relsets if k[0]==view})
        if not groups:missing[view]='尚无已确认的明示关系';continue
        for g in groups:
            # denominator = documents explicitly identifying this dimension value
            den={doc_of(a) for a in eligible.values() if a['field_id']==field and a['value']==g and a['evidence_basis']=='explicit'}
            for t in tools:add(view,g,t,relsets[view,g,t]&den,den,relids[view,g,t])
    combos=defaultdict(set)
    for d in docs:combos[tuple(t for t in tools if d in tool_docs[t])].add(d)
    for combo,ids in combos.items():add('combination',' + '.join(combo) or '未识别工具','combination',ids,all_docs,[i for t in combo for i in assertions_by_tool[t]])
    for t in tools:
        for u in tools:add('jaccard',t,u,tool_docs[t]&tool_docs[u],tool_docs[t]|tool_docs[u],assertions_by_tool[t]+assertions_by_tool[u])
    return dict(rows=rows,missing=missing,validation=checked,tools=tools,coverage=coverage,
                bundle_fingerprint=fingerprint(bundle),scope='exploratory_text_description',
                limitations=['仅限登记文本及复核编码；复核身份不证明独立人工准确性。','文件覆盖不衡量投入、执行力度或效果；工具共现不证明互补协同。'])

def build(path,coverage_path,out):
    bundle=read(path);result=analyze(bundle,path.parent,read(coverage_path))
    require(not out.exists(),'Use a new output directory')
    out.mkdir(parents=True)
    write(out/'atlas.json',result)
    # Portable frozen evidence and full source texts, not absolute-path links.
    frozen=out/'evidence';frozen.mkdir()
    for d in bundle['documents']:
        dest=frozen/d['source_path'];dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path.parent/d['source_path'],dest)
    write(frozen/'bundle.json',bundle);write(frozen/'coverage.json',read(coverage_path))
    names=['view','group','tool','numerator','denominator','value','document_ids','denominator_ids','support_ids','before','after']
    with (out/'statistics.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=names);w.writeheader()
        for r in result['rows']:w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in r.items()})
    write(out/'interpretation-queue.json',dict(status='awaiting_agent_interpretation',requirements=['每张图写发现、条款依据、反例检索范围与解释边界','不得用数值自动判定工具过度或不足'],views=sorted({r['view'] for r in result['rows']})))
    render(out,result)
    files={p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in out.rglob('*') if p.is_file()}
    write(out/'manifest.json',dict(version='1.3.0',files=files))

def render(out,result):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    import numpy as np
    available={f.name for f in font_manager.fontManager.ttflist}
    font=next((n for n in ['Microsoft YaHei','Noto Sans CJK SC','Noto Sans SC','SimHei','PingFang SC'] if n in available),None)
    require(font is not None,'Install a Chinese font (Microsoft YaHei, Noto Sans CJK SC or SimHei) before rendering')
    plt.rcParams.update({'font.family':font,'svg.fonttype':'none','axes.unicode_minus':False})
    titles={'coverage':'工具文件覆盖率','family':'工具大类覆盖率','topic':'主题—工具覆盖率','period':'阶段—工具覆盖率',
            'goal':'目标—工具明示服务率','delta':'目标—工具服务率阶段变化','actor':'主体—工具明示职责',
            'stage':'治理环节—工具配置','target':'适用对象—工具配置','combination':'工具共同配置组合','jaccard':'工具文件共现 Jaccard'}
    blocks=[];figs=[]
    tools=result['tools'];label=lambda t:tools.get(t,{}).get('label',t)
    for view,title in titles.items():
        rows=[r for r in result['rows'] if r['view']==view]
        if not rows:continue
        fig=None
        if view in {'coverage','family','combination'}:
            labels=[label(r['tool']) if view!='combination' else ' + '.join(label(t) for t in r['group'].split(' + ')) for r in rows]
            fig,ax=plt.subplots(figsize=(10,max(3,len(rows)*.4+1)),layout='constrained')
            bars=ax.barh(labels,[r['value'] for r in rows],color='#38657B');ax.invert_yaxis();ax.set_xlim(0,140)
            ax.bar_label(bars,labels=[f"{r['numerator']}/{r['denominator']} ({r['value']:.1f}%)" for r in rows],padding=3,fontsize=8)
            ax.set_xlabel('文件覆盖率 %（多标签可重叠）' if view!='combination' else '互斥的完整工具组合：文件占比 %')
        else:
            groups=list(dict.fromkeys(r['group'] for r in rows));ts=list(dict.fromkeys(r['tool'] for r in rows))
            # Paginate tall matrices; do not drop rare rows or low-count tools.
            for start in range(0,len(groups),18):
                gs=groups[start:start+18];lookup={(r['group'],r['tool']):r['value'] for r in rows}
                vals=np.array([[np.nan if lookup[g,t] is None else lookup[g,t] for t in ts] for g in gs])
                fig,ax=plt.subplots(figsize=(max(9,len(ts)*.8),max(3,len(gs)*.43+2.5)),layout='constrained')
                cmap=plt.get_cmap('BrBG' if view=='delta' else 'Blues').with_extremes(bad='#dddddd')
                im=ax.imshow(vals,aspect='auto',cmap=cmap,vmin=-100 if view=='delta' else 0,vmax=100)
                ax.set_xticks(range(len(ts)),[label(t) for t in ts],rotation=35,ha='right');ax.set_yticks(range(len(gs)),[label(g) if view=='jaccard' else g for g in gs])
                for i,g in enumerate(gs):
                    for j,t in enumerate(ts):
                        v=lookup[g,t];ax.text(j,i,'NA' if v is None else f'{v:.1f}',ha='center',va='center',fontsize=7,color='white' if v is not None and (abs(v)>65 if view=='delta' else v>60) else 'black')
                fig.colorbar(im,ax=ax,label='百分点' if view=='delta' else '%');ax.set_title(title)
                name=f'{view}-{start//18+1}';savefig(fig,out,name);figs.append(name);plt.close(fig)
                blocks.append((title,name,rows))
            continue
        ax.set_title(title);savefig(fig,out,view);figs.append(view);plt.close(fig);blocks.append((title,view,rows))
    e=lambda v:html.escape(str(v))
    body=['<!doctype html><meta charset="utf-8"><title>政策工具图谱</title><style>body{font:16px sans-serif;max-width:1200px;margin:32px auto;padding:20px}img{width:100%}td,th{padding:5px;border-bottom:1px solid #ddd}pre{white-space:pre-wrap}</style><h1>政策工具多角度图谱</h1>',
          '<p>探索性文本描述；统计与证据可复算。解释仍需 Agent 回读条款并完成 interpretation-queue.json 中的任务。</p>',
          '<p><a href="statistics.csv">全部统计底表</a> · <a href="evidence/bundle.json">编码、原文位置与关系证据</a></p>']
    for title,name,rows in blocks:
        body.append(f'<h2>{e(title)}</h2><img src="{name}.png"><p>分子、分母与支持ID见底表。NA为无适用分母；0表示当前明示口径下未识别到关系。</p>')
        if name.startswith('delta'):body.append('<p>阶段差值同时保留 before/after 原始率、分子及分母，不将差值0解释为没有工具。</p>')
    body.append('<h2>未生成视角及原因</h2><pre>'+e(json.dumps(result['missing'],ensure_ascii=False,indent=2))+'</pre>')
    body.append('<h2>解释边界</h2><ul>'+''.join('<li>'+e(v)+'</li>' for v in result['limitations'])+'</ul>')
    (out/'report.html').write_text('\n'.join(body),encoding='utf-8')
    write(out/'figure-plan.json',dict(generated=figs,blocked=result['missing']))

def savefig(fig,out,name):
    for ext in ('svg','png','pdf'):fig.savefig(out/(name+'.'+ext),dpi=300)

def verify_atlas(out):
    m=read(out/'manifest.json')
    actual={p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in out.rglob('*') if p.is_file() and p!=out/'manifest.json'}
    require(actual==m['files'],'Changed/missing atlas files')
    result=analyze(read(out/'evidence/bundle.json'),out/'evidence',read(out/'evidence/coverage.json'))
    require(result==read(out/'atlas.json'),'Statistics differ from frozen evidence')

def interpret(atlas, review_path, out):
    verify_atlas(atlas)
    result=read(atlas/'atlas.json');review=read(review_path)
    require(review.get('bundle_fingerprint')==result['bundle_fingerprint'],'Interpretation snapshot mismatch')
    views={r['view'] for r in result['rows']};claims=review.get('claims',[])
    require({c['view'] for c in claims}==views,'Interpret or explicitly withhold each available view')
    valid=set(result['validation']['eligible_assertion_ids'])|set(result['validation']['eligible_relation_ids'])
    for c in claims:
        require(c.get('statement') and c.get('boundary') and c.get('countercheck'),'State findings, countercheck and boundary')
        require(c.get('disposition') in {'supported','withhold'},'Explicit disposition required')
        ids=c.get('support_ids',[])
        require(set(ids)<=valid and (bool(ids) or c['disposition']=='withhold'),'Use verified support IDs')
        rows=[r for r in result['rows'] if r['view']==c['view']]
        permitted={i for r in rows for i in (r.get('support_ids',[])+r.get('before',{}).get('support_ids',[])+r.get('after',{}).get('support_ids',[]))}
        require(set(ids)<=permitted,'Interpretation evidence must belong to its view')
    require(not out.exists(),'Use a new output directory');shutil.copytree(atlas,out)
    write(out/'interpretation.json',review)
    e=lambda x:html.escape(str(x))
    addition='<h2>原文复核后的解读</h2>'+''.join('<section><h3>'+e(c['view'])+'</h3><p>'+e(c['statement'])+'</p><p>证据：'+e(c.get('support_ids',[]))+'</p><p>反例检索：'+e(c['countercheck'])+'</p><p>边界：'+e(c['boundary'])+'</p></section>' for c in claims)
    p=out/'report.html';p.write_text(p.read_text(encoding='utf-8').replace('解释仍需 Agent 回读条款并完成 interpretation-queue.json 中的任务。','已登记逐视角原文解读；独立准确性验证仍需单独开展。').replace('<h2>未生成视角及原因</h2>',addition+'<h2>未生成视角及原因</h2>'),encoding='utf-8')
    write(out/'interpretation-queue.json',dict(status='agent_review_recorded',semantic_truth_independently_validated=False))
    files={p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in out.rglob('*') if p.is_file() and p.name!='manifest.json'}
    write(out/'manifest.json',dict(version='1.3.0',files=files))

def main():
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='command',required=True)
    a=s.add_parser('prepare');a.add_argument('run',type=Path);a.add_argument('--config',type=Path,required=True);a.add_argument('--out',type=Path,required=True)
    a=s.add_parser('build');a.add_argument('bundle',type=Path);a.add_argument('--coverage',type=Path,required=True);a.add_argument('--out',type=Path,required=True)
    a=s.add_parser('verify');a.add_argument('out',type=Path)
    a=s.add_parser('interpret');a.add_argument('atlas',type=Path);a.add_argument('review',type=Path);a.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    if args.command=='prepare':prepare(args.run,read(args.config),args.out)
    elif args.command=='build':build(args.bundle,args.coverage,args.out)
    elif args.command=='interpret':interpret(args.atlas,args.review,args.out)
    else:verify_atlas(args.out)

if __name__=='__main__':main()
