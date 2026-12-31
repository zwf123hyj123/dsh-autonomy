#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""状态所有权 —— 模型版矩阵的唯一读写入口。

  脚本版的病根不是文件多，是「十一个脚本各自读写同一份 nodes.jsonl」：
  谁最后写谁赢，没有锁、没有校验、没有中间态，出了错也不知道是谁写的。

  规矩（三条，写死在代码里，不写在文档里）：
  ① 任何脚本不许直接 open('nodes.jsonl','w')，只能走 store.save()
  ② 一次改动 = load → 改 → 校验 → 临时文件 → rename（原子）
  ③ 每次写都记一条 store.log：几点、谁、去重前后条数、增删各几
"""
import json, os, tempfile, time, datetime, fcntl

M = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODES = os.path.join(M, 'nodes.jsonl')
EDGES = os.path.join(M, 'edges.jsonl')
LOGF = os.path.join(M, 'store.log')


def _read(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding='utf-8') as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception as e:
                raise ValueError(f'{os.path.basename(path)} 第 {i} 行不是合法 JSON：{e}')
    return out


def load(kind='nodes'):
    p = NODES if kind == 'nodes' else EDGES
    return _read(p)


def _atomic_write(path, rows):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix='.tmp-', suffix='.jsonl')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + '\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)          # 原子替换：要么旧的全在，要么新的全在
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def save(rows, kind='nodes', who='unknown', note=''):
    """唯一允许的写入口。必须在写之前自己校验过 rows。"""
    p = NODES if kind == 'nodes' else EDGES
    key = 'id' if kind == 'nodes' else None
    before = len(_read(p))
    # 校验 ① id 不能重复（nodes）
    if key:
        ids = [r.get(key) for r in rows]
        if None in ids:
            raise ValueError(f'{who}: 有节点缺 id，拒绝写入')
        if len(set(ids)) != len(ids):
            dup = [x for x in set(ids) if ids.count(x) > 1]
            raise ValueError(f'{who}: id 重复 {dup[:3]}，拒绝写入')
    # 校验 ② 不许一次减少超过 20%（防止误清空）
    if before and len(rows) < before * 0.8:
        raise ValueError(f'{who}: 条数 {before}→{len(rows)} 掉了超过 20%，拒绝写入')
    _atomic_write(p, rows)
    rec = dict(ts=datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
               who=who, kind=kind, before=before, after=len(rows),
               delta=len(rows) - before, note=note)
    with open(LOGF, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    return rec


def audit(n=10):
    if not os.path.exists(LOGF):
        return []
    rows = [json.loads(l) for l in open(LOGF, encoding='utf-8') if l.strip()]
    return rows[-n:]


if __name__ == '__main__':
    import sys
    a = sys.argv[1:] or ['audit']
    if a[0] == 'audit':
        for r in audit(20):
            print(f'{r["ts"]}  {r["who"]:16s} {r["kind"]:6s} {r["before"]}→{r["after"]} ({r["delta"]:+d})  {r["note"]}')
    elif a[0] == 'stat':
        ns = load('nodes'); es = load('edges')
        print(f'nodes {len(ns)}  edges {len(es)}')
        dup = len(ns) - len({x.get("id") for x in ns})
        print(f'id 重复 {dup} 条' + ('  ← 有脏数据' if dup else '  ← 干净'))
