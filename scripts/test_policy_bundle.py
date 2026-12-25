"""Behavior checks for portable policy evidence; synthetic data, no network."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from validate_policy_bundle import validate

EXAMPLE = Path(__file__).resolve().parents[1] / 'examples' / 'policy-coding'


class PolicyEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.bundle = json.loads((EXAMPLE / 'bundle.json').read_text(encoding='utf-8'))

    def result(self):
        return validate(self.bundle, EXAMPLE)

    def test_three_domains_without_topic_model(self):
        report = self.result()
        self.assertEqual(report['documents'], 4)
        self.assertEqual(len(report['eligible_assertion_ids']), 6)
        self.assertEqual(report['eligible_relation_ids'], ['r-education', 'r-health'])

    def test_changed_quote_rejected(self):
        self.bundle['evidence'][0]['quote'] += '捏造'
        with self.assertRaisesRegex(ValueError, 'quote does not match'):
            self.result()

    def test_source_escape_rejected(self):
        self.bundle['documents'][0]['source_path'] = '../policy-workflow/README.md'
        with self.assertRaisesRegex(ValueError, 'outside-bundle'):
            self.result()

    def test_perfect_repeatability_does_not_confirm_inference(self):
        report = self.result()
        self.assertNotIn('a-hypothesis', report['eligible_assertion_ids'])

    def test_unknown_absent_and_inapplicable_not_counted_as_presence(self):
        eligible = self.result()['eligible_assertion_ids']
        self.assertTrue(set(eligible).isdisjoint({'a-unknown', 'a-na', 'a-absent'}))

    def test_absence_needs_review_scope(self):
        self.bundle['assertions'][-1]['coverage_unit_ids'] = []
        with self.assertRaisesRegex(ValueError, 'references required'):
            self.result()

    def test_cross_document_relation_needs_both_sides(self):
        self.bundle['relations'][1]['evidence_ids'] = ['e-education-plan']
        with self.assertRaisesRegex(ValueError, 'endpoint-unit evidence'):
            self.result()

    def test_same_document_cross_clause_relation_needs_both_clauses(self):
        first = self.bundle['units'][0]
        self.bundle['units'].append(dict(first, unit_id='u-energy-second'))
        self.bundle['assertions'][1]['unit_id'] = 'u-energy-second'
        self.bundle['relations'][0].update(source_id='a-energy', target_id='a-energy-condition', evidence_ids=['e-energy'])
        with self.assertRaisesRegex(ValueError, 'endpoint-unit evidence'):
            self.result()

    def test_unreviewed_endpoint_cannot_enter_relation_counts(self):
        self.bundle['assertions'][2]['review_status'] = 'unreviewed'
        self.assertNotIn('r-health', self.result()['eligible_relation_ids'])

    def test_inferred_relation_excluded(self):
        self.bundle['relations'][0]['evidence_basis'] = 'inferred'
        self.assertNotIn('r-health', self.result()['eligible_relation_ids'])

    def test_direct_claim_cannot_use_inference(self):
        self.bundle['claims'][0]['support_ids'] = ['a-hypothesis']
        with self.assertRaisesRegex(ValueError, 'direct description'):
            self.result()

    def test_uncertainty_cannot_be_confirmed(self):
        self.bundle['assertions'][7]['review_status'] = 'confirmed'
        with self.assertRaisesRegex(ValueError, 'uncertain cannot'):
            self.result()

    def test_llm_run_requires_matching_codebook(self):
        self.bundle['runs'].append({'run_id':'bad-llm','method':'llm','model':'test-model',
                                    'prompt_version':'p1','codebook_version':'wrong'})
        with self.assertRaisesRegex(ValueError, 'version mismatch'):
            self.result()

    def test_teacher_labels_do_not_replace_gold_evaluation(self):
        self.bundle['runs'].append({'run_id':'teacher','method':'llm','model':'test-model',
                                    'prompt_version':'p1','codebook_version':'example-1'})
        self.bundle['runs'].append({'run_id':'student','method':'student','model':'student-model',
                                    'teacher_run_id':'teacher'})
        with self.assertRaisesRegex(ValueError, 'missing run provenance'):
            self.result()

    def test_causal_claim_needs_external_evidence_and_identification(self):
        claim = self.bundle['claims'][0]
        claim.update(claim_type='causal_effect', outcome_artifact='energy.txt')
        with self.assertRaisesRegex(ValueError, 'relative file path'):
            self.result()

    def test_input_is_preserved(self):
        before = deepcopy(self.bundle)
        self.result()
        self.assertEqual(self.bundle, before)


if __name__ == '__main__':
    unittest.main()
