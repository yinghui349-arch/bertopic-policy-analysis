"""Verify reviewed policy evidence, aggregate coverage, and optionally render charts."""

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path


ROLES = {"issuer", "implementer", "supervisor", "beneficiary", "other"}
ROLE_LABELS = dict(issuer="发文", implementer="实施", supervisor="监督", beneficiary="受益", other="其他")


def read(folder, name, columns):
    with (folder / f"{name}.csv").open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not set(columns.split()) <= set(reader.fieldnames or []):
            raise ValueError(f"{name}.csv requires: {columns}")
        return list(reader)


def index(rows, key):
    result = {row[key]: row for row in rows}
    if "" in result or None in result or len(result) != len(rows):
        raise ValueError(f"Empty or duplicate {key}")
    return result


def bounds(row, start, end, size):
    a, b = int(row[start]), int(row[end])
    if not 0 <= a < b <= size:
        raise ValueError(f"Invalid offsets: {a}, {b}")
    return a, b


def load(folder):
    documents = index(read(folder, "documents", "document_id source_path"), "document_id")
    units = index(read(folder, "units", "unit_id parent_doc_id start_offset end_offset"), "unit_id")
    topics = index(read(folder, "topics", "topic_uid label"), "topic_uid")
    assignments = index(read(folder, "assignments", "unit_id topic_uid"), "unit_id")
    evidence = read(folder, "evidence", "unit_id evidence_start evidence_end quote actor actor_role instrument relation review_status")
    if not units or units.keys() != assignments.keys():
        raise ValueError("Provide exactly one assignment per registered unit")
    covered = {unit["parent_doc_id"] for unit in units.values()}
    if covered != documents.keys():
        raise ValueError("Register only documents with analyzed units. Record exclusions separately.")
    texts = {}
    for doc, row in documents.items():
        source = (folder / row["source_path"]).resolve()
        if not source.is_relative_to(folder) or source.suffix.lower() != ".txt":
            raise ValueError(f"{doc}: expected a TXT path inside the input directory")
        texts[doc] = source.read_text(encoding="utf-8-sig")
    evidence_with_scope = []
    topics_by_units = {}
    for uid, unit in units.items():
        topic = assignments[uid]["topic_uid"]
        if topic not in topics or not topics[topic]["label"].strip():
            raise ValueError(f"{uid}: undeclared or unnamed topic {topic}")
        bounds(unit, "start_offset", "end_offset", len(texts[unit["parent_doc_id"]]))
        topics_by_units[uid] = topic
    for row in evidence:
        uid = row["unit_id"]
        if uid not in units:
            raise ValueError(f"Unregistered evidence unit {uid}")
        unit = units[uid]
        doc = unit["parent_doc_id"]
        text = texts[doc]
        a, b = bounds(row, "evidence_start", "evidence_end", len(text))
        if not int(unit["start_offset"]) <= a < b <= int(unit["end_offset"]):
            raise ValueError(f"{uid}: evidence is outside its unit")
        if text[a:b] != row["quote"] or not row["quote"].strip():
            raise ValueError(f"{uid}: evidence quote does not match original text")
        actor, role, tool = (row[key].strip() for key in ("actor", "actor_role", "instrument"))
        if not (actor or tool) or (actor and role not in ROLES) or (not actor and role):
            raise ValueError(f"{uid}: incomplete actor or instrument coding")
        relation, status = row["relation"], row["review_status"]
        if relation not in {"explicit", "independent"} or (relation == "explicit" and not (actor and tool)):
            raise ValueError(f"{uid}: invalid actor–instrument relationship")
        if status not in {"confirmed", "uncertain"}:
            raise ValueError(f"{uid}: invalid review status")
        evidence_with_scope.append(dict(row, actor=actor, actor_role=role, instrument=tool,
                                        document_id=doc, topic_uid=topics_by_units[uid],
                                        source_path=documents[doc]["source_path"]))
    return documents, units, topics, topics_by_units, evidence_with_scope


def save(destination, name, keys, rows):
    with (destination / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=keys.split())
        writer.writeheader()
        writer.writerows(rows)


def summaries(documents, units, topics, assignments, evidence):
    groupings = {
        "policy-topics": ("topic_uid label", defaultdict(set)),
        "policy-actors": ("actor actor_role", defaultdict(set)),
        "policy-instruments": ("instrument", defaultdict(set)),
        "actor-instrument": ("actor actor_role instrument", defaultdict(set)),
        "topic-actor-instrument": ("topic_uid actor actor_role instrument", defaultdict(set)),
    }
    for uid, topic in assignments.items():
        groupings["policy-topics"][1][topic, topics[topic]["label"]].add(uid)
    for row in evidence:
        if row["review_status"] != "confirmed":
            continue
        actor, role, tool, uid = (row[k] for k in ("actor", "actor_role", "instrument", "unit_id"))
        if actor:
            groupings["policy-actors"][1][actor, role].add(uid)
        if tool:
            groupings["policy-instruments"][1][tool,].add(uid)
        if row["relation"] == "explicit":
            groupings["actor-instrument"][1][actor, role, tool].add(uid)
            groupings["topic-actor-instrument"][1][row["topic_uid"], actor, role, tool].add(uid)
    result = {}
    for name, (keys, groups) in groupings.items():
        rows = []
        for labels, ids in groups.items():
            doc_ids = sorted({units[unit]["parent_doc_id"] for unit in ids})
            row = dict(zip(keys.split(), labels))
            rows.append(dict(row, unit_count=len(ids), document_count=len(doc_ids),
                             document_denominator=len(documents), document_ids=" | ".join(doc_ids),
                             unit_ids=" | ".join(sorted(ids))))
        rows.sort(key=lambda row: (-row["document_count"], -row["unit_count"], tuple(row[key] for key in keys.split())))
        result[name] = (keys + " unit_count document_count document_denominator document_ids unit_ids", rows)
    return result


def render(folder, result, cap, font):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties, fontManager
    from matplotlib.ticker import MaxNLocator
    import numpy as np

    if font:
        fontManager.addfont(font)
        plt.rcParams["font.family"] = FontProperties(fname=font).get_name()
    else:
        plt.rcParams["font.family"] = ["Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC", "DejaVu Sans"]
    plt.rcParams.update({"svg.fonttype": "none", "axes.unicode_minus": False})
    specs = [
        ("policy-topics", "政策主题", "unit_count", lambda row: row["label"], "#37699C"),
        ("policy-actors", "政策主体", "document_count", lambda row: f"{row['actor']}（{ROLE_LABELS[row['actor_role']]}）", "#427B8E"),
        ("policy-instruments", "政策工具", "document_count", lambda row: row["instrument"], "#B55636"),
    ]
    for name, title, field, label, color in specs:
        all_rows = result[name][1]
        rows = all_rows[:cap]
        if name == "policy-topics":
            rows += [row for row in all_rows[cap:] if row["topic_uid"] in {"-1", "noise"}
                     or row["topic_uid"].endswith(":-1")]
        if not rows:
            continue
        fig, ax = plt.subplots(figsize=(8, max(2.5, 1.8 + .37 * len(rows))), layout="constrained")
        bars = ax.barh([label(row) for row in rows], [row[field] for row in rows], color=color)
        ax.invert_yaxis()
        ax.set(title=title, xlabel="分析段落数" if name == "policy-topics" else f"覆盖文件数（共 {rows[0]['document_denominator']} 份）")
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.bar_label(bars, padding=4)
        ax.margins(x=.14)
        for spine in ("top", "right", "left"):
            ax.spines[spine].set_visible(False)
        for kind in ("svg", "png"):
            fig.savefig(folder / f"{name}.{kind}", dpi=300)
        plt.close(fig)
    rows = result["actor-instrument"][1]
    if not rows:
        return
    actors = list(dict.fromkeys((row["actor"], row["actor_role"]) for row in rows))[:cap]
    tools = list(dict.fromkeys(row["instrument"] for row in rows))[:cap]
    counts = {(row["actor"], row["actor_role"], row["instrument"]): row["document_count"] for row in rows}
    matrix = np.array([[counts.get((*actor, tool), 0) for tool in tools] for actor in actors])
    fig, ax = plt.subplots(figsize=(max(7, .84 * len(tools) + 3), max(3.3, .42 * len(actors) + 2.5)), layout="constrained")
    max_count = matrix.max()
    image = ax.imshow(matrix, cmap="Blues", aspect="auto", vmin=0, vmax=max(1, max_count))
    ax.set_xticks(range(len(tools)), tools, rotation=30, ha="right")
    ax.set_yticks(range(len(actors)), [f"{name}（{ROLE_LABELS[role]}）" for name, role in actors])
    for i, j in np.ndindex(matrix.shape):
        n = matrix[i, j]
        ax.text(j, i, str(n), ha="center", va="center", color="white" if n > .55 * max_count else "#25344B")
    fig.colorbar(image, ax=ax, label="原文明确联系的文件数")
    ax.set_title("政策主体与工具")
    for kind in ("svg", "png"):
        fig.savefig(folder / f"actor-instrument.{kind}", dpi=300)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--figures", action="store_true")
    parser.add_argument("--display-limit", type=int, default=10)
    parser.add_argument("--font", help="Path to a Chinese font for chart rendering")
    args = parser.parse_args()
    if args.display_limit < 1 or args.out.exists():
        parser.error("Provide a positive display limit and a new output directory")
    try:
        documents, units, topics, assignments, evidence = load(args.input.resolve())
        result = summaries(documents, units, topics, assignments, evidence)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.error(str(error))
    args.out.mkdir(parents=True)
    for name, (fields, rows) in result.items():
        save(args.out, name, fields, rows)
    save(args.out, "verified-evidence", "unit_id document_id topic_uid source_path evidence_start evidence_end quote actor actor_role instrument relation review_status", evidence)
    report = {
        "analyzed_documents": len(documents), "analyzed_units": len(units),
        "confirmed_evidence_rows": sum(r["review_status"] == "confirmed" for r in evidence),
        "uncertain_evidence_rows": sum(r["review_status"] == "uncertain" for r in evidence),
        "counting_rule": "Counts deduplicate units and documents within each category; categories can overlap.",
        "semantic_review": "provided by the caller; script validation checks references and exact source quotes",
        "display_limit": args.display_limit if args.figures else None,
    }
    (args.out / "policy-evidence-check.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.figures:
        render(args.out, result, args.display_limit, args.font)


if __name__ == "__main__":
    main()
