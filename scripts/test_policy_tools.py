"""Behavioral checks against synthetic evidence; no semantic accuracy claims."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from policy_tools import read,analyze,build,verify_atlas,interpret

BASE=Path(__file__).resolve().parents[1]/'examples/policy-instruments'

class AtlasTests(unittest.TestCase):
    def setUp(self):
        self.b=read(BASE/'bundle.json');self.c=read(BASE/'coverage.json')
    def run_atlas(self):return analyze(self.b,BASE,self.c)
    def row(self,v,g,t):return next(r for r in self.run_atlas()['rows'] if (r['view'],r['group'],r['tool'])==(v,g,t))
    def test_file_dedup(self):
        a=deepcopy(self.b['assertions'][0]);a['assertion_id']='duplicate';self.b['assertions'].append(a)
        self.assertEqual(self.row('coverage','全部文件','funding')['numerator'],1)
    def test_topic_denominator(self):
        r=self.row('topic','生产保障','funding');self.assertEqual((r['numerator'],r['denominator']),(1,2))
    def test_goal_denominator(self):
        r=self.row('goal','供给保障','funding');self.assertEqual((r['numerator'],r['denominator']),(1,2))
    def test_contextual_relation_excluded(self):
        self.b['relations'][0]['evidence_basis']='contextual'
        self.assertEqual(self.row('goal','供给保障','funding')['numerator'],0)
    def test_wrong_endpoints(self):
        self.b['relations'][0]['source_id']='u0-actor-0'
        with self.assertRaisesRegex(ValueError,'endpoint types'):self.run_atlas()
    def test_missing_metadata_blocks_only_affected_views(self):
        self.b['documents'][0].pop('period')
        r=self.run_atlas();self.assertIn('delta',r['missing']);self.assertTrue(any(v['view']=='coverage' for v in r['rows']))
    def test_zero_denominator_is_na(self):
        r=self.row('goal','责任落实','funding');self.assertIsNone(r['value'])
    def test_unknown_is_not_absence(self):
        a=self.b['assertions'][0];a.update(state='uncertain',value=None,review_status='uncertain')
        with self.assertRaisesRegex(ValueError,'uncertainty'):self.run_atlas()
    def test_incomplete_review_fails(self):
        self.c['reviews'].pop()
        with self.assertRaisesRegex(ValueError,'Every unit'):self.run_atlas()
    def test_unreviewed_relations_fail(self):
        self.c['reviews'][0]['reviewed_relations']=[]
        with self.assertRaisesRegex(ValueError,'relation absence'):self.run_atlas()
    def test_quote_tamper_fails(self):
        self.b['evidence'][0]['quote']='错误引文'
        with self.assertRaisesRegex(ValueError,'quote'):self.run_atlas()
    def test_family_is_union(self):
        r=self.row('family','全部文件','供给型');self.assertEqual(r['numerator'],3)
    def test_delta_has_raw_rates(self):
        r=self.row('delta','前期 → 后期 | 供给保障','funding');self.assertEqual(r['value'],-100);self.assertEqual(r['before']['denominator'],1)
    def test_combination_includes_all_documents(self):
        r=self.run_atlas();self.assertEqual(sum(x['numerator'] for x in r['rows'] if x['view']=='combination'),6)
    def test_artifact_verification_and_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'atlas';build(BASE/'bundle.json',BASE/'coverage.json',out);verify_atlas(out)
            result=read(out/'atlas.json');review=dict(bundle_fingerprint=result['bundle_fingerprint'],claims=[dict(view=v,disposition='withhold',statement='合成示例，仅检查接口。',support_ids=[],countercheck='合成材料不支持实际政策判断。',boundary='不外推。') for v in {r['view'] for r in result['rows']}])
            from policy_tools import write
            write(Path(tmp)/'review.json',review);interpret(out,Path(tmp)/'review.json',Path(tmp)/'delivery');verify_atlas(Path(tmp)/'delivery')
            (out/'statistics.csv').write_text('changed',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Changed'):verify_atlas(out)

if __name__=='__main__':unittest.main()
