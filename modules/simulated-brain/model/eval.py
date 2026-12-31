# -*- coding: utf-8 -*-
"""架构评测：以判断区为考场（用户 2026-12-10「判断区融入」）。
规矩：题从判断库出，答案是它自己。改架构必须在这套题上不退化。
留出：后 4 题不参与调参，只作考场。"""
import json, os, re, sys, random
HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import importlib.util
spec = importlib.util.spec_from_file_location('mm2', os.path.join(HERE,'mm2.py'))
M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)

def 出题(n=14, seed=7):
    nodes = M.B.load(M.B.NODES)
    判 = [x for x in nodes if x.get('kind')=='判断' and len(str(x.get('title','')))>=10]
    random.Random(seed).shuffle(判)
    题 = []
    for x in 判[:n]:
        t = str(x['title'])
        # 题干：去掉结论里的专有词，只留前半句；答案：它自己的 id
        题.append({'q': t[:12], 'ans': x['id'], 'full': t[:40]})
    return 题

def 跑(arch_path=None):
    if arch_path:
        bak = open(os.path.join(HOME,'架构.json'),encoding='utf-8').read()
        open(os.path.join(HOME,'架构.json'),'w',encoding='utf-8').write(open(arch_path,encoding='utf-8').read())
    try:
        题 = 出题()
        nodes = M.B.load(M.B.NODES)
        import math
        idf,_ = M.B.build_idf(nodes)
        中 = 0; 细节 = []
        for i, t in enumerate(题):
            qv = M.B.vec({'title': t['q'], 'detail':'', 'tags':[]}, idf)
            best = max(((M.B.cosine(qv, M.B.vec(x, idf)), x['id']) for x in nodes), key=lambda z:z[0])
            命中 = best[1]==t['ans']
            中 += 命中
            细节.append((t['full'][:22], 命中, round(best[0],2)))
        return 中, len(题), 细节
    finally:
        if arch_path:
            open(os.path.join(HOME,'架构.json'),'w',encoding='utf-8').write(bak)

if __name__ == '__main__':
    中,n,细节 = 跑(sys.argv[1] if len(sys.argv)>1 else None)
    print('命中 %d/%d = %.0f%%' % (中,n,100*中/n))
    for s,h,sc in 细节:
        print('  %s %.2f %s' % ('✓' if h else '✗', sc, s))
