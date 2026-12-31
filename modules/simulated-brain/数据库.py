#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数据库.py — 矩阵 ↔ SQLite 双向互传

export : 本地 json/jsonl → SQLite
import : SQLite → 本地 json/jsonl（全量覆盖）
status : 看两边条数

用法:
  python3 数据库.py export  --db matrix.db --data ./data --ime ./ime --synapse ./突触
  python3 数据库.py import  --db matrix.db --data ./data --ime ./ime --synapse ./突触
  python3 数据库.py status  --db matrix.db --data ./data
"""
import argparse, json, os, sqlite3, sys


def _rows(path):
    if not os.path.exists(path): return []
    out = []
    for l in open(path, encoding='utf-8'):
        l = l.strip()
        if l: out.append(json.loads(l))
    return out


def _write_rows(path, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False) + '\n')


def _j(v): return json.dumps(v, ensure_ascii=False)


def _p(s, d=None):
    try: return json.loads(s) if s else d
    except Exception: return d


def export(db, data, ime, syn):
    con = sqlite3.connect(db); cur = con.cursor()
    cur.executescript('''
    CREATE TABLE IF NOT EXISTS nodes (
      id TEXT PRIMARY KEY, ts TEXT, kind TEXT, title TEXT, detail TEXT,
      artifact TEXT, status TEXT, tags TEXT, basis TEXT, author TEXT, weight REAL);
    CREATE TABLE IF NOT EXISTS edges (
      a TEXT, b TEXT, w REAL, why TEXT, ts TEXT);
    CREATE TABLE IF NOT EXISTS errata (pinyin TEXT PRIMARY KEY, text TEXT);
    CREATE TABLE IF NOT EXISTS synapses (k TEXT PRIMARY KEY, json TEXT);
    ''')
    cur.execute('DELETE FROM nodes'); cur.execute('DELETE FROM edges')
    cur.execute('DELETE FROM errata'); cur.execute('DELETE FROM synapses')
    n = 0
    for r in _rows(os.path.join(data, 'nodes.jsonl')):
        cur.execute('INSERT INTO nodes VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    (r.get('id'), r.get('ts'), r.get('kind'), r.get('title'), r.get('detail'),
                     r.get('artifact'), r.get('status'), _j(r.get('tags') or []),
                     _j(r.get('basis') or []), r.get('author'), r.get('weight')))
        n += 1
    e = 0
    for r in _rows(os.path.join(data, 'edges.jsonl')):
        cur.execute('INSERT INTO edges VALUES (?,?,?,?,?)',
                    (r.get('a'), r.get('b'), r.get('w'), r.get('why'), r.get('ts')))
        e += 1
    er = 0
    ep = os.path.join(ime, '错误本.json')
    if os.path.exists(ep):
        for k, v in json.load(open(ep, encoding='utf-8')).items():
            cur.execute('INSERT OR REPLACE INTO errata VALUES (?,?)', (k, v)); er += 1
    sy = 0
    sp = os.path.join(syn, 'synapses.json')
    if os.path.exists(sp):
        cur.execute('INSERT INTO synapses VALUES (?,?)', ('synapses', _j(json.load(open(sp, encoding='utf-8')))))
        sy = 1
    con.commit(); con.close()
    print('导出 nodes=%d edges=%d errata=%d synapses=%d → %s' % (n, e, er, sy, db))


def import_db(db, data, ime, syn):
    con = sqlite3.connect(db); cur = con.cursor()
    nodes = []
    for r in cur.execute('SELECT * FROM nodes'):
        nodes.append({'id': r[0], 'ts': r[1], 'kind': r[2], 'title': r[3], 'detail': r[4],
                      'artifact': r[5], 'status': r[6], 'tags': _p(r[7], []),
                      'basis': _p(r[8], []), 'author': r[9], 'weight': r[10]})
    _write_rows(os.path.join(data, 'nodes.jsonl'), nodes)
    edges = [{'a': r[0], 'b': r[1], 'w': r[2], 'why': r[3], 'ts': r[4]}
             for r in cur.execute('SELECT * FROM edges')]
    _write_rows(os.path.join(data, 'edges.jsonl'), edges)
    er = {r[0]: r[1] for r in cur.execute('SELECT * FROM errata')}
    if er:
        json.dump(er, open(os.path.join(ime, '错误本.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    sy = cur.execute('SELECT json FROM synapses WHERE k="synapses"').fetchone()
    if sy:
        os.makedirs(syn, exist_ok=True)
        json.dump(_p(sy[0], {}), open(os.path.join(syn, 'synapses.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    con.close()
    print('导入 nodes=%d edges=%d errata=%d synapses=%d' % (len(nodes), len(edges), len(er), 1 if sy else 0))


def status(db, data):
    con = sqlite3.connect(db); cur = con.cursor()
    try:
        db_n = cur.execute('SELECT count(*) FROM nodes').fetchone()[0]
        db_e = cur.execute('SELECT count(*) FROM edges').fetchone()[0]
    except Exception: db_n = db_e = -1
    print('db: nodes=%s edges=%s | local: nodes=%d edges=%d' % (
        db_n, db_e, len(_rows(os.path.join(data, 'nodes.jsonl'))), len(_rows(os.path.join(data, 'edges.jsonl')))))
    con.close()


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['export', 'import', 'status'])
    ap.add_argument('--db', default='matrix.db')
    ap.add_argument('--data', default='data')
    ap.add_argument('--ime', default='ime')
    ap.add_argument('--synapse', default='突触')
    a = ap.parse_args()
    if a.cmd == 'export': export(a.db, a.data, a.ime, a.synapse)
    elif a.cmd == 'import': import_db(a.db, a.data, a.ime, a.synapse)
    else: status(a.db, a.data)
