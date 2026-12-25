"""Deterministic corpus observations. No semantic declarations or model promotion."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import re
import statistics


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def spans(raw):
    """Non-overlapping paragraph/long sentence spans in the extracted source."""
    for para in re.finditer(r"[^\r\n]+", raw):
        start, end = para.span()
        while start < end:
            stop = min(start + 360, end)
            if stop < end:
                segment = raw[start:stop]
                boundaries = list(re.finditer(r"[。！？!?；;]|\.\s", segment))
                if not boundaries:
                    boundaries = list(re.finditer(r"\s|[，,、]", segment))
                if boundaries and boundaries[-1].end() >= 90:
                    stop = start + boundaries[-1].end()
            if raw[start:stop].strip():
                yield start, stop
            start = stop


def prepare(records, issues):
    """Keep every occurrence. Conflicting metadata cannot inherit a canonical value."""
    groups = defaultdict(list)
    for row in records:
        if not any(c.isalpha() for c in row["text"]):
            issues.append(dict(source=row["source"], reason="仅有数字或符号，未纳入正文分析"))
            continue
        groups[digest(row["text"])].append(row)
    docs, units = [], []
    for key, copies in groups.items():
        doc = dict(copies[0])
        doc["document_id"] = key
        doc["occurrences"] = [{k: v for k, v in item.items() if k != "text"} for item in copies]
        for field in ["year", "group"]:
            if len({(c[field], c.get(field + "_field")) for c in copies}) > 1:
                doc[field] = ""
                issues.append(dict(source=doc["source"], reason=f"相同正文的 {field} 字段有差异，未沿用任一副本的值"))
        docs.append(doc)
        bounds = list(spans(doc["text"]))
        doc["route"] = "long-document" if len(bounds) > 1 or len(doc["text"]) > 240 else "network-short"
        for a, b in bounds:
            units.append(dict(unit_id=f"{key[:20]}_{a}_{b}", parent_doc_id=key, start_offset=a, end_offset=b,
                              text=doc["text"][a:b], source=doc["source"], route=doc["route"]))
    return docs, units


def prepare_policy(records, issues, policy=None):
    """Keep immutable parents and audit the discovery view separately from raw text."""
    from auto_preprocess import POLICY, policy_spans, unit_views
    docs, _ = prepare(records, issues)
    units, audits = [], []
    for doc in docs:
        bounds, audit = policy_spans(doc['text'], policy)
        doc['route'] = 'long-document' if len(bounds)>1 or len(doc['text'])>240 else 'network-short'
        audit.update(parent_doc_id=doc['document_id'],source=doc['source'])
        audits.append(audit)
        for a,b,heading in bounds:
            units.append(dict(unit_id=f"{doc['document_id'][:20]}_{a}_{b}",parent_doc_id=doc['document_id'],
                              start_offset=a,end_offset=b,source=doc['source'],route=doc['route'],
                              **unit_views(doc['text'],a,b,heading)))
    return docs,units,dict(policy=dict(POLICY,**(policy or {})),documents=audits,
                           semantic_verdict_produced=False,raw_text_preserved=True)


# These are literal search cues. They never serve as a supervised coding dictionary.
CUES = {
    "规范表述": ("应当", "必须", "不得", "严禁", "禁止", "允许", "可以", "may not", "shall", "must"),
    "条件或例外": ("符合条件", "前提", "情形", "除外", "例外", "不适用", "无需", "免予", "限于", "unless", "except"),
    "职责表述": ("负责", "牵头", "配合", "监督", "实施", "会同", "主管部门", "履行", "responsible", "required to"),
    "措施用语": ("补贴", "补助", "奖励", "检查", "许可", "贷款", "培训", "资助", "处罚", "备案", "豁免"),
    "版本线索": ("修订", "修正", "废止", "替代", "同时停止", "amended", "repealed"),
    "拟议或研究表述": ("拟议", "拟定", "探索", "正在研究", "研究制定", "研究建立", "研究提出", "试行", "拟开展", "研究", "proposed"),
}
PATTERNS = {k: re.compile("|".join(re.escape(w) if not w.isascii() else r"\b"+w+r"\b"
                                   for w in words), re.I) for k, words in CUES.items()}


def cue_index(units):
    cues = defaultdict(list)
    for u in units:
        for name, pattern in PATTERNS.items():
            if pattern.search(u["text"]):
                cues[name].append(u)
    return cues


def dimensions(docs):
    result = {}
    for key in ("year", "group"):
        counts = Counter(d[key] for d in docs if d[key])
        fields = {d.get(key + "_field", "") for d in docs if d[key]}
        consistent = len(fields) == 1 and "" not in fields
        result[key] = dict(known=sum(counts.values()), fields=sorted(fields),
                           counts=dict(sorted(counts.items())) if consistent else {},
                           comparable=consistent and sum(counts.values()) == len(docs)
                           and len(counts) > 1 and min(counts.values()) >= 2)
    return result


def phrase_candidates(units):
    """Bound the vocabulary scan. Recount shortlisted strings on every unit separately."""
    vocab = Counter()
    used = 0
    for u in units:
        if used >= 180000:
            break
        sample = u["text"][:180000-used]
        used += len(sample)
        for match in re.finditer(r"[\u3400-\u9fff]+|[^\W\d_\u3400-\u9fff]{3,}", sample):
            token = match[0]
            if "\u3400" <= token[0] <= "\u9fff":
                for n in (2, 3, 4, 5, 6):
                    vocab.update(token[j:j+n] for j in range(len(token)-n+1))
            elif len(token) < 40:
                vocab[token] += 1
    skip = {"按照", "有关", "相关", "部门", "本市", "规定", "根据", "办法", "the", "and", "for", "from", "with", "that", "this", "are", "was", "has"}
    skip.update(word for words in CUES.values() for word in words)
    shortlist = (w for w, n in vocab.most_common() if n > 1 and w.lower() not in skip and
                 w[0] not in "的了和与并及在按对等为由于各或将该" and w[-1] not in "的了和与并及在按对等为由或将该")
    import itertools
    return list(itertools.islice(shortlist, 120))


def phrases(units, n_docs):
    if n_docs < 2:
        return []
    words = phrase_candidates(units)
    scored = []
    for word in words:
        parents = {u["parent_doc_id"] for u in units if word in u["text"]}
        if len(parents) >= 2:
            scored.append((len(parents), len(word), word))
    selected = []
    for count, _, word in sorted(scored, key=lambda t: (-t[0], -t[1], t[2])):
        if any(word in old or old in word or
               (len(word) >= 3 and (word[1:] in old or word[:-1] in old)) for old, _ in selected):
            continue
        selected.append((word, count))
        if len(selected) >= 8:
            break
    return selected


def corpus_profile(docs, units, issues, records, segmentation=None):
    lengths = [len(d["text"]) for d in docs]
    counts = Counter(u["parent_doc_id"] for u in units)
    routes = {d["route"] for d in docs}
    result=dict(records=records, documents=len(docs), units=len(units),
                duplicates=sum(len(d["occurrences"])-1 for d in docs), issues=len(issues),
                chars=sum(lengths), median_chars=statistics.median(lengths) if lengths else None,
                longest_chars=max(lengths, default=0), max_units_per_parent=max(counts.values(), default=0),
                route="mixed" if len(routes) > 1 else next(iter(routes), "none"),
                dimensions=dimensions(docs), fingerprint=digest(docs))
    if segmentation is not None:
        result.update(raw_document_fingerprint=result['fingerprint'],
                      segmentation_fingerprint=digest(segmentation),
                      fingerprint_basis='raw_documents_and_unit_views_v2',
                      fingerprint=digest(dict(documents=docs,segmentation=segmentation,units=units)))
    return result


def questions(profile, cues, strings):
    n = profile["documents"]
    if not n:
        return []
    result = []

    def suggest(question, reason, method):
        result.append(dict(question=question, reason=reason, method=method, selected=not result))

    anchors = "、".join(f"“{w}”" for w, _ in strings[:2])
    scope = f"涉及{anchors}的" if anchors else ""
    if "职责表述" in cues and ("条件或例外" in cues or "规范表述" in cues):
        suggest("各条款把哪些责任交给谁，适用条件或例外如何限定这些责任？",
                f"有 {len(cues['职责表述'])} 个片段命中职责用语，材料也含规范或条件线索。",
                "逐条核对主体、动作、否定、条件和例外。分开发文与执行角色，回读上下文后才能建立关系。")
    if "版本线索" in cues:
        suggest("材料提到哪些修订或废止安排，能否找到对应的前后文本？",
                f"{len(cues['版本线索'])} 个片段含版本用语。", "先核对前后件、效力和条款编号，再比较改动。")
    for k, name in [("year", "年份"), ("group", "分组")]:
        axis = profile["dimensions"][k]
        if axis["comparable"]:
            suggest(f"按{axis['fields'][0]}划分，{scope}表述在不同{name}中有何异同？",
                    f"{n} 份去重文本均有该字段，共 {len(axis['counts'])} 个取值。",
                    "核对来源、文种、覆盖和分母。先看字串分布，再在统一口径下回读差异。")
    if strings:
        suggest(f"{anchors}在不同原文中是否表达同一事项？",
                "这些字串在多份去重文本中原样出现，也可能来自固定模板。",
                "检查原句和反例，剔除格式因素后再解释议题。")
    if n > 1:
        suggest("哪些议题有跨文本支持，哪些仅由单篇反复提及？",
                f"共 {n} 份去重文本、{profile['units']} 个片段，单篇最多贡献 {profile['max_units_per_parent']} 个片段。",
                "条件允许时按片段聚类，回到父文本检查边界、未归类内容与来源依赖。")
    else:
        suggest("这份材料直接陈述了什么，哪些限定语会改变解读？",
                "仅有一份不同正文。", "按段细读并引用原文，只做个案描述。")
    return result


def evidence(units, needle=None):
    # Show one snippet per distinct parent, with exact offsets. Full texts stay in the ledger.
    refs, seen = [], set()
    for u in units:
        if u["parent_doc_id"] in seen or (needle and needle not in u["text"]):
            continue
        if len(refs) >= 3:
            break
        seen.add(u["parent_doc_id"])
        refs.append({k: u[k] for k in ["unit_id", "source", "start_offset", "end_offset", "parent_doc_id"]}
                    | {"quote": u["text"]})
    return refs


def observations(profile, units, cues, strings):
    n = profile["documents"]
    if n == 0:
        return []
    output = [dict(statement=f"按提取正文逐字去重后获得 {n} 份文本、{len(units)} 个片段。"
                             f"正文长度中位数为 {profile['median_chars']:g} 字符。",
                   scope="按提取后的字符计，含空白。下列引文为定位示例，全部计数可由原文表复算。",
                   evidence=evidence(units))]
    for name, hits in cues.items():
        count = len({u["parent_doc_id"] for u in hits})
        output.append(dict(statement=f"{count}/{n} 份去重文本出现“{name}”检索词，涉及 {len(hits)} 个片段。",
                           scope="只计字面命中，同一份文本可以命中多组。语义与适用条件待逐条核对。",
                           evidence=evidence(hits)))
    for word, count in strings[:3]:
        output.append(dict(statement=f"{count}/{n} 份去重文本至少有一段含“{word}”。",
                           scope="对候选字串按原形、区分大小写复算。它可能是片语的一部分。",
                           evidence=evidence(units, word)))
    return output


def chart_plan(profile, cues, strings, topics, docs):
    if not profile["documents"]:
        return []
    charts = []

    def plot(code, title, caption, reason, pairs):
        rows = [dict(label=str(k), value=int(v)) for k, v in pairs]
        if len(rows) > 14:
            rows = rows[:13] + [dict(label="其余项合计（折叠）", value=sum(r["value"] for r in rows[13:]))]
        denominator = profile["units"] if code == "clusters" else profile["documents"]
        charts.append(dict(id=code, title=title, caption=caption, reason=reason, rows=rows, denominator=denominator))

    n = profile["documents"]
    if cues:
        plot("cues", "哪些表述值得回读", f"分母为 {n} 份去重文本。每组内按正文计一次，各组可重合。",
             "将带有职责、约束或条件等检索线索的文本定位到原句。",
             sorted([(k, len({u['parent_doc_id'] for u in hits})) for k, hits in cues.items()], key=lambda p: -p[1]))
    if topics:
        plot("clusters", "机器分簇与未归类片段", f"共 {profile['units']} 个片段。按片段数计，长文可能占较大比重。",
             "查看大簇与未归类内容，安排核查顺序。每个簇的来源数见模型表。",
             [("未归类 −1" if t["topic"] == -1 else f"簇 {t['topic']}", t["count"]) for t in topics])
    if strings and (not topics or not cues):
        plot("phrases", "跨文本重复字串", f"按含字串的不同正文计数，分母为 {n}。同一正文可多次入列。",
             "识别可能值得比较的措辞和固定模板。候选字串没有分词或语义保证。", strings)
    for key, label in [("year", "年份"), ("group", "组别")]:
        dim = profile["dimensions"][key]
        if dim["comparable"] and 2 <= len(cues) and len(dim["counts"]) <= 14:
            groups = defaultdict(set)
            for doc in docs:
                groups[doc[key]].add(doc["document_id"])
            rows = []
            for value in dim["counts"]:
                ids = groups[value]
                for k, hits in cues.items():
                    matches = ids.intersection(u["parent_doc_id"] for u in hits)
                    rows.append(dict(label=value, cue=k, value=len(matches), denominator=len(ids)))
            charts.append(dict(id="matrix_"+key, kind="matrix", title=f"不同{label}的表述覆盖",
                               caption=f"按{dim['fields'][0]}分行。每格为含检索词的正文数 / 该行去重正文数。深色表示比例较高。",
                               reason="比较同一组检索词的覆盖。零值仅表示未命中字面形式，组间差异也可能来自样本构成。",
                               rows=rows))
            continue
        if len(dim["counts"]) > 1:
            pairs = list(dim["counts"].items())
            if key == "group":
                pairs.sort(key=lambda t: -t[1])
            if dim["known"] < n:
                pairs.insert(0, ("（缺失或冲突）", n-dim["known"]))
            plot("by_"+key, f"按{label}查看样本构成", f"按 {dim['fields'][0]} 原字段统计 {n} 份去重文本。未观察到的类别不补零。",
                 "检查收集是否集中在少数取值。这里的高低只反映样本量。", pairs)
    return charts
