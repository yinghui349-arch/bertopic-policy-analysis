"""Write portable, script-free exploratory reports and editable count plots."""
from __future__ import annotations

from html import escape
from pathlib import Path
import re
import base64
import unicodedata


STATUS = {
    "blocked": ("无可用正文", "本次仅记录读取情况。现有材料无法支持内容分析。"),
    "limited": ("分析范围受限", "只描述本次可读材料。解释前请核对文末的限制和读取记录。"),
    "exploratory": ("探索性分析", "结果描述本次纳入的文本。研究问题和机器分簇均需结合原文判断。"),
}
MODEL = {"fitted": "已拟合", "skipped": "已跳过", "failed": "运行失败"}
STATS = {"records": "读取记录", "documents": "去重正文", "units": "分析片段",
         "duplicates": "重复记录", "issues": "读取提示"}


def _clean(value):
    # Exclude controls forbidden in XML 1.0; never interpret source markup.
    return re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "�", str(value))


def _h(value):
    return escape(_clean(value))


def _md(value):
    # Keep each interpolated field on one line. Escape inline links, image
    # syntax, table cells, raw HTML, autolinks, backticks and block syntax.
    return re.sub(r"([\\`*_{}\[\]()#+.!|>:~$=-])", r"\\\1",
                  escape(" ".join(_clean(value).split()), quote=False))


def _wrap(value, width):
    lines, line, n = [], "", 0
    for c in " ".join(_clean(value).split()):
        size = 2 if unicodedata.east_asian_width(c) in "WFA" else 1
        if n + size > width:
            lines.append(line)
            n, line = 0, ""
        line += c
        n += size
    return lines + [line]


def _matrix(chart):
    rows = chart["rows"]
    names = list(dict.fromkeys(r["label"] for r in rows))
    cues = list(dict.fromkeys(r["cue"] for r in rows))
    cells = {(r["label"],r["cue"]):r for r in rows}
    w = (860-190)/len(cues)
    parts = []

    def label(x, y, value, size=15, color="#243347", align="middle"):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{align}" fill="{color}">{_h(value)}</text>')

    label(22, 38, chart["title"], 22, align="start")
    y = 68
    for line in _wrap(chart["caption"], 92):
        label(22, y, line, 15, "#43576B", "start")
        y += 22
    for j, cue in enumerate(cues):
        label(190+(j+.5)*w, y+19, cue, 13)
    y += 34
    for i, name in enumerate(names):
        lines = _wrap(name, 18)
        if len(lines) > 2:
            lines = lines[:1] + [f"…（第 {i+1} 组）"]
        for j, line in enumerate(lines):
            label(173, y+30+j*18-(len(lines)-1)*9, line, 14, align="end")
        for j, cue in enumerate(cues):
            r = cells[name,cue]
            v, d = r["value"], r["denominator"]
            p = v/d
            color = "#%02x%02x%02x" % tuple(round(a+(b-a)*p) for a,b in zip((241,246,249),(16,87,101)))
            parts.append(f'<rect x="{190+j*w}" y="{y}" width="{w-3}" height="47" fill="{color}">'
                         f'<title>{_h(name)} · {_h(cue)} · {p:.1%}</title></rect>')
            label(190+(j+.5)*w, y+29, f"{v}/{d}", 15 if len(str(d))<6 else 11, "#fff" if p>.65 else "#102A34")
        y += 50
    y += 20
    return (f'<svg xmlns="http://www.w3.org/2000/svg" role="img" width="890" height="{y}" viewBox="0 0 890 {y}" '
            f'font-family="Microsoft YaHei, PingFang SC, sans-serif"><title>{_h(chart["title"])}</title>'
            f'<rect width="890" height="{y}" fill="#fff"/>' + "".join(parts) + "</svg>")


def _plot(chart):
    """A zero-based count axis within each panel. Long names keep CSV row order."""
    rows = chart["rows"]
    peak = chart["denominator"]
    labels = []

    def label(x, y, value, size=15, color="#243347", anchor="start", weight=400):
        labels.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
                      f'font-weight="{weight}" text-anchor="{anchor}">{_h(value)}</text>')

    y = 38
    for line in _wrap(chart["title"], 66):
        label(22, y, line, 22, weight=700)
        y += 30
    for line in _wrap(chart["caption"], 90):
        label(22, y, line, 15, "#43576B")
        y += 22
    y += 10
    x = 252
    for i, row in enumerate(rows, 1):
        lines = _wrap(row["label"], 21)
        if len(lines) > 3:
            lines = lines[:2] + [f"…（底表第 {i} 项）"]
        height = 22 + len(lines) * 20
        cy = y + height // 2
        for j, line in enumerate(lines):
            label(x-15, cy+5+20*j-10*(len(lines)-1), line, anchor="end")
        v = int(row["value"])
        color = "#737780" if str(row["label"]).startswith("未归类") else "#246877"
        labels.append(f'<rect x="{x}" y="{cy-8}" width="490" height="16" fill="#EBF1F3"/>')
        labels.append(f'<rect x="{x}" y="{cy-8}" width="{490*v/peak:.4f}" height="16" '
                      f'fill="{color}"><title>{_h(row["label"])} · {v:,}</title></rect>')
        label(863, cy+5, f"{v:,} / {peak:,}", 14, anchor="end", weight=600)
        y += height
    y += 18
    return (f'<svg xmlns="http://www.w3.org/2000/svg" role="img" width="890" height="{y}" '
            f'viewBox="0 0 890 {y}" font-family="Microsoft YaHei, PingFang SC, sans-serif">'
            f'<title>{_h(chart["title"])}</title><desc>{_h(chart["caption"])}</desc>'
            f'<rect width="890" height="{y}" fill="#FFFFFF"/>'
            + "\n".join(labels) + "</svg>\n")


CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f6f7f8;color:#222e40;font:16px/1.75 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
main{margin:auto;max-width:1030px;padding:34px clamp(16px,4vw,50px) 60px}
header{border-top:5px solid #246877;padding-top:18px}
small,figcaption,.note{color:#4e6070;font-size:.91rem}
header small{font-weight:650;letter-spacing:1.3px}
h1,h2,h3,p{margin:0 0 .5em}h1{font-size:clamp(28px,4vw,39px);line-height:1.35;margin-top:10px}
h2{font-size:22px;margin-top:36px}h3{font-size:17px}
a,summary{color:#175d69;text-underline-offset:3px}summary{cursor:pointer}
strong{font-weight:680}ul{padding-left:1.35em}li+li{margin-top:7px}
.stats{display:flex;gap:1px;flex-wrap:wrap;background:#dce4e7;border:1px solid #dce4e7;margin:22px 0}
.stats div{min-width:106px;flex:1;background:white;padding:14px 18px}
dt{font-size:14px;color:#4e6070}dd{margin:0;font-size:26px;font-weight:600;font-variant-numeric:tabular-nums}
article,figure,.panel{background:white;border:1px solid #dce4e7;margin:12px 0;padding:18px 22px}
.first{border-left:4px solid #246877}.tag{color:#246877;font-weight:650;margin-right:10px}
blockquote{margin:12px 0 0;padding:6px 15px;border-left:2px solid #c6d8df;white-space:pre-wrap}
figure{padding:8px}figcaption{padding:10px 16px;border-top:1px solid #e3e9eb}
.scroll{overflow:auto}svg{display:block;width:100%;min-width:640px;height:auto}
table{width:100%;border-collapse:collapse;text-align:left;background:white;font-size:.93rem}
th,td{padding:10px 14px;border:1px solid #dce4e7;vertical-align:top}
th{background:#eaf1f3;white-space:nowrap}td:first-child{min-width:90px}
footer{border-top:1px solid #c6d8df;padding-top:14px;margin-top:30px;color:#4e6070}
@media print{body{background:white}main{padding:0}.scroll{overflow:visible}svg{min-width:0}
article,figure,tr{break-inside:avoid}h2{break-after:avoid}}
"""


def render(report: dict, out: Path) -> None:
    """Render the same observations in both formats, with no remote assets."""
    out.mkdir(parents=True, exist_ok=True)
    status = report["status"]
    name, intro = STATUS[status]
    title = f"语料分析报告 · {name}"
    profile = report["profile"]
    html = [f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>{CSS}</style></head><body><main>
<header><small>BERTopic Policy Analysis</small><h1>{title}</h1><p>{intro}</p></header><dl class="stats">"""]
    md = [f"# {title}", intro]
    for key, display in STATS.items():
        value = f"{int(profile[key]):,}"
        html.append(f"<div><dt>{display}</dt><dd>{value}</dd></div>")
    html.append("</dl>")
    md.append(" · ".join(f"{v} {int(profile[k]):,}" for k, v in STATS.items()))

    def heading(text):
        html.append(f"<h2>{text}</h2>")
        md.append(f"## {text}")

    overview=report.get('input_overview')
    if overview:
        heading('输入范围与正文单元')
        text=(f"本次纳入 {overview.get('selected_records',0)} 条正文记录；另有 {overview.get('context_records',0)} 条可读记录"
              f"保留为其他层级或背景，未混入本轮模型。选择依据：{overview.get('selection_basis','all_readable_records')}。")
        prep=report.get('preprocessing_overview',{})
        if prep.get('policy'):
            text+=f"结构处理记录了 {prep.get('excluded_spans',0)} 处版面/附表候选排除，原始正文和字符位置保留；排除不等于这些材料没有研究价值。"
        html.append('<p>'+_h(text)+'</p>')
        md.append(_md(text))

    interpretation=report.get('agent_interpretation')
    if interpretation:
        heading('原文复核的主要观察')
        html.append(f'<p>{_h(interpretation["question"])}</p><p class="note">'
                    f'登记已读 {interpretation["read_units"]}/{interpretation["total_units"]} 个片段，未作独立人工验证。</p>')
        for claim in interpretation.get('claims',[]):
            html.append(f'<article><h3>{_h(claim["statement"])}</h3><p>{_h(claim["boundary"])}</p>'
                        '<details><summary>查看支持原文与反例</summary>')
            for side,title in [('support','支持原文'),('counter','反例或边界原文')]:
                for ref in claim[side][:2]:
                    html.append(f'<blockquote>{_h(ref["quote"])}</blockquote><small>{title} · {_h(ref["source"])} · '
                                f'{ref["start"]}–{ref["end"]}</small>')
            html.append(f'<p class="note">反例核查：{_h(claim["countercheck"])}</p></details></article>')
            md.extend([f'### {_md(claim["statement"])}',_md(claim['boundary'])])
        html.append('<p><a href="interpretation.html">完整逐簇边界与解读</a> · <a href="evidence.json">证据明细</a></p>')

    visualization=report.get('topic_visualization',{})
    if visualization:
        heading('全库主题图谱 · 探索')
        html.append(f'<p class="note">{_h(visualization["reason"])}</p>')
        md.append(_md(visualization['reason']))
        for figure in visualization.get('figures',[]):
            path=out/figure['png']
            data=base64.b64encode(path.read_bytes()).decode('ascii')
            html.append(f'<figure><img style="display:block;width:100%;height:auto" src="data:image/png;base64,{data}" '
                        f'alt="{_h(figure["title"])}"><figcaption>{_h(figure["caption"])} '
                        f'<a href="{_h(figure["svg"])}">SVG</a> · <a href="{_h(figure["data"])}">底表</a></figcaption></figure>')
            md.extend([f'### {_md(figure["title"])}',f'![{_md(figure["title"])}]({figure["png"]})',_md(figure['caption'])])

    if status != "blocked" and report["questions"]:
        heading("研究问题建议")
        for q in report["questions"]:
            cls, tag = ("first", "优先") if q["selected"] else ("", "备选")
            html.append(f'<article class="{cls}"><h3><span class="tag">{tag}</span>{_h(q["question"])}</h3>'
                        f'<p>{_h(q["reason"])}</p><p class="note">{_h(q["method"])}</p></article>')
            md.extend([f'### {tag} · {_md(q["question"])}', _md(q["reason"]), _md(q["method"])])

    if status != "blocked" and report["findings"]:
        heading("可复算的文本描述")
        for f in report["findings"]:
            html.append(f'<article><h3>{_h(f["statement"])}</h3><p class="note">{_h(f["scope"])}</p>')
            md.extend([f'**{_md(f["statement"])}**', _md(f["scope"])])
            refs = f["evidence"]
            if refs:
                html.append(f"<details><summary>查看原文示例（{len(refs)}）</summary>")
                for ref in refs:
                    locator = f'{ref["source"]} · {ref["unit_id"]}'
                    html.append(f'<blockquote>{_h(ref["quote"])}</blockquote><small>{_h(locator)}</small>')
                    md.append(f'> {_md(ref["quote"])}\n>\n> {_md(locator)}')
                html.append("</details>")
            html.append("</article>")

    if status != "blocked" and report["charts"]:
        heading("分布与覆盖")
        for chart in report["charts"]:
            key = chart["id"]
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", key):
                raise ValueError("Invalid chart id")
            image = _matrix(chart) if chart.get("kind") == "matrix" else _plot(chart)
            (out / f"{key}.svg").write_text(image, encoding="utf-8")
            html.append(f'<figure><div class="scroll">{image}</div><figcaption>{_h(chart["reason"])} '
                        f'<a href="{key}.svg">矢量图</a> · <a href="{key}.csv">底表</a></figcaption></figure>')
            md.extend([f'### {_md(chart["title"])}', f'![计数图]({key}.svg)',
                       _md(chart["caption"]), f'{_md(chart["reason"])} [底表]({key}.csv)'])

    heading("BERTopic 运行记录")
    model = report["model"]
    note = f'{MODEL[model["status"]]} · {model["reason"]}'
    html.append(f'<p>{_h(note)}</p>')
    md.append(_md(note))
    if status != "blocked" and model["status"] == "fitted" and report["topics"]:
        reviewed=any('label' in t for t in report['topics'])
        note = ("下表为经Agent原文抽读后暂名的探索性候选簇，未作独立人工验证。" if reviewed else
                "下表为尚未核验语义的机器簇。")+"−1 表示未归类。每份正文可贡献多个片段，也可涉及多个簇。"
        html.append(f'<p class="note">{note}</p><div class="scroll"><table><thead><tr>'
                    '<th>簇编号</th>'+('<th>原文暂名</th>' if reviewed else '')+
                    '<th>片段数</th><th>涉及正文数</th><th>候选词</th></tr></thead><tbody>')
        rows = ["| 簇编号 | "+('原文暂名 | ' if reviewed else '')+"片段数 | 涉及正文数 | 候选词 |",
                "|---|"+('---|' if reviewed else '')+"---:|---:|---|"]
        for t in report["topics"]:
            cells = [t["topic"]]+([t['label']] if reviewed else [])+[t["count"], t["parents"], "、".join(t["terms"]) or "—"]
            html.append("<tr>" + "".join(f"<td>{_h(c)}</td>" for c in cells) + "</tr>")
            rows.append("| " + " | ".join(map(_md, cells)) + " |")
        html.append("</tbody></table></div>")
        md.extend([note, "\n".join(rows)])

    if report["limitations"]:
        heading("解释范围与限制")
        html.append('<ul>' + "".join(f"<li>{_h(s)}</li>" for s in report["limitations"]) + "</ul>")
        md.append("\n".join("- " + _md(s) for s in report["limitations"]))
    if report["issues"]:
        heading("读取与处理提示")
        note = "同一来源可能有多条提示，部分记录仍可用。提示条数不代表排除的文本数量。"
        html.append(f'<p class="note">{note}</p><details class="panel" open><summary>逐条定位</summary><ul>')
        md.extend([note, "\n".join(f'- {_md(i["source"])} · {_md(i["reason"])}' for i in report["issues"])])
        for issue in report["issues"]:
            html.append(f'<li><strong>{_h(issue["source"])}</strong> · {_h(issue["reason"])}</li>')
        html.append("</ul></details>")
    footer = "本报告用于探索，未完成独立验证。"
    html.append(f"<footer>{footer}</footer></main></body></html>")
    md.append(footer)
    (out / "report.html").write_text("\n".join(html) + "\n", encoding="utf-8")
    (out / "report.md").write_text("\n\n".join(md) + "\n", encoding="utf-8")
