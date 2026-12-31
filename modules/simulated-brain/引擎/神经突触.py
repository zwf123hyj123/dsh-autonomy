#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 神经突触.py v1 — 可塑的神经交流网络（脑神经元特性版）。
# 节点=概念；边=带权通道（兴奋/抑制）；赫布学习；用进废退衰减；LTP/LTD；不应期；胜者通吃。
import os, re, json, glob, random, datetime, collections

BRAIN = os.environ.get('BRAIN_ROOT', '/root/workspace/记忆档案')
SYN = os.path.join(BRAIN, '突触', 'synapses.json')
FLOW = os.path.join(BRAIN, '突触', '思维流-')
REG = os.path.join(BRAIN, '发布清单.md')
# ⚠ 这五个数是**我自己拍的，没有外部依据**（2026-11-27 追查：全文件只此一行定义，无注释、无提交历史、无文献）。
#   它们互相耦合：DECAY=0.97 每轮乘一次，THR=0.35 —— 0.36 的边衰减后正好 0.349 掉到阈值下方。
#   所以"一条边算不算强化"取决于这两个数怎么配，而不是知识本身的强度。改 0.98 或 0.34，强边数就会从 117 变成别的数。
#   处置：保留作"工程参数"（影响显示与筛选），但**不得再当作知识强度的度量对外报数**。
ETA, DECAY, THR, TOPK, REF = 0.05, 0.97, 0.35, 8, 1

NOISE = ('的', '了', '是', '在', '和', '与', '或', '这', '那', '有', '也', '都', '会', '可以', '需要', '一个', '没有', '不是', '之后', '这个', 'the', 'and', 'this', 'that', 'for', 'from', 'json', 'bash', 'echo', 'true', 'false', 'tmp', 'job', 'background', '触发', '继续')

REGION_FIX = {
    '小助手爱莉希雅': '前额叶', 'dsh-ctxc': '前额叶', 'dsh-autonomy': '前额叶', 'dsh-knowledge': '前额叶',
    '调酒器': '边缘系统', '酒架': '边缘系统', 'EigenFlux': '社会脑', '思维碰撞': '前额叶',
    '上下文压缩': '前额叶', 'Agent记忆': '前额叶', '移动端小模型': '前额叶',
    '自我核心': '默认模式网络', '自省': '默认模式网络', '灵感': '默认模式网络',
}
REGION_COLOR = {'海马体': '#7aa2f7', '前额叶': '#e0af68', '语言中枢': '#9ece6a', '边缘系统': '#f7768e',
                '感觉皮层': '#7dcfff', '运动习惯区': '#bb9af7', '社会脑': '#2ac3de', '默认模式网络': '#c0caf5', '未分区': '#888888'}

def region_of(name):
    for k, v in REGION_FIX.items():
        if k in name:
            return v
    return '未分区'

def load_whitelist():
    names = set()
    try:
        txt = open(REG, encoding='utf-8').read()
        for m in re.finditer(r'\|\s*([\u4e00-\u9fa5A-Za-z0-9-]{2,20})\s*\|', txt):
            names.add(m.group(1))
    except Exception:
        pass
    names = {n for n in names if not set(n) <= set('-—|') and n not in ('说明', '项目真名', '---')}
    return names

def load_nodes():
    nodes = dict(load_whitelist() and [(n, {}) for n in load_whitelist()])
    # 知识条目标题（2026-11-25 修：日志/元文件同步排除，与 思维碰撞/自检 同口径——判断 86）
    META = ('.rag', '动态', '约定', '索引', '原始', 'QQ-对话记录', '判据体检报告', '网络可达性', '官方源日志-', '感知-')
    for f in glob.glob(os.path.join(BRAIN, '知识', '*.md')):
        if any(k in os.path.basename(f) for k in META):
            continue
        t = os.path.basename(f).replace('.md', '').replace('2026-', '').replace('2025-', '')
        nodes.setdefault(t, {})
    # 2026-11-27 加：概念词表的术语直接进节点（判据 118/119——不进来，跨门类真突触就永远连不上）
    try:
        _txt = open(os.path.join(BRAIN, '知识', '概念词表.md'), encoding='utf-8').read()
        for _ln in _txt.split('\n'):
            _w = _ln.strip()
            if not _w or _w.startswith('#') or _w.startswith('>') or len(_w) > 16:
                continue
            nodes.setdefault(_w, {})
    except Exception:
        pass
    # 高频概念词（频次≥4 且非噪音）
    cnt = collections.Counter()
    # 2026-11-25 修：只扫未归档（会话卡含系统提示词噪音，与 scan_files 一致）
    for f in glob.glob(os.path.join(BRAIN, '知识', '*.md')) + glob.glob(os.path.join(BRAIN, '连续性', '未归档', '*.md')):
        try:
            txt = open(f, encoding='utf-8').read()[-6000:]
        except Exception:
            continue
        for w in set(re.findall(r'[\u4e00-\u9fa5]{2,4}', txt)):
            if w not in NOISE:
                cnt[w] += 1
    for w, n in cnt.most_common(60):
        if n >= 4:
            nodes.setdefault(w, {})
    return nodes

def load_syn():
    try:
        return json.load(open(SYN, encoding='utf-8'))
    except Exception:
        return {'edges': {}, 'nodes': {}, 'last': ''}

def k(a, b):
    return a + '||' + b if a <= b else b + '||' + a

def find_suspects():
    """反幻门神经化：清单外疑似项目名 = 抑制源。"""
    wl = load_whitelist()
    suspects = set()
    pat = re.compile(r'[\u4e00-\u9fa5]{3,6}(助手|项目|引擎|工具)')
    # 2026-11-25 修：只扫未归档（会话卡含系统提示词噪音，与 scan_files 一致）
    for f in glob.glob(os.path.join(BRAIN, '知识', '*.md')) + glob.glob(os.path.join(BRAIN, '连续性', '未归档', '*.md')):
        try:
            txt = open(f, encoding='utf-8').read()[-6000:]
        except Exception:
            continue
        for m in pat.finditer(txt):
            nm = m.group(0)
            if nm in wl or nm in ('思维碰撞引擎', '知识库子项目', '清单外疑似项目', '字幕提取工具', '智能体图记忆引擎', '及量化和推理引擎', '导入小助手', '导入小助手项目', '读取小助手'):
                continue
            if any(w in nm for w in ('你我他的个所有内等重启')):
                continue
            suspects.add(nm)
    return list(suspects)[:8]

def init_edges(syn, nodes):
    # v2：抑制突触——疑似项目名对白名单实体发抑制信号（幻觉在神经层面被压住）
    wl = load_whitelist()
    for s in find_suspects():
        nodes.setdefault(s, {})
        for e in list(wl)[:6]:
            key = k(s, e)
            if key not in syn['edges']:
                syn['edges'][key] = {'w': -0.5, 'acts': 0, 'last_act': '', 'inh': True}
    # 2026-11-25 修：真突触（synapses.jsonl，经质量门）也进网络——
    # 之前只从候选 json 初始化，思维碰撞发现的真突触进不了神经网络（写≠读）
    try:
        for _line in open(os.path.join(BRAIN, '突触', 'synapses.jsonl'), encoding='utf-8'):
            _line = _line.strip()
            if not _line:
                continue
            try:
                _d = json.loads(_line)
            except Exception:
                continue
            _a, _b = str(_d.get('from', '')), str(_d.get('to', ''))
            if not _a or not _b or (_a not in nodes and _b not in nodes):
                continue
            _key = k(_a, _b)
            _w = min(0.9, 0.3 + int(_d.get('count', 2)) * 0.03)  # 真突触权重高于候选
            # 2026-11-28 修（本轮机制核查）：floor = 证据底线。
            #   旧写法里 count=2 的边 w=0.36，被下一次全图衰减乘成 0.349 < THR=0.35，
            #   于是「自己写的三段论述验过的边」每次都恰好掉在阈值外面——不是知识弱，是算术。
            #   floor 只记证据给的值，衰减可以把 w 压到 floor 为止，压不穿。
            #   last_act 记证据日期（笔记写下的那天算被用过一次），免得刚出生的边当天就被当陈旧。
            _ev = str(_d.get('at', ''))[:10]
            if _key not in syn['edges']:
                syn['edges'][_key] = {'w': round(_w, 3), 'acts': 0, 'last_act': _ev,
                                       'floor': round(_w, 3), 'src': 'knowledge'}
            else:
                # 2026-11-27 修：真突触是「已验证共现」，权重不该被随机学习留下的低值挡住
                _e = syn['edges'][_key]
                if not _e.get('inh'):
                    # 2026-11-28 修（判据 192）：floor 跟着证据双向走，不再只取 max。
                    #   只升不降的 floor ＝ 证据被收回后还挂着「已验证」的牌子。
                    #   没有学习痕迹（acts==0）的边，权重就是证据权重；有学习痕迹的保留抬升。
                    _e['floor'] = round(_w, 3)
                    if int(_e.get('acts', 0) or 0) == 0:
                        _e['w'] = round(_w, 3)
                    elif _e['w'] < _w:
                        _e['w'] = round(_w, 3)
    except FileNotFoundError:
        pass
    # 从候选突触 json 初始化权重（cooccur 归一化）
    for c in glob.glob(os.path.join(BRAIN, '突触', '候选-*.json')):
        try:
            cands = json.load(open(c, encoding='utf-8'))
        except Exception:
            continue
        for it in cands[-40:]:
            a, b = it['from'], it['to']
            if a not in nodes and b not in nodes:
                continue
            key = k(a, b)
            w = min(0.8, 0.2 + it['count'] * 0.02)
            if key not in syn['edges']:
                syn['edges'][key] = {'w': round(w, 3), 'acts': 0, 'last_act': '', 'src': 'knowledge'}

def step(syn, nodes, seeds):
    act = {n: 0.0 for n in nodes}
    for s in seeds:
        if s in act:
            act[s] = 1.0
    fired, ref = [], {}
    for _ in range(3):  # 3 轮传播
        wave = []
        for a, av in act.items():
            if av >= THR and ref.get(a, 0) <= 0:
                wave.append((a, av))
        if not wave:
            break
        wave.sort(key=lambda x: -x[1])
        wave = wave[:TOPK]  # 胜者通吃
        fired.extend(a for a, _ in wave if a not in fired)
        fired_set = set(wave[0] for wave in [])  # placeholder replaced below
        for a, av in wave:
            ref[a] = REF
        for a, av in wave:
            for key, e in syn['edges'].items():
                x, y = key.split('||')
                o = y if x == a else (x if y == a else None)
                if o is None or o not in act:
                    continue
                act[o] = act.get(o, 0) + av * e['w']  # 幅度×权重（负权=抑制）
        # 侧抑制：胜者通吃后，未发放节点被压制（同区竞争，稀疏编码）
        winners = {a for a, _ in wave}
        for n in act:
            if n not in winners:
                act[n] *= 0.3
        for n in act:
            act[n] *= 0.6  # 衰减
            ref[n] = ref.get(n, 0) - 1
    return fired, act

def plasticity(syn, fired, today):
    # 赫布学习：共同发放的连在一起
    for i in range(len(fired)):
        for j in range(i + 1, len(fired)):
            key = k(fired[i], fired[j])
            e = syn['edges'].setdefault(key, {'w': 0.1, 'acts': 0, 'last_act': ''})
            e['w'] = min(1.0, e['w'] + ETA)
            e['acts'] += 1
            e['last_act'] = today
            if e['acts'] >= 3:
                e['w'] = min(1.0, e['w'] + 0.1)  # LTP
    # 用进废退：全图衰减，弱边剪除；LTD：今日只被路过一次的兴奋边弱化
    # 2026-11-28 修：衰减按「天」算，不按「跑一次」算。
    #   旧写法每跑一次脚本全图 ×0.97，一天跑 N 次就衰减 N 次；实测 638 条 last_act='' 的边
    #   （多数来自候选/随机学习）被反复乘，任何不靠 init_edges 兜底的边都必然塌到阈值下。
    #   用进废退是时间的函数，不是调用次数的函数。
    _do_global = syn.get('last_decay', '') != today
    # 2026-11-28 用户定：「知识层尽量不衰减，衰减≈降智」。
    #   进来说明：知识边（真突触/候选共现）的强弱应当只由「证据次数 count」决定，
    #   不由「多少天没人提」决定。时间衰减只留给随机游走学出来的行为边。
    #   代价与护栏：知识边不再自然消失 → 权重必须随时能对回证据（floor=0.3+0.03*count），
    #   所以凡是 src='knowledge' 的边，w 一律不低于 floor，且永不被删除。
    _kept = 0
    for key in list(syn['edges'].keys()):
        e = syn['edges'][key]
        if e.get('src') == 'knowledge' and not e.get('inh'):
            e['w'] = round(max(e.get('w', 0), e.get('floor', 0)), 3)
            _kept += 1
            continue
        if e['last_act'] == today:
            if e['acts'] == 1 and e['w'] > 0 and not e.get('inh'):
                e['w'] = round(e['w'] - 0.05, 3)
        elif _do_global:
            e['w'] = round(e['w'] * DECAY, 3)
            if e.get('floor') and not e.get('inh'):
                e['w'] = max(e['w'], e['floor'])      # 证据底线压不穿
            if e['last_act'] and (datetime.date.today() - datetime.date.fromisoformat(e['last_act'])).days >= 30 and abs(e['w']) < 0.05:
                del syn['edges'][key]
    if _do_global:
        syn['last_decay'] = today
    return syn

def main():
    today = datetime.date.today().isoformat()
    nodes = load_nodes()
    syn = load_syn()
    init_edges(syn, nodes)
    # 种子：白名单实体 + 随机概念
    wl = [n for n in nodes if n in load_whitelist()]
    seeds = random.sample(wl, min(3, len(wl))) + random.sample(list(nodes), min(2, max(0, len(nodes) - len(wl))))
    fired, act = step(syn, nodes, seeds)
    syn = plasticity(syn, fired, today)
    syn['last'] = today
    json.dump(syn, open(SYN, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    with open(FLOW + today + '.md', 'w', encoding='utf-8') as f:
        f.write('# 神经思维流（%s）\n\n' % today)
        f.write('发放序列：' + ' → '.join(fired[:20]) + '\n\n')
        f.write('边数：%d（其中新增强化 %d 条）\n' % (len(syn['edges']), sum(1 for e in syn['edges'].values() if e['last_act'] == today)))
    visualize(syn, nodes, fired, today)
    print(json.dumps({'节点': len(nodes), '边': len(syn['edges']), '发放': len(fired), '路径': ' → '.join(fired[:12])}, ensure_ascii=False))

def visualize(syn, nodes, fired, today):
    """思维流可视化：SVG 图（节点=圆按脑区着色，边=线粗∝权重，抑制=红虚线，发放路径=高亮折线）。"""
    import math as _m  # 2026-11-25 恢复：清理脚本误删（math 别名）

    used = [n for n in nodes if any(n in k for k in syn['edges'])]
    groups = {}
    for n in used:
        groups.setdefault(region_of(n), []).append(n)
    pos = {}
    order = list(groups.keys())
    for gi, gname in enumerate(order):
        members = groups[gname]
        base_ang = gi * (360.0 / len(order))
        for mi, m in enumerate(members):
            ang = _m.radians(base_ang + mi * (min(50, 360.0 / max(1, len(members)))))
            pos[m] = (400 + 300 * _m.cos(ang), 300 + 300 * _m.sin(ang))
    lines = []
    for key, e in syn['edges'].items():
        a, b = key.split('||')
        if a not in pos or b not in pos or abs(e['w']) < 0.05:
            continue
        x1, y1 = pos[a]; x2, y2 = pos[b]
        width = 0.8 + abs(e['w']) * 5
        color = '#e64553' if e['w'] < 0 else '#8c8c8c'
        dash = ' stroke-dasharray="5,4"' if e['w'] < 0 else ''
        lines.append('<line x1="%.0f" y1="%.0f" x2="%.0f" y2="%.0f" stroke="%s" stroke-width="%.2f"%s/>' % (x1, y1, x2, y2, color, width, dash))
    pts = []
    for n in fired[:24]:
        if n in pos:
            pts.append('<circle cx="%.0f" cy="%.0f" r="13" fill="%s" stroke="#111" stroke-width="2"/><text x="%.0f" y="%.0f" font-size="9" text-anchor="middle" fill="#111">%s</text>' % (pos[n][0], pos[n][1], REGION_COLOR.get(region_of(n), '#888'), pos[n][0], pos[n][1] + 3, n[:8]))
    html = ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>思维流 %s</title></head><body style="background:#fafafa">'
            '<h2 style="font-family:sans-serif">德缪哥矩阵 · 思维流 %s</h2>'
            '<svg width="800" height="600" style="background:white;border:1px solid #ddd">%s%s</svg>'
            '<p style="font-family:sans-serif;font-size:12px;color:#666">圆=概念节点（按脑区着色）；线粗=突触权重；红虚线=抑制；深色圆=今日发放路径。发放序列：%s</p>'
            '</body></html>') % (today, today, ''.join(lines), ''.join(pts), ' → '.join(fired[:24]))
    open(FLOW + today + '.html', 'w', encoding='utf-8').write(html)

if __name__ == '__main__':
    main()
