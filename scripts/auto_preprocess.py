"""Traceable policy units. Classification concerns text form, never topic meaning."""
from __future__ import annotations

from collections import Counter
import re


POLICY = {
    "id": "structural-policy-v1", "max_body_characters": 360,
    "short_paragraph_merge_characters": 100, "heading_context_characters": 70,
    "provenance": "provisional engineering limits, not calibrated semantic thresholds",
    "permitted_for_final_selection": False, "overlap": 0,
}
ARTICLE = re.compile(r"^第[零〇一二三四五六七八九十百千万\d]+条")
HEADING = re.compile(r"^(?:第[零〇一二三四五六七八九十百千万\d]+[章节]|[一二三四五六七八九十]+[、．.]|[（(][一二三四五六七八九十\d]+[）)])")
NORM = re.compile(r"应当|必须|不得|严禁|不超过|不少于|不低于|至少|最高|最低|达到|shall|must|may not", re.I)


def form_reason(text):
    """Only explicit layout artifacts are excluded. Substantive tables stay in raw text."""
    value = text.strip()
    if not any(c.isalpha() for c in value):
        return "number_symbol_or_page"
    if re.fullmatch(r"(?:20\d{2}[年/.-]\s*\d{1,2}(?:[月/.-]\s*\d{1,2}日?)?|[—－-]+\s*\d+\s*[—－-]+)", value):
        return "standalone_date_or_page"
    if re.search(r"[.．…·]{4,}\s*\d*\s*$", value):
        return "table_of_contents_leader"
    if re.match(r"^(?:https?://|www\.)\S+$", value, re.I):
        return "standalone_url"
    if re.match(r"^(?:\$\(|var\s+\w+\s*=|function\s*\(|</?(?:script|style)|document\.|window\.)", value):
        return "web_code"
    if re.fullmatch(r"(?:扫一扫.*|打印(?:本页)?|关闭(?:窗口)?|字号[：:].*|附件下载[：:]?|标\s*题[：:]|发文字号[：:]|发布时间[：:].*)", value):
        return "web_navigation_or_metadata_label"
    if re.fullmatch(r"[（(]此件公开发布[）)]", value):
        return "publication_marker"
    numbers = re.findall(r"\d+(?:[.．]\d+)?", value)
    numeric_share = sum(c.isdigit() or c in '.．%％+-＝=,，/ ' for c in value)/len(value)
    if len(numbers) >= 3 and numeric_share > .55 and not NORM.search(value):
        return "numeric_table_candidate_retained_in_parent"
    return None


def split_span(raw, start, end, limit):
    while start < end:
        stop = min(start + limit, end)
        if stop < end:
            options = list(re.finditer(r"[。！？!?；;]|\.\s", raw[start:stop]))
            if not options:
                options = list(re.finditer(r"[，,、\s]", raw[start:stop]))
            if options and options[-1].end() >= limit//3:
                stop = start + options[-1].end()
        if raw[start:stop].strip():
            yield start, stop
        start = stop


def policy_spans(raw, policy=None):
    cfg = dict(POLICY, **(policy or {}))
    limit = cfg['max_body_characters']
    if not isinstance(limit, int) or limit < 40:
        raise ValueError("max_body_characters must be an integer >= 40")
    rows = list(re.finditer(r"[^\r\n]+", raw))
    spans, exclusions, headings = [], [], []
    active = None
    context = ''

    def flush():
        nonlocal active
        if active is not None:
            a, b, heading = active
            spans.extend((x, y, heading) for x, y in split_span(raw, a, b, limit))
        active = None

    for match in rows:
        a, b = match.span()
        line = match.group().strip()
        if not line:
            continue
        reason = form_reason(line)
        if reason:
            flush()
            exclusions.append(dict(start_offset=a,end_offset=b,reason=reason))
            continue
        standalone_heading = (len(line) <= 70 and not re.search(r"[。；;！？!?]", line)
                              and not ARTICLE.match(line)
                              and (HEADING.match(line) or re.search(r"(?:办法|条例|规划|意见|方案|通知|纲要|细则)$", line)))
        if standalone_heading:
            flush()
            context = line[:cfg['heading_context_characters']]
            headings.append(dict(start_offset=a,end_offset=b,text=line))
            continue
        # Never merge distinct articles. Subitems retain their preceding heading/context.
        if ARTICLE.match(line):
            flush()
        if active is not None:
            current = raw[active[0]:active[1]]
            can_merge = (b-active[0] <= limit and len(current) < cfg['short_paragraph_merge_characters']
                         and not re.search(r"[。！？!?]$",current.strip())
                         and not (HEADING.match(line) and re.search(r"[。！？!?]$", current.strip())))
            if can_merge:
                active = active[0], b, active[2]
                continue
            flush()
        active = a, b, context
    flush()
    return spans, dict(policy=cfg,excluded_spans=exclusions,heading_spans=headings,
                       exclusion_counts=dict(Counter(e['reason'] for e in exclusions)),
                       excluded_characters=sum(e['end_offset']-e['start_offset'] for e in exclusions),
                       raw_characters=len(raw),units=len(spans),
                       raw_text_preserved=True,semantic_artifact_verdict=False)


def unit_views(raw, start, end, heading=''):
    display = raw[start:end]
    lexical = ' '.join(display.split())
    embedding = (heading+'\n'+lexical).strip() if heading else lexical
    return dict(text=display,display_text=display,embedding_text=embedding,lexical_text=lexical,
                heading_context=heading,valid_chars=sum(not c.isspace() for c in display))
