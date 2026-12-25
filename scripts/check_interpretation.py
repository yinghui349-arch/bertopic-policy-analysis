"""Check an agent's interpretation against the source snapshot, and publish a separate reading note."""
from __future__ import annotations

import argparse
from html import escape
from pathlib import Path
import sys

from run_auto import read, verify, write


def require(condition, error):
    if not condition:
        raise ValueError(error)


def string(row, key):
    require(isinstance(row, dict) and isinstance(row.get(key), str) and row[key].strip(),
            f"缺少非空字段 {key}")
    return row[key].strip()


def check(bundle: Path, review: dict):
    report = verify(bundle)
    require(report["status"] != "blocked", "无可用材料，不生成解读")
    require(string(review, "fingerprint") == report["profile"]["fingerprint"], "语料指纹不匹配")
    require(review.get("reviewer") == "agent" and review.get("scope") == "exploratory_only",
            "自动解读仅允许标记为 Agent 探索")
    for k in ("question", "rationale", "method", "limitations"):
        string(review, k)
    units = {u["unit_id"]: u for u in read(bundle/"units.json")}
    model = read(bundle/"model.json")
    assignments = dict(zip(model.get("unit_ids", []), model.get("assignments", []), strict=True))
    seen = set()

    def resolve(refs):
        require(isinstance(refs, list), "证据必须是数组")
        verified = []
        for ref in refs:
            uid = string(ref, "unit_id")
            require(uid in units, "引用未知片段")
            u = units[uid]
            quote = string(ref, "quote")
            require(quote in u["text"], f"引文与片段 {uid} 不符")
            start = u["start_offset"] + u["text"].index(quote)
            seen.add(uid)
            verified.append(dict(unit_id=uid, source=u["source"], parent_doc_id=u["parent_doc_id"],
                                 quote=quote, start=start, end=start+len(quote), cluster=assignments.get(uid)))
        return verified

    items = review.get("claims")
    require(isinstance(items, list) and items, "请写明可支持的观察或暂缓判断的理由")
    cards = []
    for item in items:
        kind = string(item, "kind")
        require(kind in {"passage", "cross_text", "withhold"}, "不支持的论断类型")
        refs, against = resolve(item.get("support")), resolve(item.get("counter"))
        parents = {r["parent_doc_id"] for r in refs}
        require(kind == "withhold" or refs, "判断缺少原文")
        require(kind != "cross_text" or len(parents) >= 2, "跨文本判断需要不同正文")
        require(kind != "passage" or len(parents) == 1, "个案判断仅限同一正文")
        require(kind == "withhold" or not any(r in against for r in refs), "同一证据重复用作正反例")
        cards.append(dict(kind=kind, support=refs, counter=against,
                          statement=string(item, "statement"), boundary=string(item, "boundary"),
                          countercheck=string(item, "countercheck")))
    reviewed = review.get("read_units")
    require(isinstance(reviewed, list) and all(isinstance(k, str) and k in units for k in reviewed)
            and len(set(reviewed)) == len(reviewed) and set(reviewed) >= seen and reviewed,
            "阅读清单须包含全部引文且不得重复或指向未知片段")
    labels = review.get("clusters", [])
    require(isinstance(labels, list), "簇审阅必须是数组")
    decisions = []
    for card in labels:
        t = card.get("topic") if isinstance(card, dict) else None
        require(type(t) is int and t in assignments.values(), "引用未知机器簇")
        refs = resolve(card.get("evidence"))
        require(refs and all(r["cluster"] == t for r in refs), "簇证据不属于该簇")
        require(all(r["unit_id"] in reviewed for r in refs), "簇证据未登记阅读")
        decisions.append(dict(topic=t, label=string(card, "label"), boundary=string(card, "boundary"), evidence=refs))
    require(len(decisions) == len(set(assignments.values())) and
            {r["topic"] for r in decisions} == set(assignments.values()), "每个簇及 -1 均须登记一次，允许待核")
    return dict(fingerprint=review["fingerprint"], publication_ready=False, reviewer="agent",
                scope="exploratory_only", read_units=reviewed, total_units=len(units),
                question=review["question"], rationale=review["rationale"], method=review["method"],
                limitations=review["limitations"], claims=cards, clusters=decisions)


def note(data):
    h = escape

    def refs(items):
        return "".join(f'<blockquote>{h(r["quote"])}<br><small>{h(r["source"])} · '
                       f'{r["start"]}–{r["end"]} · {h(r["unit_id"])}</small></blockquote>' for r in items)

    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             '<title>原文解读 · 探索稿</title><style>body{margin:42px auto;max-width:800px;padding:0 20px;'
             'font:17px/1.8 system-ui,sans-serif;color:#22324a;overflow-wrap:anywhere}'
             'small{color:#456375}blockquote{margin:12px 0;padding:12px 20px;border-left:3px solid #246877;'
             'background:#f0f6f7;white-space:pre-wrap}h1{font-size:1.7em}h2{font-size:1.2em}</style>',
             '<small>BERTopic Policy Analysis · Agent 原文解读 · 探索稿</small>',
             f'<h1>{h(data["question"])}</h1><p>{h(data["rationale"])}</p><p>{h(data["method"])}</p>',
             f'<p>Agent 登记已读 {len(data["read_units"])}/{data["total_units"]} 个片段。'
             '程序复核了引文和来源。解释未经独立验证。</p>']
    names = dict(passage="个案", cross_text="跨文本观察", withhold="暂缓判断")
    for c in data["claims"]:
        parts += [f'<h2>{names[c["kind"]]} · {h(c["statement"])}</h2>', refs(c["support"]),
                  f'<p>反例核查　{h(c["countercheck"])}</p>', refs(c["counter"]),
                  f'<p>解读边界　{h(c["boundary"])}</p>']
    if data["clusters"]:
        parts += ["<h2>机器分簇的暂定解释</h2>"]
        for c in data["clusters"]:
            parts += [f'<h3>簇 {c["topic"]} · {h(c["label"])}</h3><p>{h(c["boundary"])}</p>', refs(c["evidence"])]
    parts += [f'<h2>尚不能回答的问题</h2><p>{h(data["limitations"])}</p>',
              f'<small>正文快照 {h(data["fingerprint"])}</small></html>']
    return "\n".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.bundle.resolve() in args.out.resolve().parents:
            raise ValueError("解读须保存到自动报告目录外")
        data = check(args.bundle, read(args.review))
        args.out.mkdir(parents=True, exist_ok=False)
        write(args.out/"evidence.json", data)
        (args.out/"interpretation.html").write_text(note(data), encoding="utf-8")
        print("Source references checked. Exploratory interpretation only.")
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
