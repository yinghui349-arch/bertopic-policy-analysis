"""Read local sources as data. Preserve document boundaries and extraction issues."""
from __future__ import annotations

import csv
from datetime import date, datetime
import io
import json
import re
import stat
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


_TEXT = {"text", "content", "body", "full_text", "fulltext", "document", "正文",
         "文本", "原文", "内容", "全文", "政策文本", "政策正文", "政策内容", "文件正文"}
_YEAR = {"year", "date", "published", "publication_date", "publish_date",
         "年份", "年度", "日期", "年", "发文年份", "发文时间", "发文日期", "发布年份", "发布日期", "发布时间", "成文日期"}
_GROUP = {"group", "issuer", "agency", "department", "region",
          "分组", "组别", "发文机关", "发布部门", "发文部门", "部门", "地区", "区域"}
_BAD = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffd]")


def _norm(key):
    return str(key).strip().casefold().replace(" ", "_")


def _parse_year(value):
    if isinstance(value, (date, datetime)):
        return f"{value.year:04}"
    raw = str(value).strip()
    if re.fullmatch(r"[0-9]{4}年(?:[0-9]{1,2}月(?:[0-9]{1,2}日)?)?", raw):
        raw = raw.rstrip("日月年").replace("年", "-").replace("月", "-")
    match = re.fullmatch(r"([1-9][0-9]{3})(?:([-/.])([0-9]{1,2})(?:\2([0-9]{1,2}))?)?", raw)
    if not match:
        return ""
    try:
        date(int(match[1]), int(match[3] or 1), int(match[4] or 1))
    except ValueError:
        return ""
    return match[1]


def _decode(path, note):
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Legacy files are ambiguous, even when the decoder accepts every byte.
        value = data.decode("gb18030")
        note("按 GB18030 兼容解码，需核对字符与原件")
        return value


def _docx(path, note):
    with zipfile.ZipFile(path) as archive:
        data = archive.read("word/document.xml")
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("unexpected entity definition")
    root = ET.fromstring(data)
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body = root.find(w + "body")
    if body is None:
        raise ValueError("missing document body")
    if any(n.tag in {w+"drawing", w+"pict", w+"object", w+"altChunk", w+"txbxContent"} for n in body.iter()):
        note("含图像、嵌入对象或文本框，仅提取正文及表格文字，不含图像识别")
    if any(n.tag in {w+"footnoteReference", w+"endnoteReference"} for n in body.iter()):
        note("正文含注释引用，未提取脚注与尾注")
    if any(n.tag in {w+"ins", w+"del", w+"moveTo", w+"moveFrom"} for n in body.iter()):
        note("含修订标记，按接受修订后的正文提取，版本待核")

    def tokens(node):
        if node.tag in {w+"drawing", w+"pict", w+"object", w+"txbxContent", w+"del", w+"moveFrom"}:
            return
        if node.tag == w + "t":
            yield node.text or ""
        elif node.tag in {w+"br", w+"cr", w+"tab"}:
            yield "\t" if node.tag == w+"tab" else "\n"
        for child in node:
            yield from tokens(child)
        if node.tag in {w+"p", w+"tr"}:
            yield "\n"

    return "".join(tokens(body)).removesuffix("\n")


def _pdf(path, source, issue):
    from pypdf import PdfReader

    pages, spans, offset = [], [], 0
    with path.open("rb") as stream:
        pdf = PdfReader(stream)
        if pdf.is_encrypted:
            issue(source, "PDF 加密，未提取")
            return "", []
        for number, page in enumerate(pdf.pages, 1):
            try:
                text = page.extract_text() or ""
                if _BAD.search(text) or not any(c.isalpha() for c in text):
                    issue(f"{source}#page={number}", "缺少可用文字或疑似乱码，可能为空白页或扫描件")
                    text = ""
            except Exception as exc:
                issue(f"{source}#page={number}", f"页面提取失败（{type(exc).__name__}）")
                text = ""
            spans.append({"page": number, "start": offset, "end": offset + len(text)})
            pages.append(text)
            offset += len(text) + 1
    return "\n".join(pages), spans


def _no_duplicate_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate keys")
    return obj


def load_corpus(path: Path, text_column: str | None = None) -> tuple[list[dict], list[dict]]:
    """Return records and issues; source locators use one-based rows, zero-based offsets."""
    path = Path(path)
    documents, issues = [], []

    def issue(source, reason):
        issues.append({"source": source, "reason": reason})

    def emit(source, text, fields=None, **extras):
        if not isinstance(text, str) or not text.strip():
            issue(source, "正文为空或不是字符串")
            return
        if _BAD.search(text) or not any(c.isalnum() for c in text):
            issue(source, "正文含异常字符或无可识别文字，已排除")
            return
        doc = dict(source=source, text=text, year="", group="", **extras)
        if fields is None:
            # Only accept explicit, stand-alone header fields. A year mentioned in
            # body prose or a file name is not reliable publication metadata.
            fields = {}
            front = text.splitlines()[:12]
            conflicts = set()
            for line in front:
                if re.match(r"^\s*第[〇一二三四五六七八九十百千万零\d]+[章节条]", line):
                    break
                match = re.fullmatch(r"\s*(?:【([^】]+)】\s*|([^:：]{1,20})\s*[:：]\s*)(.{1,120}?)\s*", line)
                if not match:
                    continue
                name, value = _norm(match[1] or match[2]), match[3].strip()
                if name not in (_YEAR | _GROUP):
                    continue
                if name in fields and fields[name] != value:
                    conflicts.add(name)
                fields[name] = value
            for key in conflicts:
                fields.pop(key, None)
                issue(source, f"头部 {key} 多值冲突，未采用")
        for key, names in [("year", _YEAR), ("group", _GROUP)]:
            found = [(name, value) for name, value in (fields or {}).items()
                     if _norm(name) in names and value is not None and str(value).strip()]
            if not found:
                continue
            if len(found) > 1:
                issue(source, f"多个 {key} 来源字段，未自动合并口径")
                continue
            name, value = found[0]
            normalized = _parse_year(value) if key == "year" else (
                str(value).strip() if type(value) in (str, int) else "")
            if normalized and not _BAD.search(normalized):
                doc[key] = normalized
                doc[key + "_field"] = _norm(name)
            else:
                issue(source, f"{key} 格式无效，已留空")
        documents.append(doc)

    def record(source, row):
        if isinstance(row, str) and text_column is None:
            emit(source, row)
            return
        if not isinstance(row, dict):
            issue(source, "记录格式无法识别")
            return
        allowed = {_norm(text_column)} if text_column is not None else _TEXT
        cols = [k for k in row if _norm(k) in allowed]
        if len(cols) != 1:
            issue(source, "未找到唯一正文列，需指定 text_column")
            return
        field = cols[0]
        emit(source, row[field], {k: v for k, v in row.items() if k != field}, text_field=field)

    def table(source, rows):
        headers = [str(x or "").strip() for x in next(rows, ())]
        if not headers or len(set(map(_norm, headers))) != len(headers):
            issue(source, "无表头或列名重复")
            return
        last = 1
        for last, values in enumerate(rows, 2):
            where = f"{source}#row={last}"
            if len(values) != len(headers):
                issue(where, "记录列数与表头不一致")
            else:
                record(where, dict(zip(headers, values)))
        if last == 1:
            issue(source, "表中无数据行")

    def read_file(file, source):
        ext = file.suffix.lower()
        note = lambda reason: issue(source, reason)
        if ext == ".docx":
            emit(source, _docx(file, note))
        elif ext == ".pdf":
            raw, pages = _pdf(file, source, issue)
            if raw.strip():
                emit(source, raw, pages=pages)
            elif not pages:
                note("未提取到 PDF 页面文字")
        elif ext == ".xlsx":
            from openpyxl import load_workbook
            book = load_workbook(file, read_only=True, data_only=False, keep_links=False)
            try:
                for sheet in book.worksheets:
                    locator = f"{source}#sheet={sheet.title}"
                    if sheet.sheet_state != "visible":
                        issue(locator, "隐藏工作表，未自动纳入")
                        continue
                    # Never interpret a spreadsheet formula as source evidence.
                    rows = ([None if c.data_type in ("e", "f") else c.value for c in row]
                            for row in sheet.iter_rows())
                    table(locator, rows)
            finally:
                book.close()
        elif ext in {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".ndjson"}:
            value = _decode(file, note)
            if ext in {".txt", ".md"}:
                emit(source, value)
            elif ext in {".csv", ".tsv"}:
                previous = csv.field_size_limit()
                try:
                    # A whole long policy can exceed Python's default CSV field limit.
                    csv.field_size_limit(max(previous, len(value)))
                    table(source, csv.reader(io.StringIO(value, newline=""),
                                             delimiter="\t" if ext == ".tsv" else ",", strict=True))
                finally:
                    csv.field_size_limit(previous)
            elif ext == ".json":
                parsed = json.loads(value, object_pairs_hook=_no_duplicate_keys)
                if isinstance(parsed, dict) and len(parsed) == 1:
                    key = next(iter(parsed))
                    if key in {"data", "records", "documents"} and isinstance(parsed[key], list):
                        parsed = parsed[key]
                if isinstance(parsed, list):
                    for index, row in enumerate(parsed, 1):
                        record(f"{source}#item={index}", row)
                    if not parsed:
                        note("JSON 数组为空")
                else:
                    record(source, parsed)
            else:
                if not value.strip():
                    note("文件为空")
                for index, line in enumerate(value.split("\n"), 1):
                    if not line.strip():
                        continue
                    locator = f"{source}#line={index}"
                    try:
                        record(locator, json.loads(line, object_pairs_hook=_no_duplicate_keys))
                    except (ValueError, RecursionError):
                        issue(locator, "JSON 行格式错误或键名重复")
        else:
            note("未支持的文件格式，未纳入")

    def walk(item, source):
        try:
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                issue(source, "链接或重解析点，已跳过")
            elif stat.S_ISDIR(info.st_mode):
                for child in sorted(item.iterdir(), key=lambda p: p.name):
                    walk(child, child.relative_to(path).as_posix())
            elif stat.S_ISREG(info.st_mode):
                read_file(item, source)
            else:
                issue(source, "非普通文件，已跳过")
        except ImportError as exc:
            issue(source, f"缺少或无法加载可选依赖 {exc.name}")
        except UnicodeError:
            issue(source, "文字编码无法识别，未纳入")
        except Exception as exc:
            # Localize damaged files. Do not leak absolute paths or document contents.
            issue(source, f"读取未完成（{type(exc).__name__}），已成功读取的记录仍保留")

    walk(path, path.name or ".")
    if not documents and not issues:
        issue(".", "输入目录中没有文件")
    return documents, issues
