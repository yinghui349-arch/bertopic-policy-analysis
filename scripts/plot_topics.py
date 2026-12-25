"""Render static figures from one frozen BERTopic snapshot."""

import argparse
from collections import Counter, defaultdict
from contextlib import nullcontext
import csv
import hashlib
from importlib.metadata import version
import io
import json
import math
import os
from pathlib import Path
from platform import python_version
import re
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, Normalize, to_rgb
from matplotlib.font_manager import FontProperties, fontManager
from matplotlib.patches import Rectangle
from matplotlib.ticker import MaxNLocator, PercentFormatter
from matplotlib.transforms import Bbox
import numpy as np
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform

from figure_delivery import write_delivery


FIGURE_NAMES = {
    "keywords": "01_关键词极坐标",
    "map": "02_主题聚类散点",
    "prevalence": "03_主题占比",
    "similarity": "04_主题相似度",
    "trend": "05_年度趋势",
    "group": "06_分组主题差异",
    "concentration": "07_主题来源集中度",
}
QUESTION_VIEWS = {
    "overview": ("prevalence", "keywords", "map"),
    "structure": ("map", "similarity"),
    "time": ("trend",),
    "group": ("group",),
    "audit": ("concentration", "prevalence", "map"),
    "atlas": tuple(FIGURE_NAMES),
}
FONT_PATHS = (
    Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc",
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/System/Library/Fonts/PingFang.ttc"),
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def csv_rows(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))


def unique(rows, field):
    result = {row[field]: row for row in rows}
    if len(result) != len(rows) or "" in result:
        raise ValueError(f"Duplicate or empty {field}")
    return result


def emit(out, name, fig, rows):
    fig.savefig(out / f"{name}.svg", metadata={"Date": None})
    fig.savefig(out / f"{name}.png", dpi=300)
    with (out / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as dest:
        writer = csv.DictWriter(dest, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    plt.close(fig)


def badge(ax, x, y, label, mark, tint, **kwargs):
    return ax.text(
        x, y, label, va="center", ha="center",
        bbox={"boxstyle": "round,pad=0.34", "fc": tint, "ec": mark, "lw": 0.65},
        **kwargs,
    )


def luminance(color):
    srgb = np.array(to_rgb(color))
    linear = np.where(srgb <= .04045, srgb / 12.92, ((srgb + .055) / 1.055) ** 2.4)
    return float(linear @ [0.2126, 0.7152, 0.0722])


def contrast_ink(background, ink):
    face, dark = luminance(background), luminance(ink)
    dark_contrast = (max(face, dark) + .05) / (min(face, dark) + .05)
    white_contrast = 1.05 / (face + .05)
    if dark_contrast >= 4.5:
        return ink
    return "white" if white_contrast >= 4.5 else "black"


def topic_label(topic):
    return f"{topic['topic_id']}  {topic['label']}"


def wrap_label(label, width=6):
    return "\n".join(label[i:i + width] for i in range(0, len(label), width))


def keywords(out, catalog, vectors, featured, marks, tints, palette, depth):
    rows = []
    for topic in featured:
        terms = vectors[topic]["term_weights"][:depth]
        if not terms or any(not term or not math.isfinite(score) or score < 0 for term, score in terms):
            raise ValueError(f"Missing or invalid term weights for topic {topic}")
        for rank, (term, score) in enumerate(terms, 1):
            rows.append(dict(topic_id=topic, topic_uid=catalog[topic]["topic_uid"],
                             label=catalog[topic]["label"], rank=rank, term=term, ctfidf=score))
    max_score = max(row["ctfidf"] for row in rows)
    if not max_score:
        raise ValueError("All displayed keyword weights are zero")
    ticks = MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]).tick_values(0, max_score)
    limit = ticks[-1]
    cols = min(4, len(featured))
    grid_rows = math.ceil(len(featured) / cols)
    fig, axes = plt.subplots(grid_rows, cols, figsize=(13.8, 3.6 * grid_rows + .22),
                             subplot_kw={"projection": "polar"}, squeeze=False)
    fig.subplots_adjust(left=.06, right=.94, top=.86, bottom=.115, wspace=.40, hspace=.62)
    for index, (ax, topic) in enumerate(zip(axes.flat, featured)):
        terms = [row for row in rows if row["topic_id"] == topic]
        theta = np.linspace(0, 2 * np.pi, len(terms), endpoint=False)
        ax.set_theta_zero_location("N")
        ax.set_theta_direction(-1)
        ax.set_ylim(0, np.sqrt(limit))
        ax.set_axisbelow(True)
        ax.xaxis.grid(False)
        ax.yaxis.grid(True, color=palette["grid"], linewidth=.7)
        ax.spines["polar"].set_color(palette["grid"])
        base, tint = np.array(to_rgb(marks[topic])), np.array(to_rgb(tints[topic]))
        sector_colors = [base * (1 - level) + tint * level for level in np.linspace(0, .32, len(terms))]
        ax.bar(theta, np.sqrt([row["ctfidf"] for row in terms]),
               width=.76 * (2 * np.pi / len(theta)), color=sector_colors,
               edgecolor="white", linewidth=.7)
        ax.set_xticks(theta, [wrap_label(row["term"]) for row in terms], fontsize=10)
        ax.tick_params(axis="x", pad=7)
        ax.set_yticks(np.sqrt(ticks[1:-1]), [f"{value:.3g}" for value in ticks[1:-1]],
                      color=palette["muted"], fontsize=7.5)
        if index % cols:
            ax.tick_params(axis="y", labelleft=False, labelright=False)
        ax.set_rlabel_position(23)
        badge(ax, .50, 1.28, topic_label(catalog[topic]), marks[topic], tints[topic],
              transform=ax.transAxes, fontsize=10.6)
    for ax in list(axes.flat)[len(featured):]:
        ax.set_visible(False)
    fig.text(.5, .032, "扇区面积表示 c-TF-IDF 权重 · 各面板共用刻度 · 关键词从正上方起按权重顺时针排列",
             ha="center", color=palette["muted"], fontsize=10)
    emit(out, "01_关键词极坐标", fig, rows)
    return {"topics": featured, "keyword_depth": depth, "radial_limit_in_weight_units": float(limit),
            "radius_transform": "square_root_of_c_tf_idf"}


def map_labels(ax, xy, catalog, featured, marks, tints, assignments):
    fig = ax.figure
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    screen = ax.transData.transform(xy)
    by_topic = defaultdict(list)
    for index, row in enumerate(assignments):
        if row["in_main_panel"]:
            by_topic[row["topic_id"]].append(index)
    frame = Bbox.from_extents(ax.bbox.x0 + 7, ax.bbox.y0 + 7, ax.bbox.x1 - 7, ax.bbox.y1 - 7)
    used = []
    for topic in featured:
        points = xy[by_topic[topic]]
        median = np.median(points, axis=0)
        anchor = points[np.argmin(np.sum((points - median) ** 2, axis=1))]
        center = ax.transData.transform(anchor)
        label = topic_label(catalog[topic])
        measure = ax.text(0, 0, label, fontsize=9.3)
        size = measure.get_window_extent(renderer).size + [16, 12]
        measure.remove()
        options = []
        for angle in np.arange(0, 2 * np.pi, np.pi / 8):
            direction = np.array([np.cos(angle), np.sin(angle)])
            edge = 1 / np.max(np.abs(direction) / (size * .5))
            for step in (16, 28, 44, 65, 90, 118, 155, 200, 260):
                position = center + direction * (step + edge)
                box = Bbox.from_bounds(*(position - size / 2), *size)
                if not (frame.contains(box.x0, box.y0) and frame.contains(box.x1, box.y1)):
                    continue
                if any(box.padded(5).overlaps(other) for other in used):
                    continue
                points_under = np.count_nonzero(np.all((screen >= box.min) & (screen <= box.max), axis=1))
                options.append((step + 1.1 * points_under, position, box))
        if not options:
            raise ValueError(f"Could not place map label for topic {topic}; use fewer highlighted topics")
        _, position, box = min(options, key=lambda option: option[0])
        used.append(box)
        ax.annotate(label, anchor, ax.transData.inverted().transform(position),
                    fontsize=9.3, ha="center", va="center", zorder=10,
                    bbox={"boxstyle": "round,pad=0.34", "fc": tints[topic], "ec": marks[topic], "lw": .75},
                    arrowprops={"arrowstyle": "-", "color": marks[topic], "lw": .65,
                                "shrinkA": 1, "shrinkB": 2})


def document_map(out, assignments, coordinates, catalog, featured, marks, tints, palette, unit_label):
    if set(coordinates) != {row["unit_id"] for row in assignments}:
        raise ValueError("Coordinate IDs must match the frozen assignments exactly")
    rows = []
    for row in assignments:
        topic = row["topic_id"]
        coord = coordinates[row["unit_id"]]
        rows.append(dict(unit_id=row["unit_id"], topic_id=topic, topic_uid=row["topic_uid"],
                         label=catalog[topic]["label"], x=float(coord["x"]), y=float(coord["y"]),
                         display_class="highlight" if topic in featured else
                         "outlier" if topic == "-1" else "other"))
    xy = np.array([(row["x"], row["y"]) for row in rows])
    if not np.isfinite(xy).all() or not np.all(np.ptp(xy, axis=0) > 0):
        raise ValueError("Map requires finite coordinates with variation on both axes")
    full_span = np.ptp(xy, axis=0)
    focus_quantiles = [.015, .985]
    compact_min, compact_max = np.quantile(xy, focus_quantiles, axis=0)
    compact_span = compact_max - compact_min
    min_focus, max_focus = compact_min - .055 * compact_span, compact_max + .055 * compact_span
    in_focus = np.all((xy >= min_focus) & (xy <= max_focus), axis=1)
    focus_count = int(sum(in_focus))
    visible = Counter(row["topic_id"] for row, shown in zip(rows, in_focus) if shown)
    use_overview = bool(len(xy) >= 150 and np.all(compact_span > 0) and focus_count < len(xy)
                        and np.any((max_focus - min_focus) < .82 * full_span)
                        and all(visible[topic] for topic in featured))
    for i, row in enumerate(rows):
        row["in_main_panel"] = bool(in_focus[i]) if use_overview else True
    shown_span=(max_focus-min_focus) if use_overview else full_span*np.array([1.17,1.19])
    ratio=float(shown_span[0]/shown_span[1])
    main_width=float(np.clip(6.16*ratio,3.2,10.0))
    figure_width=main_width+(3.25 if use_overview else 1.25)
    fig, ax = plt.subplots(figsize=(figure_width,8.0))
    ax.set_position([.8/figure_width,.16,main_width/figure_width,.77])
    ax.set_facecolor(palette.get("plot_surface", "#FCFCFE"))
    ax.margins(x=.085, y=.095)
    ax.set_aspect("equal", adjustable="box")
    ax.grid(color=palette.get("soft_grid", "#EBEDF1"), linewidth=.6, zorder=0)
    groups = np.array([row["display_class"] for row in rows])
    group_styles = (
        ("other", palette["other_topic"], 10, "其他主题", .38, "o"),
        ("outlier", palette["outlier"], 11, f"未归类{unit_label}（−1）", .49, "x"),
    )
    for mode, color, size, label, alpha, marker in group_styles:
        selected = xy[groups == mode]
        if len(selected):
            ax.scatter(*selected.T, c=color, s=size, alpha=alpha, linewidths=.5,
                       marker=marker, label=f"{label}  {len(selected):,}", zorder=2)
    ids = np.array([row["topic_id"] for row in rows])
    for topic in featured:
        ax.scatter(*xy[ids == topic].T, c=marks[topic], s=21, alpha=.74,
                   edgecolors="white", linewidths=.35, zorder=3)
    if use_overview:
        ax.set_xlim(min_focus[0], max_focus[0])
        ax.set_ylim(min_focus[1], max_focus[1])
        overview = fig.add_axes([(.8+main_width+.35)/figure_width,.58,1.95/figure_width,.29])
        overview.set_facecolor(palette.get("plot_surface", "#FCFCFE"))
        overview.set_title("全域投影", fontsize=10.5, pad=7)
        overview.set_aspect("equal", adjustable="box")
        overview.set(xticks=[], yticks=[])
        for spine in overview.spines.values():
            spine.set_color(palette["grid"])
        for mode, color, _, _, alpha, marker in group_styles:
            overview.scatter(*xy[groups == mode].T, c=color, s=2, alpha=alpha, marker=marker, linewidths=.25)
        for topic in featured:
            overview.scatter(*xy[ids == topic].T, c=marks[topic], s=2, alpha=.70, linewidths=0)
        overview.add_patch(Rectangle(min_focus, *(max_focus - min_focus), fill=False,
                                     lw=.8, edgecolor=palette["ink"], zorder=8))
        overview.set_xlabel(f"方框内为主图范围\n{focus_count:,} / {len(rows):,} 个{unit_label}",
                            fontsize=9, labelpad=8, color=palette["muted"])
    ax.set_xlabel("二维投影 1", labelpad=8)
    ax.set_ylabel("二维投影 2", labelpad=8)
    for spine in ax.spines.values():
        spine.set_color(palette["grid"])
    if ax.get_legend_handles_labels()[0]:
        ax.legend(loc="upper center", bbox_to_anchor=(.5, -.14), ncol=2,
                  frameon=False, markerscale=1.5)
    map_labels(ax, xy, catalog, featured, marks, tints, rows)
    emit(out, "02_主题聚类散点", fig, rows)
    return {"points": len(rows), "highlighted": featured, "highlighted_points": int(sum(groups == "highlight")),
            "figure_inches":[figure_width,8.0],"display_extent_aspect_ratio":ratio,
            "main_panel_points": focus_count if use_overview else len(rows),
            "main_panel_bounds": [min_focus.tolist(), max_focus.tolist()] if use_overview else None,
            "main_panel_quantiles_before_padding": focus_quantiles if use_overview else None}


def prevalence(out, catalog, counts, marks, palette, unit_label):
    topics = sorted(catalog, key=lambda topic: (topic != "-1", -counts[topic], topic))
    total = sum(counts.values())
    rows = [dict(topic_id=topic, topic_uid=catalog[topic]["topic_uid"],
                 label=catalog[topic]["label"], status=catalog[topic]["artifact_status"],
                 units=counts[topic], total_units=total, share=counts[topic] / total)
            for topic in topics]
    count = 2 if len(rows) > 16 else 1
    block = math.ceil(len(rows) / count)
    fig, axes = plt.subplots(1, count, figsize=(14 if count == 2 else 9.0, max(4.2, block * .32 + 1.45)),
                             squeeze=False)
    fig.subplots_adjust(left=.18 if count == 2 else .27, right=.92, wspace=.85,
                        bottom=.13, top=.91)
    xmax = max(row["share"] for row in rows) * 1.08
    for i, ax in enumerate(axes[0]):
        subset = rows[i * block:(i + 1) * block]
        y = np.arange(len(subset))
        colors = [marks.get(row["topic_id"], palette["other_topic"]) for row in subset]
        bars = ax.barh(y, [row["share"] for row in subset], color=colors, height=.60)
        for bar, row in zip(bars, subset):
            if row["status"] == "artifact":
                bar.set(hatch="////", edgecolor=palette.get("artifact_edge", "#526579"), linewidth=.4)
            ax.text(1.02, bar.get_y() + .30, f"{row['units']:,}  ·  {row['share']:.1%}",
                    transform=ax.get_yaxis_transform(), va="center", fontsize=8.3, clip_on=False)
        ax.set_yticks(y, [topic_label(row) for row in subset], fontsize=8.6)
        ax.invert_yaxis()
        ax.set_xlim(0, xmax)
        ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.xaxis.set_major_locator(MaxNLocator(5))
        ax.tick_params(axis="y", length=0)
        ax.grid(axis="x", color=palette["grid"], linewidth=.7)
        ax.set_axisbelow(True)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color(palette["grid"])
    fig.text(.50, .035, f"全部 {total:,} 个{unit_label} · 条形右列为单元数和份额 · 斜线标记非实质性簇",
             ha="center", fontsize=9, color=palette["muted"])
    emit(out, "03_主题占比", fig, rows)
    return {"total_units": total, "topics": len(rows)}


def similarity(out, catalog, vectors, palette):
    topics = [topic for topic in catalog if topic != "-1"]
    if len(topics) < 2:
        raise ValueError("Similarity requires at least two non-outlier topics")
    embeddings = np.array([vectors[topic]["embedding"] for topic in topics], dtype=float)
    norms = np.linalg.norm(embeddings, axis=1)
    if not np.isfinite(embeddings).all() or not np.all(norms > 0):
        raise ValueError("Non-outlier topic embeddings must be finite and nonzero")
    normalized = embeddings / norms[:, None]
    cosines = np.clip(normalized @ normalized.T, -1, 1)
    np.fill_diagonal(cosines, 1)
    order = leaves_list(linkage(squareform(1 - cosines, checks=False), method="average", optimal_ordering=True))
    topics = [topics[index] for index in order]
    cosines = cosines[np.ix_(order, order)]
    masked = np.ma.array(cosines, mask=np.eye(len(topics), dtype=bool))
    rows = [dict(row_position=i + 1, col_position=j + 1, row_topic=a, col_topic=b,
                 row_uid=catalog[a]["topic_uid"], col_uid=catalog[b]["topic_uid"],
                 cosine=cosines[i, j], shown=i != j)
            for i, a in enumerate(topics) for j, b in enumerate(topics)]
    scale = LinearSegmentedColormap.from_list("cool_to_warm_ordered", palette["ordered_scale"])
    scale.set_bad(palette.get("missing", "#F0EFF3"))
    low = max(-1, math.floor(float(masked.min()) * 10) / 10)
    if low == 1:
        low = .9
    fig, ax = plt.subplots(figsize=(11.4, max(6.2, .255 * len(topics) + 1.7)))
    fig.subplots_adjust(left=.24, right=.90, bottom=.10, top=.96)
    shown = ax.imshow(masked, cmap=scale, vmin=low, vmax=1, interpolation="none")
    ax.set_xticks(range(len(topics)), topics, rotation=90, fontsize=8)
    ax.set_yticks(range(len(topics)), [topic_label(catalog[topic]) for topic in topics], fontsize=8.6)
    ax.tick_params(length=0)
    ax.spines[:].set_visible(False)
    bar = fig.colorbar(shown, ax=ax, fraction=.035, pad=.035)
    bar.set_label("余弦相似度", labelpad=8)
    bar.outline.set_visible(False)
    emit(out, "04_主题相似度", fig, rows)
    return {"topics": topics, "color_range": [low, 1], "diagonal_shown": False}


def document_weights(assignments, weight_field):
    by_doc = defaultdict(Counter)
    for row in assignments:
        weight = 1 if weight_field == "unit-count" else float(row[weight_field])
        if not math.isfinite(weight) or weight < 0:
            raise ValueError("Document weights must be finite and nonnegative")
        by_doc[row["parent_doc_id"]][row["topic_id"]] += weight
    normalized = {}
    for doc, values in by_doc.items():
        total = sum(values.values())
        if total <= 0:
            raise ValueError(f"Document has no positive weight: {doc}")
        normalized[doc] = {topic: value / total for topic, value in values.items()}
    return normalized


def trend(out, weights, inventory, catalog, topics, marks, tints, palette):
    yearly = defaultdict(list)
    for doc, values in weights.items():
        yearly[int(inventory[doc]["year"])].append(values)
    years = np.arange(min(yearly), max(yearly) + 1)
    rows = [dict(topic_id=topic, topic_uid=catalog[topic]["topic_uid"], label=catalog[topic]["label"],
                 year=int(year), documents=len(yearly[year]),
                 share=sum(values.get(topic, 0) for values in yearly[year]) / len(yearly[year])
                 if yearly[year] else None)
            for topic in topics for year in years]
    cols = min(2, len(topics))
    height = math.ceil(len(topics) / cols)
    fig, axes = plt.subplots(height, cols, figsize=(12, height * 2.4 + 1.2),
                             sharey=True, squeeze=False)
    fig.subplots_adjust(left=.10, right=.97, top=.91, bottom=.15, hspace=.67, wspace=.22)
    peak = max(row["share"] for row in rows if row["share"] is not None)
    ylim = max(.05, min(1.04, peak * 1.10))
    for index, (ax, topic) in enumerate(zip(axes.flat, topics)):
        values = np.array([row["share"] for row in rows if row["topic_id"] == topic], dtype=float)
        ax.fill_between(years, values, color=tints[topic], alpha=.9)
        ax.plot(years, values, color=marks[topic], lw=1.65, marker="o",
                markersize=4.0, markeredgecolor="white", markeredgewidth=.45)
        ax.set_xlim(years[0] - .45, years[-1] + .45)
        ax.set_ylim(0, ylim)
        step = max(1, math.ceil(len(years) / 15))
        ticks = list(years[::step])
        if ticks[-1] != years[-1]:
            ticks.append(years[-1])
        bottom = index + cols >= len(topics)
        ax.set_xticks(ticks, [f"{year}\n{len(yearly[year])}" if bottom else "" for year in ticks], fontsize=7.8)
        ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.yaxis.set_major_locator(MaxNLocator(4))
        ax.tick_params(axis="both", length=0)
        ax.grid(axis="y", color=palette["grid"], linewidth=.6)
        ax.set_axisbelow(True)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color(palette["grid"])
        badge(ax, .5, 1.15, topic_label(catalog[topic]), marks[topic], tints[topic],
              transform=ax.transAxes, fontsize=10)
    for ax in list(axes.flat)[len(topics):]:
        ax.set_visible(False)
    fig.supylabel("文档等权主题份额", x=.025, fontsize=10)
    fig.text(.5, .046, "横轴第二行是该年纳入的文档数 · 无文档的年份留空 · 各面板共用百分比刻度",
             ha="center", fontsize=9.5, color=palette["muted"])
    emit(out, "05_年度趋势", fig, rows)
    return {"topics": topics, "documents": len(weights), "year_range": [int(years[0]), int(years[-1])]}


def group_difference(out, weights, inventory, catalog, topics, group_field, palette):
    by_group = defaultdict(list)
    for doc, values in weights.items():
        by_group[inventory[doc][group_field].strip()].append(values)
    groups = sorted(by_group, key=lambda key: (-len(by_group[key]), key))
    if len(groups) > 20:
        raise ValueError("Group figure supports up to 20 registered groups; supply a reviewed grouping field")
    baseline = {key: sum(values.get(key, 0) for values in weights.values()) / len(weights) for key in topics}
    rows = []
    for group in groups:
        docs = by_group[group]
        for topic in topics:
            share = sum(values.get(topic, 0) for values in docs) / len(docs)
            rows.append(dict(group=group, documents=len(docs), topic_id=topic, topic_uid=catalog[topic]["topic_uid"],
                             label=catalog[topic]["label"], share=share, pooled_share=baseline[topic],
                             difference_pp=100 * (share - baseline[topic])))
    values = np.array([row["difference_pp"] for row in rows]).reshape(len(groups), len(topics))
    bound = max(1.0, float(np.max(np.abs(values))))
    fig, ax = plt.subplots(figsize=(max(9.5, len(topics) * 1.35 + 2.2), max(4.5, len(groups) * .46 + 2)))
    fig.subplots_adjust(left=.23, right=.91, bottom=.23, top=.93)
    scale = LinearSegmentedColormap.from_list("cool_to_warm_difference", palette["diverging_scale"])
    norm = Normalize(-bound, bound)
    heatmap = ax.imshow(values, cmap=scale, norm=norm, aspect="auto")
    ax.set_yticks(range(len(groups)), [f"{key}  (n={len(by_group[key])})" for key in groups])
    ax.set_xticks(range(len(topics)), [wrap_label(topic_label(catalog[key]), 10) for key in topics], fontsize=9)
    ax.tick_params(length=0)
    ax.spines[:].set_visible(False)
    for (row, col), value in np.ndenumerate(values):
        ax.text(col, row, f"{value:+.1f}" if abs(value) >= .05 else "0.0",
                ha="center", va="center", fontsize=8.7,
                color=contrast_ink(scale(norm(value))[:3], palette["ink"]))
    fig.colorbar(heatmap, ax=ax, fraction=.040, pad=.035, label="与总体份额之差（百分点）")
    emit(out, FIGURE_NAMES["group"], fig, rows)
    return {"group_field": group_field, "topics": topics, "group_count": len(groups),
            "baseline": "equal-document pooled mean", "symmetric_range_pp": [-bound, bound]}


def concentration(out, assignments, catalog, marks, palette):
    supports = defaultdict(Counter)
    for row in assignments:
        supports[row["topic_id"]][row["parent_doc_id"]] += 1
    rows = []
    for key, support in supports.items():
        doc, count = sorted(support.items(), key=lambda item: (-item[1], item[0]))[0]
        total = support.total()
        rows.append(dict(topic_id=key, topic_uid=catalog[key]["topic_uid"], label=catalog[key]["label"],
                         status=catalog[key]["artifact_status"], documents=len(support), units=total,
                         largest_parent_id=doc, largest_parent_units=count, largest_parent_share=count / total))
    fig, ax = plt.subplots(figsize=(9.5, 5.8))
    fig.subplots_adjust(left=.12, right=.94, top=.94, bottom=.21)
    styles = {"artifact": ("s", "非实质性"), "outlier": ("x", "未归类"), "other": ("o", "其余主题")}
    used = set()
    labels = {row["topic_id"] for row in sorted(rows, key=lambda r: -r["largest_parent_share"])[:4]} | {"-1"}
    for row in rows:
        key = row["topic_id"]
        mode = "outlier" if key == "-1" else "artifact" if row["status"] == "artifact" else "other"
        marker, legend = styles[mode]
        x, y = row["documents"], row["largest_parent_share"]
        mark = marks.get(key, palette["other_topic"])
        ax.scatter(x, y, marker=marker, color=mark, s=44, label=legend if mode not in used else None,
                   zorder=3, alpha=.85)
        used.add(mode)
        if key in labels:
            ax.annotate(key, (x, y), xytext=(5, 4), textcoords="offset points", fontsize=8.5, color=mark)
    ax.set_ylim(-.025, 1.10)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_xlabel("支持该主题的父文档数")
    ax.set_ylabel("最大单一父文档的单元份额")
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.grid(color=palette["grid"], lw=.7)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(.5, -.16), frameon=False, ncol=3)
    emit(out, FIGURE_NAMES["concentration"], fig, rows)
    return {"topics": len(rows), "unit": "assignments", "concentration_key": "parent_doc_id"}


def args_for_run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--candidate", help="Required when the bundle has no selection record")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--figures", nargs="+", choices=FIGURE_NAMES)
    parser.add_argument("--question", default="overview", choices=QUESTION_VIEWS)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--notebooks", action="store_true")
    parser.add_argument("--provisional", action="store_true",
                        help="Show explicitly uncertain candidate clusters without certifying semantic labels")
    parser.add_argument("--tier")
    parser.add_argument("--group-field", help="Registered single-membership field from document-inventory.csv")
    parser.add_argument("--weight-field", default="valid_chars", help="Nonoverlapping unit weight or unit-count")
    parser.add_argument("--unit-label", default="分析单元", help="Label used for the original unit of analysis")
    parser.add_argument("--coordinates", type=Path, help="Frozen CSV with unit_id,x,y or unit_id,umap_1,umap_2")
    parser.add_argument("--projection-meta", type=Path, help="Projection JSON with source_candidate and parameters")
    parser.add_argument("--highlight", help="One to eight substantive topic IDs, comma separated")
    parser.add_argument("--trend-topic", help="One to six topic IDs, comma separated")
    parser.add_argument("--keyword-depth", type=int, choices=range(3, 11), default=8)
    parser.add_argument("--font", type=Path)
    parser.add_argument("--palette", type=Path,
                        default=Path(__file__).resolve().parents[1] / "assets/paper-palette.json")
    args = parser.parse_args()
    if not args.plan_only and args.out is None:
        parser.error("provide --out or use --plan-only")
    if bool(args.coordinates) != bool(args.projection_meta):
        parser.error("provide --coordinates and --projection-meta together")
    return args


def setup_plotting(font_path, palette):
    font = font_path or next((path for path in FONT_PATHS if path.exists()), None)
    if font is None:
        raise ValueError("Specify a CJK font file with --font")
    fontManager.addfont(font)
    family = FontProperties(fname=font).get_name()
    plt.rcParams.update({"font.family": [family, "sans-serif"], "svg.fonttype": "none",
                         "svg.hashsalt": "bertopic-figure-studio", "axes.unicode_minus": False,
                         "text.color": palette["ink"], "axes.labelcolor": palette["ink"],
                         "xtick.color": palette["muted"], "ytick.color": palette["ink"],
                         "figure.facecolor": "white", "savefig.facecolor": "white"})
    return family


def topic_selection(raw, default, catalog, limit):
    topics = [key.strip() for key in raw.split(",")] if raw else default
    if not (1 <= len(topics) <= limit and len(set(topics)) == len(topics) and set(topics) <= set(catalog)):
        raise ValueError(f"Expected one to {limit} distinct catalog topic IDs")
    return topics


def render(args, archive):
    input_hashes = {}
    members = set(archive.namelist()) if archive else None

    def exists(name):
        return name in members if archive else (args.bundle / name).is_file()

    def source(name):
        data = archive.read(name) if archive else (args.bundle / name).read_bytes()
        input_hashes[name] = digest(data)
        return data

    def external(path, role):
        data = path.read_bytes()
        input_hashes[role] = digest(data)
        return data

    def optional_json(name):
        return json.loads(source(name)) if exists(name) else {}

    selection = optional_json("selected-model.json")
    trace = optional_json("tuning-trace.json")
    contract = optional_json("study-contract.json")
    declared = {candidate for candidate in (selection.get("candidate_id"), trace.get("current_champion_id")) if candidate}
    if len(declared) > 1 or (args.candidate and declared and args.candidate not in declared):
        raise ValueError("Candidate disagrees with the frozen selection records")
    args.candidate = args.candidate or next(iter(declared), None)
    if not args.candidate or not re.fullmatch(r"[a-zA-Z0-9_.-]+", args.candidate) or args.candidate in {".", ".."}:
        raise ValueError("Provide a valid --candidate when the bundle has no selection record")
    assurance = selection.get("assurance_level") or contract.get("assurance_level") or trace.get("assurance_level")
    route = contract.get("route")
    prefix = f"candidates/{args.candidate}"
    catalog_rows = csv_rows(source("topic-catalog.csv"))
    representation = selection.get("representation_snapshot_id")
    declared_representations = {row["representation_snapshot_id"] for row in catalog_rows
                                if row.get("representation_snapshot_id")}
    if representation and declared_representations and declared_representations != {representation}:
        raise ValueError("Topic catalog disagrees with the selected representation snapshot")
    for row in catalog_rows:
        row.setdefault("topic_id", row.get("local_topic_id"))
        row.setdefault("span_count", row.get("size"))
        row.setdefault("artifact_status", "substantive" if row.get("status") == "active" else "uncertain")
        if row["topic_id"] in (None, "") or row["span_count"] in (None, ""):
            raise ValueError("Catalog rows need local topic IDs and observed assignment counts")
    catalog = unique(catalog_rows, "topic_id")
    assignment_path = f"{prefix}/assignments.csv" if exists(f"{prefix}/assignments.csv") else "assignments.csv"
    assignments = list(unique(csv_rows(source(assignment_path)), "unit_id").values())
    for row in assignments:
        row.setdefault("topic_id", row.get("local_topic_id"))
        row.setdefault("parent_doc_id", row.get("parent_document_id") or "")
    counts = Counter(row["topic_id"] for row in assignments)
    if "-1" in counts and "-1" not in catalog:
        outlier_uids = {row["topic_uid"] for row in assignments if row["topic_id"] == "-1"}
        if len(outlier_uids) != 1:
            raise ValueError("Outlier rows must share a single topic UID")
        catalog["-1"] = dict(topic_id="-1", topic_uid=outlier_uids.pop(), label=f"未归类{args.unit_label}",
                             span_count=counts["-1"], artifact_status="uncertain")
    if (not assignments or set(counts) != set(catalog)
            or any(row["topic_uid"] != catalog[row["topic_id"]]["topic_uid"] for row in assignments)
            or any(counts[key] != int(topic["span_count"]) for key, topic in catalog.items())):
        raise ValueError("Catalog and assignments disagree on topic IDs, UIDs or segment counts")
    unique(list(catalog.values()), "topic_uid")
    inventory = (unique(csv_rows(source("document-inventory.csv")), "doc")
                 if exists("document-inventory.csv") else {})
    assigned_docs = {row["parent_doc_id"] for row in assignments}
    has_parents = "" not in assigned_docs
    linked_inventory = has_parents and assigned_docs <= set(inventory)
    if args.tier and (not linked_inventory or any(inventory[doc].get("tier") != args.tier for doc in assigned_docs)):
        raise ValueError(f"Assignments include unverified documents or documents outside tier {args.tier}")
    provisional = getattr(args,"provisional",False)
    substantive = sorted((key for key, row in catalog.items()
                          if key != "-1" and (row["artifact_status"] == "substantive"
                          or provisional and row["artifact_status"] == "uncertain")),
                         key=lambda key: (-counts[key], key))
    confirmed=[key for key in substantive if catalog[key]['artifact_status']=='substantive']
    default_featured=(confirmed or substantive)[:8]
    featured = topic_selection(args.highlight, default_featured, catalog, 8) if args.highlight else default_featured
    if any(topic not in substantive for topic in featured):
        raise ValueError("Highlights need reviewed substantive labels, or explicit --provisional uncertain candidates")
    candidates = featured[:5] or sorted((key for key in catalog if key != "-1"), key=lambda key: -counts[key])[:5]
    default_trend = candidates + (["-1"] if "-1" in catalog else [])
    trend_topics = topic_selection(args.trend_topic, default_trend, catalog, 6)
    vector_path = f"{prefix}/topics.json" if exists(f"{prefix}/topics.json") else "topics.json"
    vectors = unique(optional_json(vector_path).get("topics", []), "topic_id")
    if vectors and (set(catalog) - {"-1"} != set(vectors) - {"-1"} or any(
        vectors[key].get("topic_uid", catalog[key]["topic_uid"]) != catalog[key]["topic_uid"]
        for key in vectors.keys() & catalog.keys()
    )):
        raise ValueError("Topic export and catalog disagree")
    dates = [inventory[doc].get("year", "") for doc in assigned_docs] if linked_inventory else []
    groups = {inventory[doc].get(args.group_field, "").strip() for doc in assigned_docs} if linked_inventory else set()
    complete_weights = args.weight_field == "unit-count" or all(row.get(args.weight_field) for row in assignments)
    embedded_projection = exists("display_projection.csv") and exists("display_projection.json")
    ready = {
        "keywords": (bool(featured) and all(vectors.get(key, {}).get("term_weights") for key in featured),
                     "需要重点主题的已排序 c-TF-IDF 权重"),
        "map": (bool(args.coordinates or embedded_projection), "需要同一候选的冻结坐标及投影来源"),
        "prevalence": (True, ""),
        "similarity": (len(set(catalog) - {"-1"}) >= 2 and all(
            vectors.get(key, {}).get("embedding") for key in catalog if key != "-1"
        ), "需要至少两个非离群主题和同一来源的主题向量"),
        "trend": (linked_inventory and complete_weights and len(set(dates)) > 1
                  and all(re.fullmatch(r"[1-9][0-9]{3}", year) for year in dates),
                  "需要可匹配父文档、明确权重和至少两个年份"),
        "group": (bool(args.group_field and linked_inventory and complete_weights and "" not in groups
                       and 2 <= len(groups) <= 20), "需要明确权重和完整登记的 2–20 组单归属字段"),
        "concentration": (has_parents, "需要可追溯的父文档 ID"),
    }
    requested = tuple(dict.fromkeys(args.figures or QUESTION_VIEWS[args.question]))
    plan = {"candidate": args.candidate, "assurance_level": assurance, "route": route,
            "provisional": provisional,"publication_ready":False if provisional else None,
            "question": args.question, "figures": [
                {"id": name, "ready": bool(ready[name][0]), "reason": "" if ready[name][0] else ready[name][1]}
                for name in requested
            ]}
    if args.plan_only:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return
    blocked = [item for item in plan["figures"] if not item["ready"]]
    if blocked and args.figures:
        raise ValueError("Requested figures lack inputs: " + "; ".join(
            f"{item['id']} {item['reason']}" for item in blocked))
    chosen = [item["id"] for item in plan["figures"] if item["ready"]]
    if not chosen:
        raise ValueError("No applicable figures: " + "; ".join(item["reason"] for item in blocked))
    palette = json.loads(external(args.palette, "palette"))
    font = setup_plotting(args.font, palette)
    colored = list(dict.fromkeys(featured + trend_topics))
    marks = {key: palette["topic_marks"][i % 8] for i, key in enumerate(colored)}
    tints = {key: palette["topic_tints"][i % 8] for i, key in enumerate(colored)}
    marks["-1"], tints["-1"] = palette["outlier"], palette.get("missing", "#EFEFF2")
    coords, projection, run = None, None, None
    if "map" in chosen:
        if args.coordinates:
            raw_projection = external(args.projection_meta, "projection_metadata")
            raw_coordinates = external(args.coordinates, "projection_coordinates")
        else:
            raw_projection = source("display_projection.json")
            raw_coordinates = source("display_projection.csv")
        projection = json.loads(raw_projection)
        run = json.loads(source(f"{prefix}/run.json" if exists(f"{prefix}/run.json") else "run.json"))
        if (projection["source_candidate"] != args.candidate or not projection["parameters"]
                or projection["embedding_sha256"] != run["embedding_cache"]["cache_sha256"]):
            raise ValueError("Projection provenance disagrees with the frozen candidate")
        coords = unique(csv_rows(raw_coordinates), "unit_id")
        for row in coords.values():
            if "x" not in row:
                row["x"], row["y"] = row["umap_1"], row["umap_2"]
    weights = (document_weights(assignments, args.weight_field)
               if {"trend", "group"} & set(chosen) else {})
    dest = args.out
    if dest.exists():
        raise ValueError("Choose a new output directory for a fresh render")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".figures-", dir=dest.parent) as stage:
        out = Path(stage) / "figures"
        out.mkdir()
        renders = {
            "keywords": lambda: keywords(out, catalog, vectors, featured, marks, tints, palette, args.keyword_depth),
            "map": lambda: document_map(out, assignments, coords, catalog, featured, marks, tints, palette, args.unit_label),
            "prevalence": lambda: prevalence(out, catalog, counts, marks, palette, args.unit_label),
            "similarity": lambda: similarity(out, catalog, vectors, palette),
            "trend": lambda: trend(out, weights, inventory, catalog, trend_topics, marks, tints, palette),
            "group": lambda: group_difference(out, weights, inventory, catalog, trend_topics, args.group_field, palette),
            "concentration": lambda: concentration(out, assignments, catalog, marks, palette),
        }
        parameters = {name: renders[name]() for name in chosen}
        runtime = {"python": python_version(), **{name: version(name) for name in ("matplotlib", "numpy", "scipy")}}
        manifest = {"candidate": args.candidate, "tier": args.tier, "font": font, "png_dpi": 300,
                    "runtime": runtime, "palette_id": palette.get("palette_id"),
                    "unit_label": args.unit_label, "weight_field": args.weight_field, "plan": plan,
                    "inputs_sha256": input_hashes, "projection": projection,
                    "topic_colors": {catalog[topic]["topic_uid"]: marks[topic] for topic in catalog if topic in marks},
                    "figures": parameters}
        write_delivery(out, args, FIGURE_NAMES, manifest, catalog, assignments, vectors, inventory,
                       featured, trend_topics, coords, run)
        manifest["outputs_sha256"] = {
            path.relative_to(out).as_posix(): digest(path.read_bytes())
            for path in sorted(out.rglob("*")) if path.is_file()
        }
        (out / "render-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                                  encoding="utf-8")
        shutil.move(out, dest)


def main():
    args = args_for_run()
    try:
        with (nullcontext() if args.bundle.is_dir() else ZipFile(args.bundle)) as archive:
            render(args, archive)
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(f"Plot generation failed: {error}") from error


if __name__ == "__main__":
    main()
