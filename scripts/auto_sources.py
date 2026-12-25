"""ZIP/folder ingestion, representation pairing, and explicit inventory metadata joins."""
from __future__ import annotations

from collections import defaultdict, Counter
import hashlib
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from auto_input import load_corpus, _parse_year, _TEXT, _norm

MAX_MEMBERS = 50000
MAX_BYTES = 2*1024**3
SUPPORTED = {'.txt','.md','.pdf','.docx','.csv','.tsv','.json','.jsonl','.ndjson','.xlsx'}


def identity(name):
    stem = Path(name).stem
    match = re.match(r'^([A-Za-z]{1,8}\d{2,8})[_ -]',stem)
    return match[1].upper() if match else re.sub(r'\s+','',stem).casefold()


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for data in iter(lambda:f.read(1048576),b''):
            h.update(data)
    return h.hexdigest()


def extract(archive, root):
    names={}
    with ZipFile(archive) as z:
        members=[m for m in z.infolist() if not m.is_dir()]
        if len(members)>MAX_MEMBERS or sum(m.file_size for m in members)>MAX_BYTES:
            raise ValueError('ZIP exceeds recorded local extraction resource limits')
        seen=set()
        for number,m in enumerate(members):
            p=PurePosixPath(m.filename)
            mode=m.external_attr>>16
            if (p.is_absolute() or '..' in p.parts or '\\' in m.filename or ':' in m.filename
                    or stat.S_ISLNK(mode) or any(part.rstrip(' .')!=part for part in p.parts)):
                raise ValueError('Unsafe ZIP member path or link')
            key=p.as_posix().casefold()
            if key in seen:
                raise ValueError('Duplicate ZIP member path')
            seen.add(key)
            # Original paths remain locators. Short flat staging names avoid Windows MAX_PATH.
            target=root/(f'{number:06d}'+p.suffix.lower())
            if not target.resolve().is_relative_to(root.resolve()):
                raise ValueError('ZIP member outside extraction directory')
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(m) as src,target.open('wb') as dst:
                shutil.copyfileobj(src,dst)
            names[target]=p.as_posix()
    return names


def inventory_sheet(path):
    from openpyxl import load_workbook
    aliases={
        'id':{'综合编号','政策编号','文件编号','document_id','policy_id','id'},
        'title':{'政策名称（规范）','政策名称','文件名称','title'},
        'year':{'年份','year','发文年份'},
        'date':{'成文日期','发文日期','发布日期','date'},
        'tier':{'分析层级','语料层级','tier'},
        'issuer':{'发文机关','issuer','agency'},
        'kind':{'文种','document_type'},
    }
    book=load_workbook(path,read_only=True,data_only=False,keep_links=False)
    result=[]
    try:
        for sheet in book:
            if sheet.sheet_state!='visible':
                continue
            header=None
            for number,cells in enumerate(sheet.iter_rows(),1):
                row=[None if c.data_type in {'f','e'} else c.value for c in cells]
                if header is None:
                    if number>20:
                        break
                    names=[str(v or '').strip() for v in row]
                    # A table with a genuine body column belongs to the standard input reader.
                    if any(_norm(v) in _TEXT for v in names):
                        return []
                    mapped={field:names.index(next(n for n in names if n in options))
                            for field,options in aliases.items() if any(n in options for n in names)}
                    if 'id' in mapped and ('title' in mapped or 'year' in mapped):
                        header=mapped
                    continue
                item={field:row[index] for field,index in header.items() if index<len(row)}
                if item.get('id'):
                    result.append(dict(item,inventory_row=number,inventory_sheet=sheet.title))
    finally:
        book.close()
    return result


def load_sources(source, text_column=None, tiers=None):
    source=Path(source)
    if not source.is_dir() and source.suffix.lower()!='.zip':
        records,issues=load_corpus(source,text_column)
        return records,issues,dict(mode='single_file',selection_basis='all_readable_records',
                                   selected_records=len(records),context_records=0,files=[])
    with TemporaryDirectory(prefix='bertopic-input-') as temporary:
        root=Path(temporary) if source.suffix.lower()=='.zip' else source
        zipped=source.suffix.lower()=='.zip'
        names=extract(source,root) if zipped else {}
        files=[]
        issues=[]
        for p in sorted(root.rglob('*')):
            if p.is_symlink() or (getattr(p.lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT):
                issues.append(dict(source=p.relative_to(root).as_posix(),reason='链接或重解析点已跳过'))
            elif p.is_file():
                files.append(p)
                if not zipped:
                    names[p]=p.relative_to(root).as_posix()
        manifest=[]
        metadata=defaultdict(list)
        index_files=set()
        for p in files:
            rel=names[p]
            locator=source.name+'!'+rel if zipped else rel
            manifest.append(dict(source=locator,bytes=p.stat().st_size,sha256=sha(p),format=p.suffix.lower(),role='pending'))
            if p.suffix.lower()=='.xlsx':
                try:
                    items=inventory_sheet(p)
                except Exception as exc:
                    issues.append(dict(source=locator,reason=f'清单探测失败（{type(exc).__name__}）'))
                    items=[]
                if items:
                    index_files.add(p)
                    manifest[-1]['role']='metadata_inventory'
                    for item in items:
                        metadata[str(item['id']).strip().upper()].append(dict(item,inventory_source=locator))
        groups=defaultdict(list)
        for p in files:
            if p not in index_files and p.suffix.lower() in {'.txt','.pdf'}:
                groups[identity(names[p])].append(p)
        paired={}
        for paths in groups.values():
            texts=[p for p in paths if p.suffix.lower()=='.txt']
            pdfs=[p for p in paths if p.suffix.lower()=='.pdf']
            if len(texts)==1 and len(pdfs)==1:
                paired[texts[0]]=pdfs[0]
        skipped=set()
        records=[]
        by_source={m['source']:m for m in manifest}
        # TXT first so a failed TXT still permits its companion PDF to be read.
        ordered=sorted(files,key=lambda p:(p.suffix.lower()!='.txt',names[p]))
        for p in ordered:
            rel=names[p]
            locator=source.name+'!'+rel if zipped else rel
            m=by_source[locator]
            if p in index_files:
                continue
            if p in skipped:
                m['role']='paired_original_not_double_counted'
                continue
            if p.suffix.lower() not in SUPPORTED:
                m['role']='unsupported_not_executed'
                continue
            local,notes=load_corpus(p,text_column)
            for note in notes:
                issues.append(dict(source=locator+note['source'][len(p.name):],reason=note['reason']))
            m['role']='text_source' if local else 'unreadable'
            if local and p in paired:
                skipped.add(paired[p])
            for record in local:
                record['source']=locator+record['source'][len(p.name):]
                record['source_identity']=identity(names[p])
                record['original_format']=p.suffix.lower()
                if p in paired and local:
                    mate=names[paired[p]]
                    record['paired_original']=source.name+'!'+mate if zipped else mate
                matches=metadata.get(identity(names[p]).upper(),[])
                if len(matches)==1:
                    info=matches[0]
                    for key in ['title','tier','issuer','kind','date','inventory_source','inventory_row','inventory_sheet']:
                        if info.get(key) is not None:
                            record[key]=str(info[key])
                    year=_parse_year(info.get('year',''))
                    if year:
                        if record['year'] and record['year']!=year:
                            issues.append(dict(source=record['source'],reason='正文头部与清单年份冲突，year留空'))
                            record['year']=''
                        else:
                            record['year']=year
                            record['year_field']='inventory_year'
                    if info.get('issuer'):
                        record['group']=str(info['issuer'])
                        record['group_field']='inventory_issuer'
                elif len(matches)>1:
                    issues.append(dict(source=record['source'],reason='清单编号多义，未自动合并元数据'))
                records.append(record)
        discovered=sorted({r.get('tier','') for r in records if r.get('tier')})
        primary=[t for t in discovered if re.search(r'主语料|核心语料|\bprimary\b|\bmain\b',t,re.I)]
        selected_tiers=list(tiers) if tiers else primary
        selected=[r for r in records if not selected_tiers or r.get('tier') in selected_tiers]
        context=[r for r in records if r not in selected]
        report=dict(mode='zip' if zipped else 'folder',original_location=str(source.absolute()),
                    archive_sha256=sha(source) if zipped else None,
                    extraction_resource_limits=dict(max_members=MAX_MEMBERS,max_uncompressed_bytes=MAX_BYTES),
                    selection_basis='explicit_tiers' if tiers else 'explicit_inventory_primary_layer' if primary else 'all_readable_records',
                    selected_tiers=selected_tiers,discovered_tiers=discovered,selected_records=len(selected),
                    context_records=len(context),paired_representations=len(skipped),files=manifest,
                    context_sources=[{k:v for k,v in r.items() if k!='text'} for r in context],
                    missing_inventory_ids=sorted(set(metadata)-{r.get('source_identity','').upper() for r in records}))
        return selected,issues,report
