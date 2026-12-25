"""Offline exploratory BERTopic. Labels and scientific decisions require source review."""
from __future__ import annotations

import hashlib
import importlib.metadata as metadata
import math
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


_HAN = re.compile(r"[\u3400-\u9fff]")
_BGE = "bge-small-zh-v1.5"


def _result(status, reason, settings, diagnostics, **data):
    return dict(status=status, reason=reason, settings=settings, diagnostics=diagnostics,
                exploratory_only=True, permitted_for_final_selection=False, **data)


def _local_model(model_path):
    # An explicit, missing path must never silently change the chosen encoder.
    if model_path or os.getenv("BERTOPIC_MODEL_PATH"):
        return Path(model_path or os.environ["BERTOPIC_MODEL_PATH"]).expanduser(), "explicit"
    hf_home = Path(os.getenv("HF_HOME", Path.home() / ".cache" / "huggingface"))
    hub = Path(os.getenv("HF_HUB_CACHE", hf_home / "hub"))
    repo = hub / ("models--BAAI--" + _BGE)
    snapshots = repo / "snapshots"
    candidates = [Path(sys.prefix).parent / "models" / _BGE]
    if (repo / "refs/main").is_file():
        revision = (repo / "refs/main").read_text(encoding="utf-8").strip()
        if re.fullmatch("[0-9a-f]{40}", revision):
            candidates.append(snapshots / revision)
    candidates.extend(sorted(snapshots.glob("*")))
    for path in candidates:
        if (path / "config.json").is_file() and any(
            (path / f).is_file() for f in ("model.safetensors", "pytorch_model.bin")
        ):
            return path, "auto_bge_zh"
    return None, "missing"


def _model_files(path):
    """Record local weights, tokenizer and model configuration without user paths."""
    digests = {}
    for file in sorted(path.rglob("*")):
        if not file.is_file() or file.suffix not in {".safetensors", ".bin", ".model", ".json", ".txt"}:
            continue
        if file.name in {"download_manifest.json", "README.txt"}:
            continue
        digest = hashlib.sha256()
        with file.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        digests[file.relative_to(path).as_posix()] = digest.hexdigest()
    return digests


@contextmanager
def _offline():
    flags = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}
    old = {k: os.environ.get(k) for k in flags}
    os.environ.update(flags)
    try:
        yield
    finally:
        for k, value in old.items():
            if value is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = value


def _tokenizer(has_han, tmp):
    if not has_han:
        return lambda text: re.findall(r"[^\W_]{2,}", text)
    import jieba
    cutter = jieba.Tokenizer()
    cutter.tmp_dir = tmp
    cutter.initialize()
    return lambda text: [w for w in cutter.cut(text) if len(w) > 1 and w.isalnum()
                         and any(c.isalpha() for c in w)]


def _baseline(texts, vectors, seed, settings, tokenizer):
    # A read-only installed library directory must not become Numba's cache target.
    if not os.environ.get('NUMBA_CACHE_DIR'):
        cache=Path(tempfile.gettempdir())/'bertopic-numba'
        cache.mkdir(parents=True,exist_ok=True)
        os.environ['NUMBA_CACHE_DIR']=str(cache)
    from bertopic import BERTopic
    from hdbscan import HDBSCAN
    from sklearn.feature_extraction.text import CountVectorizer
    from umap import UMAP
    model = BERTopic(
        # Preserve all scripts through BERTopic's internal text preprocessing.
        language="multilingual",
        vectorizer_model=CountVectorizer(tokenizer=tokenizer, token_pattern=None),
        umap_model=UMAP(**settings["umap"], random_state=seed, n_jobs=1),
        hdbscan_model=HDBSCAN(**settings["hdbscan"], core_dist_n_jobs=1),
        calculate_probabilities=False,
    )
    labels, strengths = model.fit_transform(texts, embeddings=vectors)
    return model, [int(t) for t in labels], strengths


def _cluster(units, texts, vectors, settings, diagnostics, has_han, artifact_dir=None):
    import numpy as np
    from sklearn.metrics import adjusted_rand_score
    n = len(units)
    vectors = np.ascontiguousarray(vectors, dtype=np.float32)
    if (vectors.ndim != 2 or vectors.shape[0] != n or vectors.shape[1] < 1
            or not np.isfinite(vectors).all() or (np.linalg.norm(vectors, axis=1) == 0).any()):
        return _result("failed", "向量行数、维度或数值异常。", settings, diagnostics)
    if np.unique(vectors, axis=0).shape[0] < settings["min_unique"]:
        return _result("skipped", "不同向量过少，无法区分足够的文本。", settings, diagnostics)
    # These are provisional starting values. Never optimize on the second seed.
    settings.update(
        embedding_shape=list(vectors.shape),
        embedding_sha256=hashlib.sha256(memoryview(vectors)).hexdigest(),
        umap=dict(n_neighbors=min(15, max(3, math.isqrt(n))), n_components=5,
                  min_dist=0.0, metric="cosine"),
        hdbscan=dict(min_cluster_size=max(3, math.isqrt(n) // 2), min_samples=2,
                     metric="euclidean", cluster_selection_method="eom"),
        tokenizer="jieba, alnum >= 2" if has_han else "unicode words >= 2",
        seeds=[42, 43], probability_kind="HDBSCAN membership strength, not semantic accuracy",
    )
    with tempfile.TemporaryDirectory() as tmp:
        tokenizer = _tokenizer(has_han, tmp)
        model, labels, strengths = _baseline(texts, vectors, settings["seeds"][0], settings, tokenizer)
        groups = {}
        for label, unit in zip(labels, units, strict=True):
            groups.setdefault(label, set()).add(unit["parent_doc_id"])
        active = sorted(set(groups) - {-1})
        diagnostics.update(n_topics=len(active), outlier_count=labels.count(-1),
                           outlier_share=labels.count(-1) / n,
                           parent_counts={str(k): len(v) for k, v in groups.items()},
                           seed_ari=None, seed_ari_includes_outliers=True)
        if len(active) < 2:
            return _result("skipped", "基线未得到两个可比较的非离群簇。", settings, diagnostics)
        term_weights = {str(t): [[word,float(score)] for word,score in model.get_topic(t)
                                if word.strip() and score>0 and math.isfinite(score)] for t in active}
        terms = {t:[word for word,score in pairs] for t,pairs in term_weights.items()}
        if not all(terms.values()):
            return _result("skipped", "有簇缺少可用的特征词，请检查分词和表示方式。", settings, diagnostics)
        probs = [None if t == -1 or strengths is None or not math.isfinite(strengths[i])
                 else float(strengths[i]) for i, t in enumerate(labels)]
        repeat = None
        try:
            _, repeat, _ = _baseline(texts, vectors, settings["seeds"][1], settings, tokenizer)
            diagnostics.update(seed_ari=float(adjusted_rand_score(labels, repeat)),
                               repeat_n_topics=len(set(repeat) - {-1}),
                               repeat_outlier_share=repeat.count(-1) / n)
        except Exception as exc:
            diagnostics["repeat_error"] = type(exc).__name__
    topic_vectors = {}
    for t in active:
        centroid=vectors[np.array(labels)==t].mean(axis=0)
        norm=np.linalg.norm(centroid)
        topic_vectors[str(t)]=(centroid/norm).tolist() if norm else []
    artifacts = {}
    if artifact_dir is not None:
        from auto_topic_artifacts import save_artifacts
        artifacts=save_artifacts(Path(artifact_dir),units,vectors,labels,term_weights,topic_vectors,settings)
    return _result("fitted", "探索性候选簇。随机种子对照不等同于独立验证，含义须回查原文。",
                   settings, diagnostics, assignments=labels, probabilities=probs, terms=terms,
                   term_weights=term_weights,topic_embeddings=topic_vectors,repeat_assignments=repeat,
                   artifacts=artifacts,unit_ids=[u["unit_id"] for u in units])


def _run(units, model_path=None, embeddings=None, artifact_dir=None):
    settings = {"assurance_level": "exploratory", "method": "BERTopic",
                "min_unique": 8, "min_parents": 2, "provisional_defaults": True}
    diagnostics = {"n_units": len(units)}
    try:
        texts = [u.get("lexical_text",u["text"]).strip() for u in units]
        embedding_texts = [u.get("embedding_text",u["text"]).strip() for u in units]
        if (not all(texts) or any(u[k] in (None, "") for u in units for k in ("unit_id", "parent_doc_id"))
                or len({u["unit_id"] for u in units}) != len(units)):
            return _result("failed", "分析单元缺失正文、来源或唯一编号。", settings, diagnostics)
        diagnostics.update(n_unique=len({" ".join(t.split()) for t in texts}),
                           n_parents=len({u["parent_doc_id"] for u in units}))
        if diagnostics["n_unique"] < settings["min_unique"] or diagnostics["n_parents"] < settings["min_parents"]:
            return _result("skipped", "探索基线至少需 8 条不同文本单元和 2 份父文件。", settings, diagnostics)
        has_han = any(_HAN.search(t) for t in texts)
        with _offline():
            if embeddings is None:
                path, origin = _local_model(model_path)
                settings["model_source"] = origin
                if path is None or not path.is_dir() or not (path / "config.json").is_file():
                    return _result("skipped", "未找到完整本地模型，请指定可信的 SentenceTransformer 模型目录。",
                                   settings, diagnostics)
                if origin == "auto_bge_zh" and not has_han:
                    return _result("skipped", "未发现中文字符，请显式指定适用语种的本地模型。", settings, diagnostics)
                settings.update(encoder=path.name, normalized=True, device="cpu")
                from sentence_transformers import SentenceTransformer
                settings["model_file_sha256"] = _model_files(path)
                encoder = SentenceTransformer(str(path.resolve()), local_files_only=True,
                                              trust_remote_code=False, device="cpu")
                limit = encoder.max_seq_length
                settings["max_seq_length"] = limit
                lengths = [len(encoder.tokenizer(t, truncation=False)["input_ids"]) for t in embedding_texts]
                diagnostics["overlong_units"] = sum(length > limit for length in lengths)
                if diagnostics["overlong_units"]:
                    return _result("skipped", "部分单元超出模型上下文，需按原文位置重新切分。",
                                   settings, diagnostics)
                embeddings = encoder.encode(embedding_texts, normalize_embeddings=True, show_progress_bar=False)
            else:
                settings["model_source"] = "precomputed"
            versions = {}
            for package in ("bertopic", "hdbscan", "umap-learn", "scikit-learn", "numpy",
                            "sentence-transformers", "transformers", "torch", "jieba"):
                try:
                    versions[package] = metadata.version(package)
                except metadata.PackageNotFoundError:
                    pass
            settings["versions"] = versions
            return _cluster(units, texts, embeddings, settings, diagnostics, has_han,artifact_dir)
    except ImportError as exc:
        return _result("skipped", f"建模依赖缺失或不兼容（{exc.name or '导入失败'}），请核对 requirements-topics.txt。",
                       settings, diagnostics)
    except Exception as exc:
        return _result("failed", f"本地建模未完成（{type(exc).__name__}），请检查输入、模型和依赖。",
                       settings, diagnostics)


def fit_topics(units: list[dict], model_path: str | None = None, artifact_dir=None) -> dict:
    """Read a trusted local encoder and fit one provisional topic partition."""
    return _run(units, model_path=model_path,artifact_dir=artifact_dir)


def fit_precomputed(units: list[dict], embeddings,artifact_dir=None) -> dict:
    """Use only when the caller has independently verified row order and vector provenance."""
    return _run(units, embeddings=embeddings,artifact_dir=artifact_dir)
