#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 查.py — 关键词检索（二元组打分），不依赖本地模型。
import os, sys, json, re, math

BRAIN = os.environ.get('BRAIN_ROOT', '/root/workspace/记忆档案')
IDX = os.path.join(BRAIN, '知识', '.index.json')

def grams(text):
    t = re.sub(r'[^\u4e00-\u9fa5A-Za-z0-9]+', ' ', text)
    out = set()
    for w in t.split():
        w = w.lower()
        if len(w) >= 2: out.add(w)
        for i in range(len(w) - 1): out.add(w[i:i+2])
    return out

def main():
    q = ' '.join(sys.argv[1:]) or '情报'
    idx = json.load(open(IDX, encoding='utf-8'))
    docs, post = idx['docs'], idx['post']
    score = {}
    for g in grams(q):
        for d in post.get(g, []):
            score[d] = score.get(d, 0) + 1
    if not score:
        print('没命中'); return
    n = len(docs)
    ranked = sorted(score.items(), key=lambda kv: -kv[1])[:8]
    for d, s in ranked:
        doc = docs[d]
        idf = math.log(1 + n / (1 + len(post.get(next(iter(grams(q))), []))))
        print('%-4d %-52s %s' % (s, doc['path'], doc['title'][:40]))

if __name__ == '__main__':
    main()
