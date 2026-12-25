"""Write captions and portable, figure-specific reproduction notebooks."""

import csv
import json
from pathlib import Path
import shutil


FIGURE_TEXT = {
    "keywords": (
        "哪些词表征各重点主题",
        "同尺度极坐标分面把主题词并列呈现。等角宽扇区的面积正比于 c-TF-IDF，环线标注原权重。"
        "词权重用于描述词汇表征，主题含义以原文复核为依据。",
    ),
    "map": (
        "分析单元在固定投影中如何分布",
        "二维散点显示登记坐标与原聚类归属。标出重点主题，以灰叉显示未归类单元。"
        "如有全域小图，其方框标出主图范围。二维邻近关系受投影影响。",
    ),
    "prevalence": (
        "各主题覆盖多少分析单元",
        "条形长度表示各簇占全部归属行的比例，右侧给出单元数和百分比。"
        "段落口径下，原文件的长短和切分方式会影响份额。",
    ),
    "similarity": (
        "哪些主题的导出向量关系较近",
        "热图展示非离群主题向量的余弦相似度，按平均链接排序，对角线留空。"
        "颜色从冷到暖对应相似度升高，潜在合并关系需回到原文核查。",
    ),
    "trend": (
        "主题份额在当前语料中怎样随年份变化",
        "在每份文档内按登记的权重计算主题份额，再对同年文档等权平均。"
        "横轴第二行给出各年文档数，无文档年份留空，各面板共用纵轴。",
    ),
    "group": (
        "哪些组的主题份额相对总体更高或更低",
        "先在每份文件内归一化，再计算各组等权均值减去全部文件的等权均值。"
        "用百分点标数，蓝色为负，暖色为正。每行给出组内文件数，组内文件较少时应回查原始构成。",
    ),
    "concentration": (
        "哪些簇高度依赖单份父文档",
        "每点一簇，横轴为支持它的父文档数，纵轴为最大单一父文档贡献的单元份额。"
        "同一政策的关联版本是否独立须另行依据来源组检查。",
    ),
}


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_table(path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(dict.fromkeys(fields)), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def make_notebook(directory, name, title, caption, options):
    setup = """from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
from IPython.display import Image, display

# 相对路径以 Notebook 所在的 reproduction 目录为基准。
root = Path.cwd()
font = None  # 可设为本机中文字体路径
"""
    run = f"""options = {options!r}
redraw_root = root / "redraw"
redraw_root.mkdir(exist_ok=True)
run_dir = Path(mkdtemp(prefix="run-", dir=redraw_root)) / "figures"
command = [sys.executable, str(root / "scripts" / "plot_topics.py"), str(root / "inputs"),
           "--figures", {name!r}, "--out", str(run_dir), *options]
if font:
    command.extend(["--font", str(font)])
subprocess.run(command, check=True)
display(Image(filename=str(next(run_dir.glob("*.png"))), width=900))
print(run_dir)
"""
    cells = [
        {"cell_type": "markdown", "id": "figure", "metadata": {},
         "source": f"# {title}\n\n{caption}\n\n"
                   "在本目录打开并运行全部单元格。绘图只需 Matplotlib、NumPy、SciPy 和适用字体。"},
        *({"cell_type": "code", "id": cell_id, "metadata": {}, "source": source,
           "execution_count": None, "outputs": []}
          for cell_id, source in (("setup", setup), ("render", run))),
    ]
    notebook = {"cells": cells, "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
    }, "nbformat": 4, "nbformat_minor": 5}
    write_json(directory / f"{title}.ipynb", notebook)


def write_delivery(out, args, names, manifest, catalog, assignments, vectors, inventory, featured,
                   trend_topics, coordinates, run):
    plan = manifest["plan"]
    snapshot = f"候选 `{args.candidate}`"
    if getattr(args,"provisional",False):
        snapshot += "，探索性候选簇（待核项可见，非正式模型选择）"
    if plan["assurance_level"]:
        snapshot += f"，证据级别 `{plan['assurance_level']}`"
    if args.tier:
        snapshot += f"，文档层级 `{args.tier}`"
    descriptions = {}
    for name, parameters in manifest["figures"].items():
        question, caption = FIGURE_TEXT[name]
        body = f"{snapshot}。{caption}"
        if name == "keywords":
            body += f" 图示主题编号为 {'、'.join(parameters['topics'])}。"
        if name == "map":
            body += f" 主图 {parameters['main_panel_points']:,} 点，全域 {parameters['points']:,} 点。"
        if name in {"trend", "group"}:
            body += f" 文档内权重使用 `{args.weight_field}`。"
        descriptions[name] = f"{question}？{body}"
        (out / f"{names[name]}.md").write_text(
            f"# {names[name]}\n\n{descriptions[name]}\n\n底表为同名 CSV。\n", encoding="utf-8")
    write_json(out / "figure-plan.json", plan)
    if not args.notebooks:
        return

    repro = out / "reproduction"
    inputs = repro / "inputs"
    scripts = repro / "scripts"
    assets = repro / "assets"
    for directory in (inputs, scripts, assets):
        directory.mkdir(parents=True)
    for name in ("plot_topics.py", "figure_delivery.py"):
        shutil.copyfile(Path(__file__).with_name(name), scripts / name)
    shutil.copyfile(args.palette, assets / "paper-palette.json")
    write_json(inputs / "selected-model.json", {"candidate_id": args.candidate, "assurance_level": plan["assurance_level"]})
    write_json(inputs / "study-contract.json", {"route": plan["route"], "assurance_level": plan["assurance_level"]})
    write_table(inputs / "topic-catalog.csv", catalog.values(),
                ["topic_id", "topic_uid", "label", "artifact_status", "span_count"])
    assignment_fields = ["unit_id", "topic_id", "topic_uid", "parent_doc_id"]
    if args.weight_field != "unit-count":
        assignment_fields.append(args.weight_field)
    write_table(inputs / "assignments.csv", assignments, assignment_fields)
    if vectors:
        terms_fields = {"topic_id", "topic_uid", "term_weights", "embedding"}
        write_json(inputs / "topics.json", {"topics": [
            {key: value for key, value in vector.items() if key in terms_fields} for vector in vectors.values()
        ]})
    if inventory:
        assigned = {row["parent_doc_id"] for row in assignments}
        fields = ["doc", "year", "tier"]
        if args.group_field:
            fields.append(args.group_field)
        write_table(inputs / "document-inventory.csv", (inventory[key] for key in sorted(assigned & inventory.keys())),
                    fields)
    if coordinates:
        write_table(inputs / "display_projection.csv", coordinates.values(), ["unit_id", "x", "y"])
        write_json(inputs / "display_projection.json", manifest["projection"])
        write_json(inputs / "run.json", {"embedding_cache": {"cache_sha256": run["embedding_cache"]["cache_sha256"]}})

    options = ["--unit-label", args.unit_label, "--weight-field", args.weight_field,
               "--keyword-depth", str(args.keyword_depth)]
    if getattr(args,"provisional",False):
        options.append("--provisional")
    if args.tier:
        options.extend(["--tier", args.tier])
    if args.group_field:
        options.extend(["--group-field", args.group_field])
    if featured:
        options.extend(["--highlight", ",".join(featured)])
    if trend_topics:
        options.extend(["--trend-topic", ",".join(trend_topics)])
    for name, body in descriptions.items():
        make_notebook(repro, name, names[name], body, options)
