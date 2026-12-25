"""Local unattended entry point for a bounded, exploratory pass over source text."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

from auto_input import load_corpus
from auto_analysis import (prepare, corpus_profile, cue_index, phrases, questions,
                           observations, chart_plan, CUES, digest)
from auto_report import render
from build_semantic_review_queue import build_review_queue

VERSION = "1.1.0"


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def table(path, fields, rows):
    def cell(x):
        if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + x
        return x
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        wr = csv.writer(stream)
        wr.writerow(fields)
        for row in rows:
            wr.writerow([cell(row.get(field, "")) for field in fields])


def model_worker(folder, model_path):
    from auto_topics import fit_topics
    if (folder/"model.json").exists() or not (folder/"analysis-plan.json").is_file():
        raise ValueError("仅能对待处理的探索目录运行建模")
    os.environ.setdefault("NUMBA_CACHE_DIR", str(folder.parent/"numba-cache"))
    result = fit_topics(read(folder/"units.json"), model_path)
    write(folder/"model.json", result)


def run_model(folder, model_path, timeout):
    # A native library crash or timeout must not discard the text-level audit.
    command = [sys.executable, "-X", "utf8", "-B", str(Path(__file__).resolve()),
               "--worker", str(folder)]
    if model_path:
        command += ["--model", model_path]
    try:
        subprocess.run(command, check=True, timeout=timeout)
        result = read(folder/"model.json")
        if result["status"] not in ("fitted", "skipped", "failed"):
            raise ValueError("unexpected status")
        return result
    except subprocess.TimeoutExpired:
        return dict(status="failed", reason=f"建模超过本次 {timeout} 秒的预算，已保留语料分析。")
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError) as exc:
        return dict(status="failed", reason=f"建模进程未正常交付（{type(exc).__name__}），已保留语料分析。")


def organize(model, units, route):
    """Machine cluster cards contain no interpreted labels."""
    if model["status"] != "fitted":
        return [], [], {}
    from collections import defaultdict
    import random
    if model.get("unit_ids") != [u["unit_id"] for u in units]:
        raise ValueError("建模单元顺序不匹配")
    groups = defaultdict(list)
    assignments, unit_rows = [], []
    for u, t, prob in zip(units, model["assignments"], model["probabilities"], strict=True):
        if type(t) is not int or t < -1:
            raise ValueError("无效簇编号")
        parent = u["parent_doc_id"]
        row = dict(unit_id=u["unit_id"], parent_doc_id=parent, topic_id=t, topic_uid=str(t),
                   membership=prob)
        assignments.append(row)
        groups[t].append(row)
        unit_rows.append(dict(u, parent_document_id=parent, display_text=u["text"],
                              source_id=u["source"], record_locator=u["source"]))
    topics, cards = [], []
    if len(set(groups)-{-1}) < 2:
        raise ValueError("可比较的簇不足")
    for t in sorted(groups, key=lambda i: (i != -1, -len(groups[i]), i)):
        rows = groups[t]
        terms = model["terms"].get(str(t), [])
        topics.append(dict(topic=t, count=len(rows), parents=len({r["parent_doc_id"] for r in rows}), terms=terms))
        if t == -1:
            continue
        rank = sorted(rows, key=lambda r: -(r["membership"] or 0))
        diverse = {}
        for row in rank:
            diverse.setdefault(row["parent_doc_id"], row["unit_id"])
        cards.append(dict(topic_uid=str(t), representative_unit_ids=[rank[0]["unit_id"]],
                          boundary_unit_ids=[rank[-1]["unit_id"]],
                          random_unit_ids=[random.Random(42+t).choice(rows)["unit_id"]],
                          parent_diverse_unit_ids=list(diverse.values())[:5]))
    signals = []
    by_term = defaultdict(list)
    for topic in topics:
        if topic["topic"] < 0:
            continue
        for term in topic["terms"]:
            if by_term[term]:
                signals.append(dict(topic_uid_a=str(by_term[term][0]), topic_uid_b=str(topic["topic"])))
                break
        for term in topic["terms"]:
            by_term[term].append(topic["topic"])
    queue = build_review_queue(
        dict(topics=cards, outlier_unit_ids=[r["unit_id"] for r in groups.get(-1, [])]),
        unit_rows, assignments, {"review_trigger_pairs": signals}, candidate_id="auto-pilot", route=route)
    return topics, assignments, queue


def make_report(profile, units, issues, model, topics, docs):
    cues = cue_index(units)
    strings = phrases(units, profile["documents"])
    limits = ["仅描述本次成功读取的材料。候选问题由同一批材料提出，未经过独立验证，不能外推到总体或推断实施效果。"]
    if not units:
        limits = ["没有可分析的正文。请查看读取记录中的位置与原因，本次未形成研究判断。"]
    else:
        limits.append("逐字去重保留所有来源。不同正文仍可能是同源转载或修订，片段数量不代表独立政策数。")
        if issues:
            limits.append("有读取或元数据告警。告警条数含部分可用记录，不能作为排除文件数。")
        if profile["documents"] < 2:
            limits.append("只有一份不同正文，只能描述个案。")
        if profile["max_units_per_parent"] > len(units)/2 and profile["documents"] > 1:
            limits.append("单一父文本贡献过半片段，应对照按文件等权的结果。")
        for axis, name in [("year", "年份"), ("group", "分组")]:
            dim = profile["dimensions"][axis]
            if not dim["comparable"]:
                limits.append(f"{name}字段已知 {dim['known']}/{profile['documents']}。字段口径、完整性或各组数量不足，未推荐跨{name}比较。")
        if topics:
            if any(t["parents"] == 1 and t["topic"] >= 0 for t in topics):
                limits.append("部分簇仅来自一份文本，不能视为跨文件主题。")
            diag = model["diagnostics"]
            ari = diag.get("seed_ari")
            message = (f"调整兰德指数为 {ari:.3f}（包含未归类片段）" if ari is not None else "未获得可比较的调整兰德指数")
            limits.append(f"两次随机种子对照{message}。这只衡量两次归属的一致性，不能验证主题含义。")
        else:
            limits.append("没有可解释的模型分簇。检索词和重复字串仅用于定位原文。")
    status = "blocked" if not units else "limited" if issues or not topics else "exploratory"
    return dict(status=status, profile=profile, questions=questions(profile, cues, strings),
                findings=observations(profile, units, cues, strings), limitations=limits,
                charts=chart_plan(profile, cues, strings, topics, docs),
                model=dict(status=model["status"], reason=model["reason"]), topics=topics, issues=issues)


def signs(folder):
    return {f.name: file_hash(f) for f in sorted(folder.iterdir()) if f.is_file() and f.name != "manifest.json"}


def verify(folder):
    manifest = read(folder/"manifest.json")
    if manifest["version"] != VERSION:
        raise ValueError("请使用生成这份报告的技能版本复验")
    if signs(folder) != manifest["files"]:
        raise ValueError("结果文件已变更、缺失或多出文件")
    docs = read(folder/"documents.json")
    meta = read(folder/"profile.json")
    issues = read(folder/"issues.json")
    units = read(folder/"units.json")
    model = read(folder/"model.json")
    if meta != corpus_profile(docs, units, issues, meta["records"]):
        raise ValueError("语料计数或指纹不符")
    by_id = {d["document_id"]: d["text"] for d in docs}
    if len(by_id) != len(docs) or any(digest(t) != key for key, t in by_id.items()):
        raise ValueError("文档内容或 ID 不符")
    if len({u["unit_id"] for u in units}) != len(units):
        raise ValueError("分析单元编号重复")
    for u in units:
        original = by_id[u["parent_doc_id"]]
        if original[u["start_offset"]:u["end_offset"]] != u["text"]:
            raise ValueError("片段与原文不符")
    topics, assignments, queue = organize(model, units, meta["route"])
    if queue != read(folder/"review-queue.json"):
        raise ValueError("复核队列不符")
    expected = make_report(meta, units, issues, model, topics, docs)
    if expected != read(folder/"report.json"):
        raise ValueError("报告与底层记录不符")
    if manifest["publication_ready"] is not False or expected["status"] != manifest["status"]:
        raise ValueError("结论级别不符")
    return expected


def run(source, out, *, text_column=None, model_path=None, no_topics=False, timeout=1800):
    source, out = Path(source).absolute(), Path(out).absolute()
    if source.resolve() == out.resolve() or source.resolve() in out.resolve().parents:
        raise ValueError("结果目录须放在输入之外，以免下次读入报告。")
    if out.exists():
        raise ValueError("结果目录已存在，请使用新目录。")
    records, issues = load_corpus(source, text_column)
    docs, units = prepare(records, issues)
    profile = corpus_profile(docs, units, issues, len(records))
    out.parent.mkdir(parents=True, exist_ok=True)
    # Work in a private staging directory, then publish all files together.
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)/"run"
        stage.mkdir()
        for name, data in [("documents", docs), ("units", units), ("profile", profile), ("issues", issues)]:
            write(stage/(name+".json"), data)
        write(stage/"analysis-plan.json", dict(
            version=VERSION, python=platform.python_version(), fingerprint=profile["fingerprint"],
            scope="exploratory_only", approved_for_final_selection=False, semantic_review="pending",
            topics_requested=not no_topics, text_column=text_column, topic_timeout_seconds=timeout,
            segmentation="lines, max 360 chars, prefer punctuation, non-overlapping",
            questions=questions(profile, cue_index(units), phrases(units, len(docs))),
            cue_lexicon=CUES))
        if not units or no_topics:
            model = dict(status="skipped", reason="无可用分析单元。" if not units else "本次仅做原文诊断。")
        else:
            model = run_model(stage, model_path, timeout)
        try:
            topics, assignments, queue = organize(model, units, profile["route"])
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            model = dict(status="failed", reason=f"建模结果未通过归属检查（{type(exc).__name__}），已排除。")
            topics, assignments, queue = [], [], {}
        write(stage/"model.json", model)
        write(stage/"review-queue.json", queue)
        table(stage/"assignments.csv", ["unit_id", "parent_doc_id", "topic_id", "topic_uid", "membership"], assignments)
        table(stage/"cue-hits.csv", ["category", "unit_id", "parent_doc_id", "source", "start_offset", "end_offset"],
              (dict(u, category=k) for k, hits in cue_index(units).items() for u in hits))
        report = make_report(profile, units, issues, model, topics, docs)
        write(stage/"report.json", report)
        for chart in report["charts"]:
            fields = ["label", "cue", "value", "denominator"] if chart.get("kind") == "matrix" else ["label", "value"]
            table(stage/(chart["id"]+".csv"), fields, chart["rows"])
        render(report, stage)
        write(stage/"manifest.json", dict(version=VERSION, status=report["status"],
                                         publication_ready=False, files=signs(stage)))
        verify(stage)
        stage.rename(out)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--text-column")
    parser.add_argument("--model", help="Trusted local SentenceTransformer folder")
    parser.add_argument("--no-topics", action="store_true")
    parser.add_argument("--topic-timeout", type=int, default=1800)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        model_worker(args.worker, args.model)
        return 0
    try:
        if args.verify:
            report = verify(args.verify)
        else:
            if not args.input or not args.out or args.topic_timeout < 1:
                parser.error("需要 INPUT、--out 新目录和正数超时秒数")
            report = run(args.input, args.out, text_column=args.text_column, model_path=args.model,
                         no_topics=args.no_topics, timeout=args.topic_timeout)
        print(json.dumps(dict(status=report["status"], documents=report["profile"]["documents"],
                              issues=len(report["issues"]), model=report["model"]["status"],
                              publication_ready=False, verified=True)))
        return 0 if args.verify or report["status"] != "blocked" else 2
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
