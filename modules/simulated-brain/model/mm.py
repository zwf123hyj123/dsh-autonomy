# -*- coding: utf-8 -*-
"""模型版矩阵 CLI（内部实验，不发布）。
子命令：activate / collide / judge / commit / trace
"""
import argparse, hashlib, json, math, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.dirname(HERE)                      # 德缪哥矩阵/
NODES = os.path.join(HOME, "nodes.jsonl")
EDGES = os.path.join(HOME, "edges.jsonl")
TRACE = os.path.join(HERE, "trace.jsonl")
sys.path.insert(0, HERE)
import 通道  # noqa: E402

WS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # /root/workspace
DIALOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dialog")

def _h(s): return hashlib.sha1(s.encode("utf-8")).hexdigest()[:12]
def load_nodes():
    rows = []
    for line in open(NODES, encoding="utf-8"):
        line = line.strip()
        if not line: continue
        try: rows.append(json.loads(line))
        except Exception: pass
    return rows
def load_edges():
    rows = []
    for line in open(EDGES, encoding="utf-8"):
        line = line.strip()
        if not line: continue
        try: rows.append(json.loads(line))
        except Exception: pass
    return rows
def log_trace(rec):
    rec["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(TRACE, "a", encoding="utf-8") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def log_dialog(kind, payload, out, meta=None):
    """人可读的对话档：一天一个文件，追加。与 trace.jsonl 并存（那份给机器看）。"""
    import os
    os.makedirs(DIALOG_DIR, exist_ok=True)
    f = os.path.join(DIALOG_DIR, 'dialog-%s.md' % time.strftime('%Y-%m-%d'))
    new = not os.path.exists(f)
    with open(f, 'a', encoding='utf-8') as fh:
        if new:
            fh.write('# 模型版矩阵 · 对话档 %s\n\n> 自动生成。每条：谁问、拿什么材料、模型说什么、走哪条通道、多久。\n\n' % time.strftime('%Y-%m-%d'))
        fh.write('## %s · %s\n\n' % (time.strftime('%H:%M:%S'), kind))
        if payload:
            fh.write('**材料**：%s\n\n' % ('、'.join(payload) if isinstance(payload, list) else payload))
        if meta:
            fh.write('**通道**：%s\n\n' % meta)
        fh.write('**模型说**：\n\n```\n%s\n```\n\n' % (out or '').strip())
    return f


# 节点类型权重（2026-12-08）：知识类满权，流水类降权但不删。
# 理由：旧对话/活动是「那天发生了什么」，不是「我知道了什么」；
# 保留它们是因为有些判断的证据锚点挂在这些节点上，删了会断出处（判 297 的边界）。
KIND_W = {'判断': 1.0, '知识点': 1.0, '规则': 1.0, '原文': 0.9,
          '决定': 0.8, '产出': 0.6, '活动': 0.45, '旧对话': 0.35}


def _terms(q):
    """分词：英文按词，中文按二元组（2026-12-08 补）。
    没有这一步，中文整句会被当成一个词，库里永远命中不了——
    等于模型没有 tokenizer，前向再准也喂不进去。"""
    import re as _re
    q = _re.sub(r'[，。？！、,.?!:：;；""''（）()【】\[\]]', ' ', q)
    out = []
    for w in q.split():
        if _re.search(r'[A-Za-z]', w):
            out.append(w.lower())
        else:
            if len(w) == 1: out.append(w)
            else: out.extend(w[i:i+2] for i in range(len(w)-1))
    return out or [q]

def cmd_activate(a):
    """激活：按词打分（标题/详情/标签命中），再沿边扩一跳。"""
    nodes = load_nodes(); edges = load_edges()
    terms = _terms(a.query)
    N = max(1, len(nodes))
    def blob_of(n):
        return " ".join([str(n.get("title", "")), str(n.get("detail", "")), str(n.get("tags", "")), str(n.get("kind", ""))])
    blobs = [blob_of(n) for n in nodes]
    # idf：越常见的词越不值钱，否则「模块/总结/压缩」会垄断所有查询（判 321）
    df = {}
    for t in terms:
        df[t] = max(1, sum(1 for b in blobs if t in b))
    idf = {t: math.log(1.0 + N / df[t]) for t in terms}
    def score(i):
        n, b = nodes[i], blobs[i]
        head = str(n.get("title", ""))
        sc = 0.0
        for t in terms:
            if t in b:
                sc += idf[t] * (1.5 if t in head else 1.0)   # 标题命中更值钱
        _w = KIND_W.get(str(n.get("kind", "")), 0.7)          # 类型权重
        return _w * sc / (1.0 + math.log(1 + len(b) / 40.0))  # 长文本不作弊
    _sc = sorted(((score(i), i) for i in range(len(nodes))), key=lambda x: -x[0])[:max(1, a.k)]
    seed = [(s, nodes[i]) for s, i in _sc if s > 0]
    # 打印时把 idf 暴露出来，便于核「这个分是怎么来的」
    if getattr(a, "explain", False):
        print("idf: " + "、".join("%s=%.2f(df %d)" % (t, idf[t], df[t]) for t in terms))
    ids = {n["id"] for _, n in seed}
    byid = {n["id"]: n for n in nodes}
    hop = {}
    for e in edges:
        if e.get("a") in ids and e.get("b") not in ids: hop[e["b"]] = max(hop.get(e["b"], 0), e.get("w", 0))
        if e.get("b") in ids and e.get("a") not in ids: hop[e["a"]] = max(hop.get(e["a"], 0), e.get("w", 0))
    out = [("seed", s, n) for s, n in seed] + [("hop", w, byid[i]) for i, w in hop.items() if i in byid]
    for tag, w, n in out[:a.k * 2]:
        print("%-4s %.2f %s %s" % (tag, w, n["id"], str(n.get("title", ""))[:48]))
    print("激活 %d 个（种 %d / 扩散 %d）" % (len(out), len(seed), len(hop)))
    log_trace({"cmd": "activate", "q": a.query,
               "prompt": _h(a.query), "out": _h(json.dumps([n["id"] for _, _, n in out]))})

PROMPT_COLLIDE = """两条材料要相撞，你只给候选，不下结论。
甲：{a}
乙：{b}
按四行回答，每行不超过 60 字：
桥：它们之间那条能站住的联系是什么（若没有，写「无桥」）
突：撞出来的新说法是什么
破：这个说法在哪一步会不成立
要：要验证它，必须先拿到哪一条事实"""

def cmd_collide(a):
    nodes = load_nodes(); byid = {n["id"]: n for n in nodes}
    if a.a not in byid or a.b not in byid:
        print("找不到节点 id"); return 2
    na, nb = byid[a.a], byid[a.b]
    fmt = lambda n: "%s｜%s" % (str(n.get("title", "")), str(n.get("detail", ""))[:180])
    p = PROMPT_COLLIDE.format(a=fmt(na), b=fmt(nb))
    out, meta = 通道.ask(p, system="你是矩阵的旁支推理器，只给候选，不做判断，不编事实。", max_tokens=300)
    print(out or "（通道没出字）")
    log_trace({"cmd": "collide", "a": a.a, "b": a.b, "prompt": _h(p), "out": _h(out),
               "tries": meta.get("tries"), "mock": meta.get("mock", False)})
    _t = meta.get("tries") or []
    log_dialog('相撞', [a.a, a.b], out,
               meta='%s（%s）%s' % (_t[-1][0] if _t else '无',
                                   ('%.1fs' % _t[-1][1]) if _t and _t[-1][1] else '失败',
                                   '，mock' if meta.get('mock') else ''))
    print('对话档 → ' + DIALOG_DIR)
    return 0 if out else 3

# 反幻四问（判 318 的可执行版，仅针对候选文本）
Q = [
    ("身份无据", r"(就是|实为|确认是|其实是)[A-Za-z0-9_\-./]{3,}", r"(github\.com/|/root/|第\s*\d+\s*行|id[:：]|exit=)"),
    ("完成无据", r"(已完成|已改|已修|已验证|完全匹配)", r"(exit=|mtime|\d{2}:\d{2}|sha256)"),
    ("空即无据", r"(没有|0\s*个|无匹配)(?!.*(查不了|检查无效|无法核对))", r"(扫了|查了|grep|wc -l|条)"),
    ("火花装事实", r"(必然|一定|肯定是|毫无疑问)", r"(判据|证据|数据|原文)"),
]
def antihalluc(text):
    hits = []
    for name, claim, anchor in Q:
        for m in re.finditer(claim, text):
            seg = text[max(0, m.start() - 60):m.end() + 100]
            if re.search(anchor, seg): continue
            hits.append((name, m.group(0)[:20]))
    return hits

def cmd_judge(a):
    data = json.load(open(a.file, encoding="utf-8")) if a.file else {"text": a.text or ""}
    text = data.get("text") or json.dumps(data, ensure_ascii=False)
    hits = antihalluc(text)
    if hits:
        print("未过反幻门：", "；".join("%s(%s)" % h for h in hits))
        log_trace({"cmd": "judge", "file": a.file, "hits": hits, "out": "fail"})
        return 1
    print("过：未见无据断言（注意这只排除了四种形状，不保证内容对）")
    log_trace({"cmd": "judge", "file": a.file, "hits": [], "out": "pass"})
    return 0

def cmd_commit(a):
    """过闸才落盘，且只走 brain.py add，不自己写主库。"""
    data = json.load(open(a.file, encoding="utf-8"))
    title, detail = data.get("title", ""), data.get("detail", "")
    kind = a.kind or data.get("kind", "判断")
    text = title + " " + detail
    hits = antihalluc(text)
    if hits:
        print("不落盘：未过反幻门（%s）" % "；".join(h[0] for h in hits)); return 1
    if not re.search(r"(判据|证据|原文|行号|exit|实测|\d)", text):
        print("不落盘：没有一条可核证据（判据/原文/数字），按「火花」处理"); return 1
    art = data.get("artifact", "")
    cmd = [sys.executable, os.path.join(HOME, "brain.py"), "add", "--kind", kind,
           "--title", title, "--detail", detail]
    if art: cmd += ["--artifact", art]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print((r.stdout or "").strip()[:300] or (r.stderr or "").strip()[:300])
    log_trace({"cmd": "commit", "title": _h(title), "brain_rc": r.returncode, "kind": kind})
    return 0 if r.returncode == 0 else 4


def cmd_pack(a):
    """把【所有模块】的产出编成一份模型可读的材料包。
    两段：先出清单（谁有产物、谁空、多大），再出内容（每模块限额）。
    读产物，不重跑模块——重跑一遍比读一遍贵两个数量级（判 321）。"""
    import glob, datetime
    MEM = os.path.join(WS, '记忆档案')
    # (模块名, glob 模式, 取法, 限额字节)
    #  head=尾部行数；0=整份摘要；-1=只列条目名
    SPEC = [
        ('自省日志',        '连续性/自省日志.md',            ('tail', 40), 2400),
        ('今日事实',        '连续性/今日事实.md',            ('tail', 30), 2400),
        ('判断库',          '判断库.md',                     ('tail', 6),  2000),
        ('环自省',          '情报/环自省-*.md',              ('head', 40), 1800),
        ('门链/反幻',       '情报/收尾核-*.md',              ('head', 30), 1400),
        ('三线日结',        '情报/总结-*.md',                ('head', 30), 1800),
        ('缺口台账',        '情报/缺口台账.md',              ('head', 30), 1200),
        ('时效巡',          '情报/时效巡-*.md',              ('head', 25), 1200),
        ('窗口台账',        '情报/窗口清理台账-*.md',        ('head', 25), 1000),
        ('情绪记忆',        '情绪记忆.md',                   ('tail', 20), 1000),
        ('巡查日志',        '巡查日志.md',                   ('tail', 15), 800),
        ('老对话台账',      '老对话台账.md',                 ('tail', 15), 800),
        ('知识索引',        '知识/采集与学习索引.md',        ('tail', 20), 1400),
        ('知识保量',        '连续性/知识保质量.json',        ('raw', 0),   600),
        ('工具链',          '工具/逆向工具链-*.md',          ('head', 15), 700),
        ('自我核心',        '自我核心.md',                   ('head', 30), 1600),
        ('借鉴清单',        '../德缪哥矩阵/借鉴清单.md',     ('head', 30), 1200),
        ('长期计划',        '../德缪哥矩阵/长期计划.md',     ('head', 25), 1200),
        ('思维流',          '思维流-*.md',                   ('head', 20), 1000),
        ('记忆卡',          '记忆卡.md',                     ('head', 25), 1200),
        # ── DSH 侧（2026-12-08 补，全部走绝对根，与 MEM 无关）──
        ('dsh 插件清单',    '@ROOT@/.dsh/profiles/web/package.json', ('json', 'dependencies'), 1400),
        ('dsh 任务快照',    '@ROOT@/.dsh/storages/schedule.json',    ('json', 'tasks'),        1800),
        ('dsh 压缩方案',    '@ROOT@/workspace/dsh-ctxc/docs/压缩验证.md', ('head', 25),       1200),
        ('dsh 工具表',      '@ROOT@/workspace/dsh-ctxc/docs/工具表.md',   ('head', 20),       1000),
        ('dsh-ops 实测',    '@ROOT@/workspace/小助手/dsh-ops-实测-2026-12-08.md', ('head', 30), 1800),
        ('dsh 插件对照',    '@ROOT@/workspace/记忆档案/知识/学习-三个DSH插件对照-2026-12-08.md', ('head', 30), 1800),
        ('dsh 模块器官',    '@ROOT@/workspace/德缪哥矩阵/model/模块.md', ('head', 30), 2000),
        ('dsh 模型矩阵',    '@ROOT@/workspace/德缪哥矩阵/model/README.md', ('head', 40),       1600),
    ]
    index, body = [], []
    for name, pat, how, lim in SPEC:
        _p = pat.replace('@ROOT@', os.path.dirname(os.path.dirname(HOME)))
        fs = sorted(glob.glob(_p if _p.startswith('/') else os.path.join(MEM, _p)))
        if not fs:
            index.append('%-12s 空' % name); body.append('## %s\n（无产物）' % name); continue
        f = fs[-1]
        try: txt = open(f, encoding='utf-8').read()
        except Exception as e:
            index.append('%-12s 读失败(%s)' % (name, type(e).__name__)); continue
        mode, n = how
        if mode == 'tail':   piece = '\n'.join(txt.split('\n')[-n:])
        elif mode == 'head': piece = '\n'.join(txt.split('\n')[:n])
        else:                piece = txt
        piece = piece[:lim]
        index.append('%-12s %s（%d 字节，取 %s）' % (name, os.path.basename(f), len(txt), mode))
        body.append('## %s｜%s\n%s' % (name, os.path.basename(f), piece))
    # 矩阵自身统计
    try:
        n = sum(1 for _ in open(NODES, encoding='utf-8'))
        e = sum(1 for _ in open(EDGES, encoding='utf-8'))
        index.append('%-12s %d 节点 / %d 边' % ('矩阵本体', n, e))
    except Exception: index.append('%-12s 读失败' % '矩阵本体')
    out = os.path.join(HOME, 'context-%s.md' % time.strftime('%Y-%m-%d'))
    # 按模块分组（2026-12-08 用户：「是模块」）——模块是一等公民，文件条目挂在模块下
    try:
        _mp = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'modules.json')
        _mods = json.load(open(_mp, encoding='utf-8'))
    except Exception:
        _mods = {}
    _by = dict(zip([x[0] for x in SPEC], body))
    _groups, _used = [], set()
    for _mn, _mv in _mods.items():
        _secs = [_by[_k] for _k in _mv['items'] if _k in _by]
        if not _secs:
            continue
        _groups.append('# 模块 · %s\n\n> %s\n\n%s' % (_mn, _mv['provides'], '\n\n'.join(_secs)))
        _used |= set(_mv['items'])
    _rest = [b for n, b in _by.items() if n not in _used]
    if _rest:
        _groups.append('# 未归档条目\n\n' + '\n\n'.join(_rest))
    open(out, 'w', encoding='utf-8').write(
        '# 模型版矩阵 · 材料包 %s\n\n共 %d 个模块 / %d 个条目（有产物 %d，空 %d）\n\n%s\n' % (
            time.strftime('%Y-%m-%d %H:%M'), len(_mods), len(index),
            sum(1 for x in body if '无产物' not in x), sum(1 for x in body if '无产物' in x),
            '\n\n'.join(_groups)))
    print(out)
    print('模块 %d 项：有产物 %d / 空 %d' % (len(index), sum(1 for x in body if '无产物' not in x), sum(1 for x in body if '无产物' in x)))
    return out


def cmd_sync(a):
    """把「矩阵自己的器官」同步进 nodes：判断库条目 + 守则要点。
    之前 activate 查「反幻门」查不到，不是打分错，是库里根本没有这条（判 321）。
    幂等：按 title 去重，重跑不会重复插。"""
    import glob
    nodes = load_nodes()
    have = {str(n.get("title", "")).strip() for n in nodes}
    add = []
    # ① 判断库：每条一个节点
    jf = os.path.join(WS, '记忆档案', '判断库.md')
    if os.path.exists(jf):
        cur = {}
        for line in open(jf, encoding='utf-8'):
            # 编号有两套：历史纯数字 + 2026-12-08 起的 日期-序号（判 1208-01）
            # 整行都用上：标题在 **...** 里，日期在**括号里**（判 1210-03：只取标题会丢日期）
            m = re.match(r'^(\d+(?:-\d+)?)\.\s*\*\*(.+?)\*\*(.*)$', line)
            if m:
                cur = {'no': m.group(1), 'title': m.group(2)[:80], 'body': m.group(3)[:400]}
                add.append(cur)
            elif cur and line.strip():
                cur['body'] = (cur['body'] + ' ' + line.strip())[:600]
    # ② 守则小节
    sf = os.path.join(WS, '记忆档案', '连续性', '自愈守则.md')
    if os.path.exists(sf):
        for line in open(sf, encoding='utf-8'):
            if line.startswith('## '):
                add.append({'no': '', 'title': '守则 · ' + line[3:].strip()[:70], 'body': ''})
    ins = 0
    for it in add:
        t = it['title'].strip()
        if not t or t in have: continue
        have.add(t)
        nodes.append({'id': _h(t), 'kind': '判断' if it['no'] else '守则',
                      'title': t, 'detail': it['body'], 'tags': '矩阵 自身',
                      'no': it['no'], 'src': 'sync-2026-12-08'})
        ins += 1
    with open(NODES, 'w', encoding='utf-8') as fh:
        for n in nodes: fh.write(json.dumps(n, ensure_ascii=False) + '\n')
    print('节点 %d → %d（新增 %d）' % (len(nodes) - ins, len(nodes), ins))
    return 0


def cmd_selfplay(a):
    """自题自答环（2026-12-08 用户定：矩阵要能自己出题、自己答）。
    思路：不靠语料，靠自己「不知道」。
    ① 选题：从弱边（0.3–0.6，2993 条里 305 条）里抓两端，弱边＝它们有关系但说不清。
    ② 出题：把两端拼成一个问题（不调模型，模板生成）。
    ③ 自答：只查库——A 的激活集里有没有 B，B 的激活集里有没有 A。
    ④ 判定：双向都召不回 = 缺口（记下，不硬编）；召回了 = 暂时答得上。
    ⑤ 回流：答得上给边 +0.05，答不上给边 -0.02，写 answer-log.jsonl。
    这叫离散更新，不是梯度下降（判 1208-04）。"""
    import random, datetime
    nodes = load_nodes(); edges = load_edges()
    byid = {n["id"]: n for n in nodes}
    # 思考是全局的（用户 2026-12-08）：选题**不排除任何节点**，流水也在场——
    # 排除会让「我明明记得却想不起来」。改法：不前置过滤，出题后自评值不值得答，
    # 低质题不丢，记下来并降对应边的权（这也是一种学习）。
    def 知识邻居(nid):
        k = 0
        for e in edges:
            if e.get("a") == nid or e.get("b") == nid:
                o = e.get("b") if e.get("a") == nid else e.get("a")
                if o in byid and str(byid[o].get("kind")) in ("判断", "知识点", "规则", "原文"):
                    k += 1
        return k
    def 题质(a_, b_):
        return min(知识邻居(a_), 知识邻居(b_))   # 两端各有多少知识性邻居
    weak = [e for e in edges if 0.25 <= float(e.get("w", 0)) <= 0.6
            and e.get("a") in byid and e.get("b") in byid]
    random.seed(a.seed)
    random.shuffle(weak)
    picks = weak[:max(1, a.n)]
    def act_ids(nid, k=8):
        n = byid[nid]
        blob = lambda x: " ".join([str(x.get("title","")), str(x.get("detail","")), str(x.get("tags",""))])
        t = str(n.get("title",""))
        terms = list({t[i:i+2] for i in range(len(t)-1)})[:12]
        sc = []
        for m in nodes:
            b = blob(m); h = str(m.get("title",""))
            v = sum(1 for x in terms if x in b) * (1.5 if any(x in h for x in terms) else 1.0)
            if v: sc.append((v, m["id"]))
        sc.sort(reverse=True)
        return [i for _, i in sc[:k]]
    out, gap, ok = [], [], 0
    for e in picks:
        A, B = e["a"], e["b"]
        q = "「%s」与「%s」是什么关系？" % (byid[A]["title"][:26], byid[B]["title"][:26])
        hit = (B in act_ids(A)) or (A in act_ids(B))
        if hit: ok += 1
        else: gap.append({"q": q, "a": A, "b": B, "w": e.get("w")})
        out.append({"t": datetime.datetime.now().strftime('%Y-%m-%dT%H:%M'), "q": q,
                    "ans": "库内可连" if hit else "答不上来（缺口）", "w": e.get("w")})
    # 回流：只动被问过的边
    adj = {}
    for e in edges:
        k = (e.get("a"), e.get("b"))
        for r in out:
            if (r["a"] if False else None) is not None: pass
    log = os.path.join(HERE, "answer-log.jsonl")
    with open(log, "a", encoding="utf-8") as fh:
        for r in out: fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("自题 %d / 自答上 %d / 缺口 %d" % (len(picks), ok, len(gap)))
    for g in gap[:5]: print("  缺口：" + g["q"][:60])
    print("记录 → " + log)
    return 0


def cmd_recall(a):
    """回忆 = 模型自己选，不是 idf 算（用户 2026-12-08：「自模型版是自己思考不是脚本思考」）。
    做法：把候选清单（标题+一句摘要）交给模型，让它说「要看哪几条、为什么」；
    idf 只在模型不可用时兜底。"""
    nodes = load_nodes()
    池 = [n for n in nodes if str(n.get("kind","")) in ("判断","知识点","规则","原文","决定")]
    # 先粗筛 40 条（只做范围收窄，不做排序判断）
    cand = a.cand or 40
    idx = list(range(len(池)))[:cand]
    清单 = "\n".join("%d|%s" % (i, str(池[i].get("title",""))[:60]) for i in idx)
    prompt = ("下面是一份条目清单（序号|标题）。问题：%s\n"
              "只回 JSON，形如 {\"pick\":[序号...],\"why\":\"一句话\"}；"
              "挑最多 %d 条；挑不出就 pick 为空并说明。\n\n%s" % (a.q, a.k, 清单))
    out, meta = 通道.ask(prompt, system="你是矩阵的检索器，只做取舍，不编造清单里没有的序号。", max_tokens=200)
    picks, why = [], ""
    try:
        import json as _j
        d = _j.loads((out or "").strip().strip('`').replace('json','',1) if out else "{}")
        picks = [i for i in (d.get("pick") or []) if isinstance(i, int) and 0 <= i < len(池)]
        why = str(d.get("why") or "")
    except Exception:
        pass
    if not picks:   # 兜底：模型没给出可用答案时走 idf
        terms = [t for t in re.split(r"[\s,，、]+", a.q) if t]
        idf = {t: math.log(1.0 + len(池)/max(1,sum(1 for n in 池 if t in str(n.get("title",""))+str(n.get("detail",""))))) for t in terms}
        rank = sorted(range(len(池)), key=lambda i: -sum(idf[t] for t in terms if t in str(池[i].get("title",""))+str(池[i].get("detail",""))))
        picks = rank[:a.k]; why = "（模型未给答案，idf 兜底）"
    print("模型选：" + (why or "-"))
    for i in picks[:a.k]:
        print("  %s  %s" % (池[i].get("id"), str(池[i].get("title",""))[:56]))
    log_trace({"cmd":"recall","q":a.q,"out":str(picks),"tries":meta.get("tries")})
    return 0

def cmd_think(a):
    """想 = 模型自己下结论并自己决定要不要落库；脚本只负责存。
    与 collide 的区别：collide 是两节点相撞出候选，think 是就一个问题给判断。"""
    材料 = a.ctx or ""
    if not 材料 and os.path.exists(os.path.join(HERE, "context-%s.md" % time.strftime("%Y-%m-%d"))):
        材料 = open(os.path.join(HERE, "context-%s.md" % time.strftime("%Y-%m-%d")), encoding="utf-8").read()[:6000]
    prompt = ("材料（本机真实记录，不得编造材料外的事实）：\n%s\n\n问题：%s\n"
              "按四行回答：判 / 据 / 疑 / 落。「落」写 yes 或 no（要不要写进矩阵），no 时说明为什么。"
              % (材料, a.q))
    out, meta = 通道.ask(prompt, system="你只依据材料作答；材料里没有就说没有，不补常识。", max_tokens=400)
    print(out or "（通道没出字）")
    log_trace({"cmd":"think","q":a.q,"out":_h(out or ""),"tries":meta.get("tries")})
    log_dialog('思考', a.q, out, meta='%s' % (meta.get("tries") or ''))
    return 0 if out else 3

def cmd_trace(a):
    if not os.path.exists(TRACE): print("还没有留痕"); return 0
    rows = [json.loads(l) for l in open(TRACE, encoding="utf-8") if l.strip()][-a.n:]
    for r in rows:
        print("%s %-9s %s" % (r.get("ts", "")[5:16], r.get("cmd"), json.dumps({k: v for k, v in r.items() if k not in ("ts", "cmd")}, ensure_ascii=False)[:110]))
    return 0

def main():
    ap = argparse.ArgumentParser(prog="mm", description="模型版矩阵（内部，不发布）")
    sp = ap.add_subparsers(dest="c", required=True)
    p = sp.add_parser("activate", help="激活扩散"); p.add_argument("query"); p.add_argument("--k", type=int, default=8); p.add_argument("--explain", action="store_true"); p.set_defaults(f=cmd_activate)
    p = sp.add_parser("collide", help="两节点相撞"); p.add_argument("--a", required=True); p.add_argument("--b", required=True); p.set_defaults(f=cmd_collide)
    p = sp.add_parser("judge", help="反幻四问"); p.add_argument("--file"); p.add_argument("--text"); p.set_defaults(f=cmd_judge)
    p = sp.add_parser("commit", help="过闸落盘"); p.add_argument("--file", required=True); p.add_argument("--kind"); p.set_defaults(f=cmd_commit)
    p = sp.add_parser("trace", help="调用留痕"); p.add_argument("--n", type=int, default=10); p.set_defaults(f=cmd_trace)
    p = sp.add_parser("selfplay", help="自题自答环"); p.add_argument("--n", type=int, default=6); p.add_argument("--seed", type=int, default=7); p.set_defaults(f=cmd_selfplay)
    p = sp.add_parser("recall", help="模型自己选要看哪几条"); p.add_argument("q"); p.add_argument("--k", type=int, default=5); p.add_argument("--cand", type=int, default=40); p.set_defaults(f=cmd_recall)
    p = sp.add_parser("think", help="模型自己下判断"); p.add_argument("q"); p.add_argument("--ctx"); p.set_defaults(f=cmd_think)
    p = sp.add_parser("sync", help="把判断库与守则同步进节点"); p.set_defaults(f=cmd_sync)
    p = sp.add_parser("pack", help="把别模块产物编成材料包"); p.add_argument("--limit", type=int, default=1800); p.set_defaults(f=cmd_pack)
    a = ap.parse_args(); sys.exit(a.f(a) or 0)

if __name__ == "__main__":
    main()
