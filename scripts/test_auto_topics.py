"""Exploratory fitting checks. Synthetic data only, no downloads."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import auto_topics


def samples():
    return [dict(unit_id=f"u{i}-{j}", parent_doc_id=f"d{j}",
                 text=f"第{j}份材料。{text}")
            for i, text in enumerate(["苹果种植与果园管理", "助学金和义务教育", "核电站反应堆与发电"])
            for j in range(10)]


class OfflineTopicTests(unittest.TestCase):
    def test_one_parent_and_duplicate_content_do_not_start_embedding(self):
        repeated = samples()
        for row in repeated:
            row["text"] = "统一模板"
        one_parent = samples()
        for row in one_parent:
            row["parent_doc_id"] = "d0"
        with patch.object(auto_topics, "_local_model", side_effect=AssertionError):
            for rows in [[], repeated, one_parent, samples()[:3]]:
                result = auto_topics.fit_topics(rows)
                self.assertEqual(result["status"], "skipped")
                self.assertNotIn("assignments", result)

    def test_duplicate_unit_id_cannot_corrupt_alignment(self):
        units = samples()
        units[-1]["unit_id"] = units[0]["unit_id"]
        self.assertEqual(auto_topics.fit_topics(units)["status"], "failed")

    def test_missing_override_no_silent_model_substitution(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = os.getenv("HF_HUB_OFFLINE")
            report = auto_topics.fit_topics(samples(), str(Path(tmp) / "missing"))
            self.assertEqual(report["status"], "skipped")
            self.assertFalse(report["permitted_for_final_selection"])
            self.assertEqual(os.getenv("HF_HUB_OFFLINE"), before)

    @unittest.skipUnless(importlib.util.find_spec("sklearn"), "optional scientific Python stack")
    def test_wrong_row_count_and_identical_vectors(self):
        units = samples()
        self.assertEqual(auto_topics.fit_precomputed(units, [[1.0]])["status"], "failed")
        self.assertEqual(auto_topics.fit_precomputed(units, [[1.0]] * len(units))["status"], "skipped")

    @unittest.skipUnless(all(importlib.util.find_spec(pkg) for pkg in ("bertopic", "jieba", "hdbscan", "umap")),
                         "optional BERTopic stack")
    def test_real_fit_aligned_with_precomputed_vectors(self):
        import numpy as np
        units = samples()
        vectors = np.repeat(np.eye(3), 10, axis=0)
        vectors += np.random.default_rng(7).normal(scale=0.001, size=vectors.shape)
        report = auto_topics.fit_precomputed(units, vectors)
        self.assertEqual(report["status"], "fitted", report)
        self.assertFalse(report["permitted_for_final_selection"])
        self.assertEqual(report["unit_ids"], [u["unit_id"] for u in units])
        self.assertEqual(len(report["probabilities"]), len(units))
        self.assertTrue(any("教育" in word for words in report["terms"].values() for word in words))
        self.assertEqual(report["diagnostics"]["outlier_count"], report["assignments"].count(-1))
        self.assertIsNotNone(report["diagnostics"]["seed_ari"])
        json.dumps(report, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
