"""Behavioral regression checks for archive-to-topic-figures orchestration."""
from __future__ import annotations

from collections import defaultdict
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from auto_preprocess import policy_spans,unit_views
from auto_sources import load_sources


class MainflowTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def test_structural_noise_does_not_erase_negation_or_numeric_conditions(self):
        raw=('第一章 总则\n第一条 主管部门应当审核申请。\n企业不符合条件的，不得申请。\n'
             '建设要求................12\n12\n$("body").html("bad");\n'
             '第二条 公示期不得超过3年。\n甲 100 200 300 400 500\n')
        spans,audit=policy_spans(raw)
        bodies=[raw[a:b] for a,b,h in spans]
        self.assertTrue(any('不符合条件的，不得申请' in s for s in bodies))
        self.assertTrue(any('公示期不得超过3年' in s for s in bodies))
        self.assertFalse(any('$(' in s or '........' in s for s in bodies))
        for a,b,h in spans:
            self.assertEqual(unit_views(raw,a,b,h)['text'],raw[a:b])
        self.assertEqual(raw[audit['excluded_spans'][0]['start_offset']:audit['excluded_spans'][0]['end_offset']],
                         '建设要求................12')
        self.assertEqual(raw,'第一章 总则\n第一条 主管部门应当审核申请。\n企业不符合条件的，不得申请。\n建设要求................12\n12\n$("body").html("bad");\n第二条 公示期不得超过3年。\n甲 100 200 300 400 500\n')

    def test_distinct_complete_clauses_and_new_articles_are_not_merged(self):
        raw='市局负责发放。\n村委会不负责发放。\n第一条 必须审核。\n第二条 不得收费。'
        spans,_=policy_spans(raw)
        self.assertEqual([raw[a:b] for a,b,h in spans],raw.splitlines())

    def test_changed_analysis_units_receive_a_new_fingerprint(self):
        from auto_analysis import prepare_policy,corpus_profile
        records=[dict(source='a.txt',text='第一条 '+('主管部门应当核验申请资料；'*35),year='',group='')]
        profiles=[]
        for limit in [120,240]:
            docs,units,audit=prepare_policy(records,[],dict(max_body_characters=limit))
            profiles.append(corpus_profile(docs,units,[],1,audit['policy']))
        self.assertEqual(profiles[0]['raw_document_fingerprint'],profiles[1]['raw_document_fingerprint'])
        self.assertNotEqual(profiles[0]['fingerprint'],profiles[1]['fingerprint'])

    def test_archive_traversal_cannot_write_outside_extraction(self):
        archive=self.root/'bad.zip'
        with ZipFile(archive,'w') as z:
            z.writestr('../outside.txt','不允许')
        with self.assertRaises(ValueError):
            load_sources(archive)
        self.assertFalse((self.root/'outside.txt').exists())

    @unittest.skipUnless(importlib.util.find_spec('openpyxl'),'optional workbook reader')
    def test_zip_pairs_representations_and_joins_explicit_inventory(self):
        from openpyxl import Workbook
        book=Workbook()
        sheet=book.active
        sheet.append(['语料清单'])
        sheet.append(['综合编号','政策名称','年份','分析层级'])
        sheet.append(['P001','甲规则',2022,'primary'])
        sheet.append(['P002','乙背景',2023,'support'])
        index=self.root/'index.xlsx'
        book.save(index)
        book.close()
        archive=self.root/'data.zip'
        with ZipFile(archive,'w') as z:
            z.write(index,'清单.xlsx')
            z.writestr('TXT/P001_甲.txt','第一条 主管部门应当核验。')
            z.writestr('PDF/P001_甲.pdf',b'not parsed: paired original')
            z.writestr('TXT/P002_乙.txt','背景描述。')
        records,issues,manifest=load_sources(archive)
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]['year'],'2022')
        self.assertIn('data.zip!TXT/',records[0]['source'])
        self.assertEqual(manifest['context_records'],1)
        self.assertEqual(manifest['paired_representations'],1)
        self.assertFalse(issues)
        self.assertEqual(len(load_sources(archive,tiers=['support'])[0]),1)

    def test_failed_txt_does_not_suppress_companion_pdf(self):
        archive=self.root/'data.zip'
        with ZipFile(archive,'w') as z:
            z.writestr('P001_甲.txt','')
            z.writestr('P001_甲.pdf','pdf fixture')
        def read(path,column):
            if path.suffix=='.txt':
                return [],[dict(source=path.name,reason='empty')]
            return [dict(source=path.name,text='PDF可读正文。',year='',group='')],[]
        with patch('auto_sources.load_corpus',side_effect=read):
            records,issues,manifest=load_sources(archive)
        self.assertEqual(records[0]['text'],'PDF可读正文。')
        self.assertEqual(manifest['paired_representations'],0)

    def test_completed_delivery_contains_checked_interpretation_and_detects_changes(self):
        from run_auto import run,read,write
        from finish_auto import finish,verify_delivery
        src=self.root/'input'
        src.mkdir()
        (src/'a.txt').write_text('甲部门负责检查。\n企业不得隐瞒。',encoding='utf-8')
        (src/'b.txt').write_text('乙部门负责资助。',encoding='utf-8')
        out=self.root/'run'
        report=run(src,out,no_topics=True)
        units=read(out/'units.json')
        parents={u['parent_doc_id'] for u in units}
        refs=[dict(unit_id=next(u['unit_id'] for u in units if u['parent_doc_id']==p),
                   quote=next(u['text'] for u in units if u['parent_doc_id']==p)) for p in parents]
        draft=dict(fingerprint=report['profile']['fingerprint'],scope='exploratory_only',reviewer='agent',
                   question='样例的职责有何区别？',rationale='比较明确条文',method='全文核对',limitations='仅限样例',
                   read_units=[u['unit_id'] for u in units],clusters=[],
                   claims=[dict(kind='cross_text',statement='样例条款分别指向检查和资助。',support=refs,counter=[],
                                boundary='不推断实际执行',countercheck='逐句核对两份样例。')])
        review=self.root/'review.json'
        write(review,draft)
        delivery=self.root/'delivery'
        finish(out,review,delivery)
        self.assertIn('样例条款分别指向检查和资助。',(delivery/'report.html').read_text(encoding='utf-8'))
        self.assertTrue(verify_delivery(delivery))
        (delivery/'interpretation.html').write_text('changed',encoding='utf-8')
        with self.assertRaises(ValueError):
            verify_delivery(delivery)

    @unittest.skipUnless(all(importlib.util.find_spec(x) for x in ['bertopic','umap','hdbscan','jieba','matplotlib','scipy']),
                         'optional local topic and plotting stack')
    def test_real_vectors_weights_projection_and_core_figures_remain_aligned(self):
        import numpy as np
        from auto_topics import fit_precomputed
        from auto_topic_artifacts import verify_artifacts
        from auto_figures import render_snapshot
        units=[]
        for t,text in enumerate(['苹果种植果园管理与施肥技术','助学金义务教育学生资助办法','核电站反应堆发电安全技术']):
            for j in range(10):
                units.append(dict(unit_id=f'u{t}-{j}',parent_doc_id=f'd{j}',text=f'第{j}份材料。{text}',source=f's{j}',route='long-document'))
        vectors=np.repeat(np.eye(3),10,axis=0)+np.random.default_rng(7).normal(scale=.001,size=(30,3))
        model=fit_precomputed(units,vectors,artifact_dir=self.root/'topic-artifacts')
        self.assertEqual(model['status'],'fitted',model)
        self.assertTrue(verify_artifacts(self.root,units,model))
        docs=[dict(document_id=f'd{j}',year='2022',group='',source=f's{j}') for j in range(10)]
        before=list(model['assignments'])
        status=render_snapshot(self.root/'viz',self.root,docs,units,model)
        self.assertEqual(status['status'],'rendered',status)
        self.assertEqual({r['id'] for r in status['figures']},{'map','keywords','prevalence','similarity','concentration'})
        self.assertEqual(before,model['assignments'])
        import csv
        with (self.root/'viz/inputs/parent-topic-distribution.csv').open(encoding='utf-8-sig') as f:
            totals=defaultdict(float)
            for row in csv.DictReader(f):
                totals[row['parent_doc_id']]+=float(row['within_parent_share'])
        self.assertTrue(all(abs(v-1)<1e-10 for v in totals.values()))
        for row in status['figures']:
            self.assertTrue((self.root/row['png']).is_file())
            self.assertTrue((self.root/row['svg']).is_file())
        order=self.root/'topic-artifacts/embedding-order.json'
        order.write_text(json.dumps(list(reversed(model['unit_ids']))),encoding='utf-8')
        with self.assertRaises(ValueError):
            verify_artifacts(self.root,units,model)

    @unittest.skipUnless(all(importlib.util.find_spec(x) for x in ['umap','matplotlib','scipy']),
                         'optional projection and plotting stack')
    def test_projection_failure_preserves_fit_and_other_figures(self):
        import hashlib
        import numpy as np
        from auto_topic_artifacts import save_artifacts,verify_artifacts
        from auto_figures import render_snapshot
        vectors=np.asarray([[1,0],[.9,.1],[0,1],[.1,.9]],dtype=np.float32)
        units=[dict(unit_id=f'u{i}',parent_doc_id=f'd{i//2}',text=f'样例条款{i}。',source=f's{i//2}',route='long-document') for i in range(4)]
        labels=[0,0,1,1]
        terms={'0':[['申请',.5],['资格',.3],['材料',.2]],'1':[['审核',.5],['异议',.3],['申诉',.2]]}
        centroids={'0':[.99,.05],'1':[.05,.99]}
        settings=dict(embedding_sha256=hashlib.sha256(memoryview(vectors)).hexdigest(),umap=dict(n_neighbors=3),seeds=[42])
        with patch('umap.UMAP') as projection:
            projection.return_value.fit_transform.side_effect=RuntimeError('synthetic projection failure')
            artifacts=save_artifacts(self.root/'topic-artifacts',units,vectors,labels,terms,centroids,settings)
        model=dict(status='fitted',artifacts=artifacts,unit_ids=[u['unit_id'] for u in units],assignments=labels,
                   probabilities=[1.]*4,term_weights=terms,topic_embeddings=centroids,settings=settings)
        self.assertTrue(verify_artifacts(self.root,units,model))
        docs=[dict(document_id=f'd{i}',year='',group='',source=f's{i}') for i in range(2)]
        result=render_snapshot(self.root/'viz',self.root,docs,units,model)
        self.assertEqual(result['status'],'partial_missing_inputs',result)
        self.assertEqual({f['id'] for f in result['figures']},{'keywords','prevalence','similarity','concentration'})
        self.assertEqual(result['blocked'][0]['id'],'map')


if __name__=='__main__':
    unittest.main()
