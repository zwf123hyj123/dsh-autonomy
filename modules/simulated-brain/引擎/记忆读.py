# -*- coding: utf-8 -*-
"""Live matrix memory read (pure numpy + local bge-m3 via Ollama).

- Reads current nodes.jsonl and a readable copy of old bge vectors.
- Computes missing title vectors with Ollama bge-m3.
- Fits PC1 de-anisotropy on all current node titles (supervised-free).
- Returns top memory nodes for a query text; no source weights or nodes/edges
  are modified. Cache lives in model/memory-read/.
"""
import os, json, time, urllib.request, sys, math
from collections import OrderedDict
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MATRIX = os.path.dirname(HERE)
NODES = os.path.join(MATRIX, 'nodes.jsonl')
EMB_OLD = os.path.join(MATRIX, 'model', 'memory-read', 'emb-all-bge.json')
IDX_DIR = os.path.join(MATRIX, 'model', 'memory-read')
CACHE = os.path.join(IDX_DIR, 'emb-current.npz')
PC1_FILE = os.path.join(IDX_DIR, 'pc1.npz')
ADAPTER_FILE = os.path.join(IDX_DIR, 'query_adapter_current.pt')
MERGED_FILE = os.path.join(IDX_DIR, 'query_adapter_merged.pt')
UNIFIED_FILE = os.path.join(IDX_DIR, 'query_adapter_unified.pt')
UNIFIED_NPZ = os.path.join(IDX_DIR, 'query_adapter_unified.npz')
CURRENT_Z_FILE = os.path.join(IDX_DIR, 'current_z.npz')
OLLAMA = os.environ.get('MATRIX_OLLAMA', 'http://127.0.0.1:11436')
MODEL = 'bge-m3:latest'

_NODES_CACHE = {'sig': None, 'rows': None}

def _nodes():
    st = os.stat(NODES)
    sig = (getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9)), st.st_size)
    if _NODES_CACHE['sig'] == sig and _NODES_CACHE['rows'] is not None:
        return _NODES_CACHE['rows']
    rows = [json.loads(l) for l in open(NODES, encoding='utf-8') if l.strip()]
    _NODES_CACHE['sig'] = sig; _NODES_CACHE['rows'] = rows
    return rows

_EMBED_CACHE = OrderedDict()

def _gelu_np(x):
    e = np.fromiter((math.erf(float(v) * 0.7071067811865476) for v in x.ravel()),
                    dtype=np.float32, count=x.size).reshape(x.shape)
    return 0.5 * x * (1.0 + e)

def _embed(text):
    key = str(text)
    hit = _EMBED_CACHE.get(key)
    if hit is not None:
        _EMBED_CACHE.move_to_end(key)
        return hit
    data = json.dumps({'model': MODEL, 'prompt': text, 'keep_alive': os.environ.get('MATRIX_EMBED_KEEP_ALIVE', '30m')}, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(OLLAMA + '/api/embeddings', data=data,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=5) as r:
        out = np.asarray(json.load(r)['embedding'], dtype=np.float64)
    _EMBED_CACHE[key] = out
    if len(_EMBED_CACHE) > 4096:
        _EMBED_CACHE.popitem(last=False)
    return out

def _normalize(X):
    X = np.asarray(X, dtype=np.float64)
    return X / (np.linalg.norm(X, axis=-1, keepdims=True) + 1e-9)

def _fit_pc1(X):
    X = np.asarray(X, dtype=np.float64)
    mean = X.mean(0, keepdims=True)
    Xc = X - mean
    U, S, Vt = np.linalg.svd(Xc, full_matrices=False)
    v1 = Vt[0].copy()
    X1 = Xc - np.outer(U[:, 0] * S[0], Vt[0])
    return mean, v1, _normalize(X1)

def _apply_pc1(Q, mean, v1):
    one = (np.asarray(Q).ndim == 1)
    Qc = np.asarray(Q, dtype=np.float64)
    if one:
        Qc = Qc[None, :]
    Qc = Qc - mean
    out = _normalize(Qc - np.outer(Qc @ v1, v1))
    return out[0] if one else out

def build_index(verbose=False):
    os.makedirs(IDX_DIR, exist_ok=True)
    rows = _nodes()
    ids = [r.get('id') for r in rows]
    titles = [str(r.get('title', '')) for r in rows]
    vec = {}
    # Prefer readable copy of the existing title vectors.
    try:
        old = json.load(open(EMB_OLD, encoding='utf-8'))
        vec.update(old)
    except Exception:
        old = {}
    # A prior current cache can provide vectors for new nodes after a restart.
    try:
        if os.path.exists(CACHE):
            d = np.load(CACHE, allow_pickle=False)
            for i, x in zip(d['ids'].tolist(), d['vectors'].astype(np.float64)):
                vec.setdefault(i, x.tolist())
    except Exception:
        pass
    missing = [i for i in ids if i not in vec]
    if verbose:
        print('memory-read: nodes', len(ids), 'old', len(old), 'missing', len(missing), flush=True)
    for k, i in enumerate(missing):
        vec[i] = _embed(titles[ids.index(i)]).tolist()
        if verbose and (k + 1) % 25 == 0:
            print('  embedded', k + 1, '/', len(missing), flush=True)
    X = np.asarray([vec[i] for i in ids], dtype=np.float64)
    mean, v1, Z = _fit_pc1(X)
    np.savez_compressed(CACHE,
                        ids=np.asarray(ids, dtype='U36'),
                        vectors=X.astype(np.float32),
                        titles=np.asarray(titles, dtype='U240'))
    np.savez_compressed(PC1_FILE,
                        ids=np.asarray(ids, dtype='U36'),
                        mean=mean.astype(np.float32),
                        v1=v1.astype(np.float32),
                        node_embeddings=Z.astype(np.float32))
    if verbose:
        print('memory-read: saved', CACHE, PC1_FILE, flush=True)
    return _load_index()

_GLOBAL = {'sig': None, 'ids': None, 'titles': None, 'Z': None, 'mean': None, 'v1': None}

def _load_index():
    rows = _nodes(); ids = [r.get('id') for r in rows]; titles = [str(r.get('title', '')) for r in rows]
    sig = (len(ids), os.path.getmtime(NODES), tuple(ids[-5:]))
    if _GLOBAL['sig'] != sig:
        try:
            d = np.load(CACHE, allow_pickle=False)
            p = np.load(PC1_FILE, allow_pickle=False)
            if d['ids'].tolist() == ids and p['ids'].tolist() == ids:
                _GLOBAL.update(sig=sig, ids=ids, titles=titles,
                               Z=p['node_embeddings'].astype(np.float64),
                               mean=p['mean'].astype(np.float64),
                               v1=p['v1'].astype(np.float64))
            else:
                build_index(verbose=False)
                d = np.load(CACHE, allow_pickle=False); p = np.load(PC1_FILE, allow_pickle=False)
                _GLOBAL.update(sig=sig, ids=ids, titles=titles,
                               Z=p['node_embeddings'].astype(np.float64),
                               mean=p['mean'].astype(np.float64),
                               v1=p['v1'].astype(np.float64))
        except Exception:
            build_index(verbose=False)
            p = np.load(PC1_FILE, allow_pickle=False)
            _GLOBAL.update(sig=sig, ids=ids, titles=titles,
                           Z=p['node_embeddings'].astype(np.float64),
                           mean=p['mean'].astype(np.float64),
                           v1=p['v1'].astype(np.float64))
    return _GLOBAL


_ADAPTER = {'ids': None, 'data': None}

def _zrow(s):
    s = np.asarray(s, dtype=np.float64)
    return (s - s.mean()) / (s.std() + 1e-9)

def _get_adapter(ids):
    """Load the V1 adapter. Prefer the slow-merge candidate (frozen MLP core +
    zero-init PC1 residual), fall back to the plain query adapter."""
    if _ADAPTER['ids'] == list(ids):
        return _ADAPTER['data']
    _ADAPTER['ids'] = None; _ADAPTER['data'] = None
    try:
        if not os.path.exists(CURRENT_Z_FILE):
            return None
        z = np.load(CURRENT_Z_FILE, allow_pickle=False)
        if z['ids'].tolist() != list(ids):
            return None
        if os.path.exists(UNIFIED_NPZ):
            w = np.load(UNIFIED_NPZ, allow_pickle=False)
            ln_w = w['ln_w'].astype(np.float32); ln_b = w['ln_b'].astype(np.float32)
            w1 = w['w1'].astype(np.float32); b1 = w['b1'].astype(np.float32)
            w2 = w['w2'].astype(np.float32); b2 = w['b2'].astype(np.float32)
            wskip = w['wskip'].astype(np.float32)
            def _fwd_np(raw, qpc):
                x = np.asarray(raw, dtype=np.float32)
                mu = x.mean(); var = ((x - mu) ** 2).mean()
                zz = (x - mu) / np.sqrt(var + 1e-5) * ln_w + ln_b
                h = _gelu_np(zz @ w1.T + b1) @ w2.T + b2
                h = h + np.asarray(qpc, dtype=np.float32) @ wskip.T
                return h / (np.linalg.norm(h) + 1e-9)
            data = {'enc_np': _fwd_np, 'Z': z['vectors'].astype(np.float64),
                    'beta': float(w['beta']), 'merged': True, 'unified': True}
            _ADAPTER['ids'] = list(ids); _ADAPTER['data'] = data
            return data
        venv = '/home/yiyi/workspace/matrix-cortex/.venv/lib/python3.14/site-packages'
        root = '/home/yiyi/workspace/matrix-cortex'
        if venv not in sys.path: sys.path.append(venv)
        if root not in sys.path: sys.path.insert(0, root)
        import torch
        from eval_queries import QueryEncoder
        st = None
        if os.path.exists(UNIFIED_FILE):
            st = torch.load(UNIFIED_FILE, map_location='cpu')
            sd = st.get('state_dict', st)
            core = QueryEncoder(1024, 192)
            core_sd = {k[len('core.'):]: v for k, v in sd.items() if k.startswith('core.')}
            core.load_state_dict(core_sd); core.eval()
            skip = torch.nn.Linear(1024, 192, bias=False)
            skip.load_state_dict({'weight': sd['skip.weight']}); skip.eval()
            class _Merged(torch.nn.Module):
                def forward(self, xr, xp):
                    return torch.nn.functional.normalize(core.net(xr) + skip(xp), dim=-1)
            data = {'torch': torch, 'enc': _Merged().eval(), 'Z': z['vectors'].astype(np.float64),
                    'beta': float(st.get('beta', 1.0)), 'alpha': float(st.get('alpha', 1.5)),
                    'merged': True, 'unified': True}
        elif os.path.exists(MERGED_FILE):
            st = torch.load(MERGED_FILE, map_location='cpu')
            sd = st.get('state_dict', st)
            core = QueryEncoder(1024, 192)
            core_sd = {k[len('core.'):]: v for k, v in sd.items() if k.startswith('core.')}
            core.load_state_dict(core_sd); core.eval()
            skip = torch.nn.Linear(1024, 192, bias=False)
            skip.load_state_dict({'weight': sd['skip.weight']})
            skip.eval()
            class _Merged(torch.nn.Module):
                def forward(self, xr, xp):
                    return torch.nn.functional.normalize(core.net(xr) + skip(xp), dim=-1)
            data = {'torch': torch, 'enc': _Merged().eval(), 'Z': z['vectors'].astype(np.float64),
                    'alpha': float(st.get('alpha', 0.75)), 'beta': float(st.get('beta', 1.0)),
                    'merged': True, 'unified': False}
        elif os.path.exists(ADAPTER_FILE):
            st = torch.load(ADAPTER_FILE, map_location='cpu')
            enc = QueryEncoder(1024, 192); enc.load_state_dict(st['state_dict']); enc.eval()
            data = {'torch': torch, 'enc': enc, 'Z': z['vectors'].astype(np.float64),
                    'alpha': float(st.get('pc1_fusion_alpha', st.get('fusion_alpha', 0.0))), 'merged': False}
        else:
            return None
        _ADAPTER['ids'] = list(ids); _ADAPTER['data'] = data
        return data
    except Exception:
        return None

def search(query, topk=8):
    idx = _load_index()
    raw = _embed(str(query))
    qpc = _apply_pc1(raw, idx['mean'], idx['v1'])
    ad = _get_adapter(idx['ids'])
    if ad is not None:
        try:
            if ad.get('enc_np') is not None:
                qe = ad['enc_np'](raw, qpc)
            else:
                with ad['torch'].no_grad():
                    qt = ad['torch'].tensor(raw[None, :], dtype=ad['torch'].float32)
                    if ad.get('merged'):
                        qp = ad['torch'].tensor(qpc[None, :], dtype=ad['torch'].float32)
                        qe = ad['enc'](qt, qp).numpy()[0]
                    else:
                        qe = ad['enc'](qt).numpy()[0]
            if ad.get('unified'):
                # One 1216-d query vector and one node bank: single dot product.
                b = float(ad.get('beta', 1.0)) ** 0.5
                q_uni = np.concatenate([b * qe, qpc]).astype(np.float64)
                if ad.get('node_sig') != idx.get('sig') or ad.get('node_uni') is None:
                    ad['node_uni'] = np.concatenate([b * ad['Z'], idx['Z']], axis=1)
                    ad['node_sig'] = idx.get('sig')
                s = ad['node_uni'] @ q_uni
            else:
                base = idx['Z'] @ qpc
                s = _zrow(base) + ad['alpha'] * _zrow(ad['Z'] @ qe)
        except Exception:
            s = idx['Z'] @ qpc
    else:
        s = idx['Z'] @ qpc
    n = len(s); k = min(max(1, int(topk)), n)
    if k < n:
        part = np.argpartition(-s, k - 1)[:k]
        order = part[np.argsort(-s[part])]
    else:
        order = np.argsort(-s)
    return [(float(s[j]), idx['ids'][j], idx['titles'][j]) for j in order]

if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == 'build':
        build_index(verbose=True)
    else:
        q = ' '.join(sys.argv[1:]) or '矩阵记忆'
        for score, nid, title in search(q, 5):
            print('%.3f  %s  %s' % (score, nid, title))
