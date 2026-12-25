"""Check policy coding structure, exact evidence and descriptive counting eligibility.

This does not perform extraction, semantic review, accuracy evaluation or scoring.
Requires Python 3.10+ and the standard library only.
"""

import argparse
from collections import Counter
import json
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def indexed(rows, key):
    require(isinstance(rows, list), f"{key}: expected a list")
    result = {}
    for row in rows:
        require(isinstance(row, dict), f"{key}: expected objects")
        ident = row.get(key)
        require(nonempty(ident) and ident not in result, f"Empty or duplicate {key}: {ident}")
        result[ident] = row
    return result


def local_file(base, value):
    require(nonempty(value), "Expected a relative file path")
    relative = Path(value)
    require(not relative.is_absolute(), f"Expected relative file: {value}")
    path = (base / relative).resolve()
    require(path.is_relative_to(base) and path.is_file(), f"Missing or outside-bundle file: {value}")
    return path


def offsets(row, length, label):
    start, end = row.get("start"), row.get("end")
    require(type(start) is int and type(end) is int and 0 <= start < end <= length,
            f"{label}: invalid character offsets")
    return start, end


def references(row, field, available, required=False):
    ids = row.get(field, [])
    require(isinstance(ids, list) and all(nonempty(i) for i in ids), f"{field}: expected ID list")
    require(len(ids) == len(set(ids)), f"{field}: duplicate references")
    require(not required or bool(ids), f"{field}: references required")
    require(all(i in available for i in ids), f"{field}: unknown reference")
    return ids


def review(row, runs, label):
    require(row.get("run_id") in runs, f"{label}: unknown run_id")
    require(row.get("review_status") in {"unreviewed", "confirmed", "uncertain", "rejected"},
            f"{label}: invalid review_status")
    require(row.get("evidence_basis") in {"explicit", "contextual", "inferred"},
            f"{label}: invalid evidence_basis")
    if row["review_status"] == "confirmed":
        require(nonempty(row.get("reviewer_id")), f"{label}: confirmed coding requires reviewer_id")
    if "repeat_agreement" in row:
        n = row["repeat_agreement"]
        require(type(n) in {int, float} and 0 <= n <= 1, f"{label}: invalid repeat_agreement")


def validate(bundle, base):
    base = Path(base).resolve()
    require(isinstance(bundle, dict) and bundle.get("schema_version") == "policy-coding/1",
            "Expected schema_version policy-coding/1")
    config = bundle.get("config", {})
    require(isinstance(config, dict), "config must be an object")
    require(nonempty(config.get("research_question")), "Define research_question")
    tasks = config.get("task_modes", [])
    require(isinstance(tasks, list) and bool(tasks) and all(nonempty(t) for t in tasks)
            and set(tasks) <= {"overview", "coding", "comparison", "synthesis", "matching", "evaluation"},
            "Define supported task_modes")
    book = config.get("codebook", {})
    require(isinstance(book, dict), "codebook must be an object")
    require(nonempty(book.get("version")), "Define codebook version")
    fields, relation_types = book.get("fields", {}), book.get("relations", {})
    require(isinstance(fields, dict) and bool(fields) and isinstance(relation_types, dict),
            "Define codebook fields and relations")
    for key, definition in list(fields.items()) + list(relation_types.items()):
        require(nonempty(key) and isinstance(definition, dict) and nonempty(definition.get("definition")),
                f"{key}: codebook definition required")
        if "labels" in definition:
            require(isinstance(definition["labels"], list) and bool(definition["labels"]),
                    f"{key}: labels must be a nonempty list")

    docs = indexed(bundle.get("documents", []), "document_id")
    units = indexed(bundle.get("units", []), "unit_id")
    evidence = indexed(bundle.get("evidence", []), "evidence_id")
    runs = indexed(bundle.get("runs", []), "run_id")
    assertions = indexed(bundle.get("assertions", []), "assertion_id")
    relations = indexed(bundle.get("relations", []), "relation_id")
    claims = indexed(bundle.get("claims", []), "claim_id")
    require(bool(docs) and bool(units), "Register documents and analyzed units")
    require(not (assertions.keys() & relations.keys()), "Assertion and relation IDs must be distinct")

    texts = {}
    for ident, doc in docs.items():
        source = local_file(base, doc.get("source_path"))
        require(source.suffix.lower() == ".txt", f"{ident}: expected UTF-8 TXT")
        texts[ident] = source.read_text(encoding="utf-8-sig")
    for ident, unit in units.items():
        doc = unit.get("document_id")
        require(doc in docs, f"{ident}: unknown document")
        offsets(unit, len(texts[doc]), ident)
    for ident, span in evidence.items():
        require(span.get("unit_id") in units, f"{ident}: unknown unit")
        unit = units[span["unit_id"]]
        text = texts[unit["document_id"]]
        start, end = offsets(span, len(text), ident)
        require(unit["start"] <= start < end <= unit["end"], f"{ident}: evidence outside unit")
        require(nonempty(span.get("quote")) and text[start:end] == span["quote"],
                f"{ident}: quote does not match original text")
    for ident, run in runs.items():
        method = run.get("method")
        required = {"human": ["reviewer_id"], "rule": ["rule_version"],
                    "llm": ["model", "prompt_version", "codebook_version"],
                    "student": ["model", "teacher_run_id", "gold_evaluation_artifact"]}
        require(method in required, f"{ident}: unsupported method")
        require(all(nonempty(run.get(k)) for k in required[method]), f"{ident}: missing run provenance")
        if method == "llm":
            require(run["codebook_version"] == book["version"], f"{ident}: codebook version mismatch")
        if method == "student":
            require(run["teacher_run_id"] in runs and run["teacher_run_id"] != ident,
                    f"{ident}: unknown or self teacher")
            require(runs[run["teacher_run_id"]].get("method") == "llm", f"{ident}: teacher must be an LLM run")
            local_file(base, run["gold_evaluation_artifact"])

    eligible = []
    for ident, row in assertions.items():
        uid, field, state = row.get("unit_id"), row.get("field_id"), row.get("state")
        require(uid in units and field in fields, f"{ident}: unknown unit or codebook field")
        require(state in {"present", "not_mentioned", "not_applicable", "uncertain"}, f"{ident}: invalid state")
        review(row, runs, ident)
        spans = references(row, "evidence_ids", evidence, required=state == "present")
        if state == "present":
            value = row.get("value")
            require(type(value) in {str, int, float, bool} and (not isinstance(value, str) or value.strip()),
                    f"{ident}: present value must be a nonempty scalar")
            if "labels" in fields[field]:
                require(any(type(value) is type(v) and value == v for v in fields[field]["labels"]),
                        f"{ident}: value outside codebook labels")
            require(any(units[evidence[e]["unit_id"]]["document_id"] == units[uid]["document_id"] for e in spans),
                    f"{ident}: no evidence from its document")
        else:
            require(row.get("value") is None, f"{ident}: non-present value must be null")
            if state == "not_mentioned":
                checked = references(row, "coverage_unit_ids", units, required=True)
                require(uid in checked, f"{ident}: coverage does not include target unit")
            if state == "not_applicable":
                require(nonempty(row.get("rationale")), f"{ident}: explain non-applicability")
            if state == "uncertain":
                require(row["review_status"] != "confirmed", f"{ident}: uncertain cannot be confirmed")
        if state == "present" and row["review_status"] == "confirmed" and row["evidence_basis"] != "inferred":
            eligible.append(ident)

    eligible_set = set(eligible)
    eligible_relations = []
    for ident, row in relations.items():
        source, target = row.get("source_id"), row.get("target_id")
        require(source in assertions and target in assertions and source != target,
                f"{ident}: unknown or identical endpoints")
        require(row.get("relation_type") in relation_types, f"{ident}: unknown relation type")
        review(row, runs, ident)
        spans = references(row, "evidence_ids", evidence, required=True)
        endpoint_units = {assertions[i]["unit_id"] for i in (source, target)}
        support_units = {evidence[e]["unit_id"] for e in spans}
        require(endpoint_units <= support_units, f"{ident}: missing endpoint-unit evidence")
        if row["review_status"] == "confirmed" and row["evidence_basis"] != "inferred" and {source, target} <= eligible_set:
            eligible_relations.append(ident)

    available = {**assertions, **relations}
    descriptive = eligible_set | set(eligible_relations)
    for ident, row in claims.items():
        kind = row.get("claim_type")
        require(kind in {"text_description", "interpretation", "predictive_association", "causal_effect"},
                f"{ident}: invalid claim_type")
        require(nonempty(row.get("statement")) and nonempty(row.get("scope")), f"{ident}: state claim and scope")
        supports = references(row, "support_ids", available, required=True)
        require(isinstance(row.get("limitations"), list), f"{ident}: register limitations")
        if kind == "text_description":
            require(set(supports) <= descriptive, f"{ident}: unreviewed/inferred coding cannot support direct description")
        if kind in {"predictive_association", "causal_effect"}:
            local_file(base, row.get("outcome_artifact"))
        if kind == "causal_effect":
            local_file(base, row.get("identification_artifact"))

    return {
        "schema_version": bundle["schema_version"], "documents": len(docs), "units": len(units),
        "assertions": len(assertions), "relations": len(relations), "claims": len(claims),
        "assertion_states": dict(Counter(r["state"] for r in assertions.values())),
        "eligible_assertion_ids": sorted(eligible), "eligible_relation_ids": sorted(eligible_relations),
        "units_without_assertions": sorted(set(units) - {a["unit_id"] for a in assertions.values()}),
        "validation_scope": "Structure, exact quotes, provenance and counting eligibility only; not semantic truth, independent accuracy, completeness or causal identification."
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--out", type=Path, help="Write a new validation report; never overwrite")
    args = parser.parse_args()
    try:
        path = args.bundle.resolve()
        bundle = json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=lambda v: (_ for _ in ()).throw(ValueError(f"Invalid JSON constant: {v}")))
        report = validate(bundle, path.parent)
        result = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.out:
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(result)
        print(result, end="")
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
