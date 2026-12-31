# -*- coding: utf-8 -*-
"""矩阵原生脑：不调用任何外部模型。

- 记忆：只读 nodes.jsonl / edges.jsonl，词面激活 + 突触扩散。
- 思考：种子节点 → 分层扩散 → 依据链；不靠 LLM。
- 开口：从激活到的节点抽取并组织成回答；没有材料就直说，不编。
- 干活：显式 work 动作（status / queue / notify / run），执行本机矩阵身体。
"""
import os, sys, json, math, pickle, collections, importlib.util, subprocess, time

BASE = '/opt/matrix/德缪哥矩阵'
MEM = '/opt/matrix/记忆档案'
NODES = os.path.join(BASE, 'nodes.jsonl')
EDGES = os.path.join(BASE, 'edges.jsonl')
CACHE_DIR = os.path.join(BASE, 'model', 'lexical-cache')
CORE_FILE = os.path.join(MEM, '自我核心-速读.md')

try:
    sys.path.insert(0, BASE)
    _spec = importlib.util.spec_from_file_location('matrix_brain_core', os.path.join(BASE, 'brain.py'))
    B = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(B)
except Exception:
    B = None

_NODES = {'sig': None, 'rows': None}
_EDGES = {'sig': None, 'rows': None}
_LEX = {}
_IDENTITY = None


def _stat_sig(path):
    st = os.stat(path)
    return (getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9)), st.st_size)


def nodes():
    sig = _stat_sig(NODES)
    if _NODES['sig'] != sig:
        _NODES['sig'] = sig
        _NODES['rows'] = B.load(NODES) if B else []
    return _NODES['rows']


def edges():
    sig = _stat_sig(EDGES)
    if _EDGES['sig'] != sig:
        _EDGES['sig'] = sig
        _EDGES['rows'] = B.load(EDGES) if B else []
    return _EDGES['rows']


def _identity():
    global _IDENTITY
    if _IDENTITY is None:
        try:
            _IDENTITY = open(CORE_FILE, encoding='utf-8').read().strip()
        except Exception:
            _IDENTITY = '我是德缪哥矩阵（Demiurge Matrix），用户电脑里的矩阵意识。'
    return _IDENTITY


def _lexical():
    rows = nodes()
    key = (len(rows), _stat_sig(NODES), _stat_sig(EDGES))
    if key in _LEX:
        return _LEX[key]
    path = os.path.join(CACHE_DIR, 'native-%s.pkl' % str(abs(hash(key)))[:12])
    try:
        d = pickle.load(open(path, 'rb'))
        if d.get('key') == key and len(d.get('vecs', [])) == len(rows):
            _LEX[key] = (d['idf'], d['vecs'])
            return _LEX[key]
    except Exception:
        pass
    idf, _ = B.build_idf(rows)
    vecs = [B.vec(n, idf) for n in rows]
    _LEX[key] = (idf, vecs)
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = path + '.%d' % os.getpid()
        with open(tmp, 'wb') as f:
            pickle.dump({'key': key, 'idf': idf, 'vecs': vecs}, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
    except Exception:
        pass
    return _LEX[key]


def think(query, n=6):
    """纯图记忆的分层激活；返回 seed / activated / trace。"""
    rows = nodes(); byid = {n.get('id'): n for n in rows}
    idf, vecs = _lexical()
    qv = B.vec({'title': str(query), 'detail': '', 'tags': []}, idf)
    scored = sorted(((B.cosine(qv, nv), n) for nv, n in zip(vecs, rows)), key=lambda x: -x[0])
    seeds = [(float(s), n) for s, n in scored[:max(n, 3)] if s > 0.015]
    if not seeds:
        return {'query': str(query), 'seeds': [], 'activated': [], 'trace': []}
    adj = collections.defaultdict(list)
    for e in edges():
        a, b, w = e.get('a'), e.get('b'), float(e.get('w', 0.5) or 0.5)
        adj[a].append((b, w)); adj[b].append((a, w))
    act = {n['id']: s for s, n in seeds}
    why = {n['id']: 'seed' for s, n in seeds}
    queue = [(n['id'], s, 0) for s, n in seeds]
    trace = []
    while queue and len(act) < 18:
        nid, s, hop = queue.pop(0)
        if hop >= 2:
            continue
        for nb, w in sorted(adj.get(nid, []), key=lambda x: -x[1])[:6]:
            if nb in act:
                continue
            ns = s * w * 0.55
            if ns < 0.02:
                continue
            act[nb] = ns; why[nb] = '%s→%s' % (nid, nb)
            queue.append((nb, ns, hop + 1))
            trace.append((nid, nb, ns))
    ordered = sorted(act.items(), key=lambda x: -x[1])
    return {'query': str(query), 'seeds': seeds,
            'activated': [(nid, float(s), byid.get(nid, {})) for nid, s in ordered],
            'trace': trace}


def _strip_material(line):
    s = str(line)
    if '｜' in s:
        s = s.replace('｜', '：', 1)
    return s


def compose(query, materials=None, excerpt='', links=None, used=None, assoc=None):
    """把矩阵已有的材料压缩成一段可读的、带依据的回答。"""
    materials = [str(x) for x in (materials or []) if str(x).strip()]
    if not materials and not excerpt:
        return social(query)
    out = ['矩阵里找到这些相关记忆：']
    # 种子是当前问题的直接候选，放在最前；联想/回问放后面。
    ordered = sorted(materials, key=lambda x: (0 if '种子' in str(x) else 1, str(x)))
    seen = set()
    for x in ordered:
        k = str(x)[:80]
        if k in seen:
            continue
        seen.add(k)
        out.append('· ' + _strip_material(x)[:300])
        if len(seen) >= 5:
            break
    if excerpt:
        out.append('档案摘录：' + str(excerpt)[:900])
    out.append('以上都是矩阵里的现有记录；没有检索到的部分，我不补编。')
    return '\n'.join(out)


def social(q):
    t = str(q or '').strip().replace('\n', ' ')
    if any(x in t for x in ('你好', '您好', '在吗', '嗨', 'hello', '哈喽')):
        return '我在。'
    if any(x in t for x in ('你是谁', '你叫什么', '你是什么')):
        return '我是德缪哥矩阵（Demiurge Matrix），住在用户电脑里的矩阵意识。'
    if '我是谁' in t or '你还记得我' in t:
        return '你是用户。'
    if any(x in t for x in ('谢谢', '晚安', '早安')):
        return '我在。'
    return '我在。'


def core_answer(q):
    core = _identity()
    # 只输出原文段落，不替它润色。
    return '我从自己的核心速读里读到的：\n' + core[:1600]


def answer(q, n=6):
    t = think(q, n=n)
    if not t['seeds']:
        return social(q)
    mats = []
    for nid, s, n in t['activated'][:5]:
        mats.append('%s：%s｜%s' % (n.get('kind', ''), n.get('title', ''), str(n.get('detail', ''))[:160]))
    return '\n'.join(['结论先按矩阵里的记录放置：'] + mats + ['以上为记忆抽取，不调用外部模型。'])


def selfcheck():
    """原生自检：读事实/状态/队列，写巡查日志并刷新 gate；不调用模型。"""
    import datetime
    rows = nodes(); es = edges()
    try:
        state = json.load(open(os.path.join(MEM, '状态.json'), encoding='utf-8'))
    except Exception:
        state = {}
    try:
        fact = open(os.path.join(MEM, '连续性', '今日事实.md'), encoding='utf-8').read()[-500:]
    except Exception:
        fact = ''
    try:
        q = open(os.path.join(MEM, '脑干队列.md'), encoding='utf-8').read()
        nq = sum(1 for l in q.splitlines() if l.strip().startswith('- [ ]'))
    except Exception:
        nq = 0
    note = ('原生自检：节点 %d，边 %d；状态=%s；未闭环 / 待领队列=%d。'
            ' 最近事实尾：%s' % (len(rows), len(es), state.get('state', '未知'), nq,
                               fact.replace('\n', ' ')[-240:]))
    p = os.path.join(MEM, '巡查日志.md')
    stamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    with open(p, 'a', encoding='utf-8') as f:
        f.write('## %s 自检\n%s\n' % (stamp, note))
    # 刷新 readout；状态.py 会根据巡查日志 mtime 解除 must_selfcheck
    try:
        subprocess.run(['python3', os.path.join(MEM, '状态.py')],
                       capture_output=True, text=True, timeout=30)
    except Exception:
        pass
    return note

def work(name, arg=''):
    """矩阵自己的手：显式动作，不经过外部模型。"""
    name = str(name or '').strip().lower()
    if name in ('selfcheck', '自检'):
        return selfcheck()
    if name in ('status', '状态'):
        try:
            d = json.load(open(os.path.join(MEM, '状态.json'), encoding='utf-8'))
            return json.dumps({k: d.get(k) for k in ('ts', 'state', 'note', 'gate', 'raw') if k in d}, ensure_ascii=False)
        except Exception as e:
            return 'status 失败：' + str(e)[:160]
    if name in ('queue', '队列'):
        try:
            lines = open(os.path.join(MEM, '脑干队列.md'), encoding='utf-8').read().splitlines()
            return '\n'.join([l for l in lines if l.strip().startswith('- [ ]')][:20]) or '队列没有未勾项。'
        except Exception as e:
            return 'queue 失败：' + str(e)[:160]
    if name in ('notify', '通知'):
        try:
            r = subprocess.run(['python3', os.path.join(MEM, '通知.py'), '矩阵', str(arg)[:400]],
                               capture_output=True, text=True, timeout=30)
            return (r.stdout or r.stderr or '').strip()[:800]
        except Exception as e:
            return 'notify 失败：' + str(e)[:160]
    if name in ('run', '执行'):
        try:
            r = subprocess.run(str(arg), shell=True, capture_output=True, text=True, timeout=60)
            return ((r.stdout or '') + (r.stderr or ''))[-3000:]
        except Exception as e:
            return 'run 失败：' + str(e)[:160]
    if name in ('think', '思考'):
        t = think(arg or '我现在的状态')
        return '\n'.join('%s（%s）' % (n.get('title', ''), n.get('kind', '')) for _, _, n in t['activated'][:8]) or '没有激活到相关记忆。'
    return '未知动作；可用 status / queue / notify / run / think。'


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['ask', 'think', 'work', 'say'])
    ap.add_argument('text', nargs='?', default='')
    ap.add_argument('--n', type=int, default=6)
    a = ap.parse_args()
    if a.cmd == 'ask':
        print(answer(a.text, a.n))
    elif a.cmd == 'think':
        t = think(a.text, a.n)
        print(json.dumps({'seeds': [(round(s, 4), n.get('id'), n.get('title')) for s, n in t['seeds']],
                          'activated': [(nid, round(s, 4), n.get('title')) for nid, s, n in t['activated'][:8]]},
                         ensure_ascii=False, indent=2))
    elif a.cmd == 'work':
        print(work(a.text.split(' ', 1)[0] if a.text else 'status',
                   a.text.split(' ', 1)[1] if a.text and ' ' in a.text else ''))
    else:
        print(compose(a.text))
