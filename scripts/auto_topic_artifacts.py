"""Persist one exploratory fit and a display-only projection without changing labels."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf-8')


def save_artifacts(folder,units,vectors,labels,term_weights,topic_vectors,settings):
    import numpy as np
    from umap import UMAP
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    vector_path=folder/'embeddings.npy'
    np.save(vector_path,vectors,allow_pickle=False)
    order=[u['unit_id'] for u in units]
    write(folder/'embedding-order.json',order)
    cache=dict(path='embeddings.npy',unit_order='embedding-order.json',shape=list(vectors.shape),dtype=str(vectors.dtype),
               array_sha256=settings['embedding_sha256'],file_sha256=hashlib.sha256(vector_path.read_bytes()).hexdigest(),
               embedding_text_sha256=hashlib.sha256(json.dumps([u.get('embedding_text',u['text']) for u in units],ensure_ascii=False).encode('utf-8')).hexdigest(),
               reference_encoder=settings.get('encoder','precomputed'),normalized=settings.get('normalized'),
               role='local_reconstruction_and_display_only_not_model_promotion')
    write(folder/'embedding-cache.json',cache)
    write(folder/'topics.json',dict(topics=[dict(topic_id=str(t),topic_uid=f'auto-pilot:t{t}',
          term_weights=term_weights[str(t)],embedding=topic_vectors[str(t)]) for t in sorted(set(labels)-{-1})]))
    parameters=dict(n_neighbors=settings['umap']['n_neighbors'],n_components=2,min_dist=.1,
                    metric='cosine',random_state=settings['seeds'][0],n_jobs=1)
    before=list(labels)
    try:
        xy=UMAP(**parameters).fit_transform(vectors)
        if not np.isfinite(xy).all() or xy.shape!=(len(units),2) or not np.all(np.ptp(xy,axis=0)>0):
            raise ValueError('Invalid display projection')
    except Exception as exc:
        write(folder/'projection-error.json',dict(reason=f'{type(exc).__name__}: {exc}',assignments_preserved=True))
        return dict(directory=folder.name,embedding_cache='embedding-cache.json',topics='topics.json',
                    projection_status='failed',projection_reason=f'{type(exc).__name__}: {exc}')
    assert before==labels
    with (folder/'display_projection.csv').open('w',encoding='utf-8-sig',newline='') as f:
        wr=csv.writer(f)
        wr.writerow(['unit_id','x','y'])
        wr.writerows((uid,float(x),float(y)) for uid,(x,y) in zip(order,xy,strict=True))
    projection=dict(source_candidate='auto-pilot',embedding_sha256=settings['embedding_sha256'],
                    algorithm='UMAP',parameters=parameters,all_units=True,used_for_clustering=False,
                    parameter_provenance='display engineering defaults, not semantic calibration',
                    assignment_sha256=hashlib.sha256(json.dumps(labels).encode('utf-8')).hexdigest())
    write(folder/'display_projection.json',projection)
    return dict(directory=folder.name,embedding_cache='embedding-cache.json',
                projection_csv='display_projection.csv',projection_json='display_projection.json',topics='topics.json')


def verify_artifacts(folder,units,model):
    import numpy as np
    load=lambda path:json.loads(path.read_text(encoding='utf-8-sig'))
    base=Path(folder)/model['artifacts']['directory']
    cache=load(base/'embedding-cache.json')
    array=np.load(base/cache['path'],allow_pickle=False)
    if (load(base/cache['unit_order'])!=[u['unit_id'] for u in units]
            or array.shape!=tuple(cache['shape']) or array.shape[0]!=len(units)
            or not np.isfinite(array).all()
            or hashlib.sha256((base/cache['path']).read_bytes()).hexdigest()!=cache['file_sha256']
            or hashlib.sha256(memoryview(np.ascontiguousarray(array))).hexdigest()!=cache['array_sha256']
            or cache['array_sha256']!=model['settings']['embedding_sha256']
            or cache['embedding_text_sha256']!=hashlib.sha256(json.dumps([u.get('embedding_text',u['text']) for u in units],ensure_ascii=False).encode('utf-8')).hexdigest()):
        raise ValueError('Embedding content/order disagrees with frozen units')
    if model['artifacts'].get('projection_status')!='failed':
        projection=load(base/'display_projection.json')
        with (base/'display_projection.csv').open(encoding='utf-8-sig',newline='') as f:
            rows=list(csv.DictReader(f))
        if ([r['unit_id'] for r in rows]!=model['unit_ids'] or projection['embedding_sha256']!=cache['array_sha256']
            or projection['used_for_clustering'] is not False
            or projection['assignment_sha256']!=hashlib.sha256(json.dumps(model['assignments']).encode('utf-8')).hexdigest()
            or not np.isfinite([[float(r['x']),float(r['y'])] for r in rows]).all()):
            raise ValueError('Projection provenance/order disagrees with assignments')
    elif not (base/'projection-error.json').is_file():
        raise ValueError('Failed projection lacks a diagnostic artifact')
    expected={str(t) for t in set(model['assignments']) if t!=-1}
    exported=load(base/'topics.json')['topics']
    if ({t['topic_id'] for t in exported}!=expected or len(exported)!=len(expected)
            or any(t['term_weights']!=model['term_weights'][t['topic_id']] or
                   t['embedding']!=model['topic_embeddings'][t['topic_id']] for t in exported)):
        raise ValueError('Topic weight export disagrees with model')
    return True
