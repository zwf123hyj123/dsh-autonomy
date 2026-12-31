#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pinyin_ime_final.py — 矩阵输入法（带声调）：拼音→字（字表+词库+Viterbi+big3 LM）"""
import os, re, math, pickle, json
import torch, torch.nn as nn
from pypinyin import lazy_pinyin, Style

_HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(_HERE, 'pinyin_ime_cache.pkl')
TONE = os.path.join(_HERE, 'pinyin_tone_data5.pkl')
LM_PATH = os.path.join(_HERE, 'char_lm_transformer_big3.pt')

_DATA = None
_LEX = None
_v2i = None


def _load():
    global _DATA, _LEX
    if _DATA is not None:
        return _DATA, _LEX
    uni, bi, _ = pickle.load(open(CACHE, 'rb'))
    td = pickle.load(open(TONE, 'rb'))
    _DATA = (uni, bi, td['py2chars_tone'])
    _LEX = td['lex_tone']
    return _DATA, _LEX


def _sin_pe(maxlen, d):
    pe = torch.zeros(maxlen, d); pos = torch.arange(maxlen).unsqueeze(1)
    div = torch.exp(torch.arange(0, d, 2) * -(math.log(10000.0) / d))
    pe[:, 0::2] = torch.sin(pos * div); pe[:, 1::2] = torch.cos(pos * div)
    return pe


class Block(nn.Module):
    def __init__(s, d, h, ff):
        super().__init__(); s.ln1 = nn.LayerNorm(d); s.attn = nn.MultiheadAttention(d, h, batch_first=True, dropout=0.1)
        s.ln2 = nn.LayerNorm(d); s.mlp = nn.Sequential(nn.Linear(d, ff), nn.GELU(), nn.Linear(ff, d), nn.Dropout(0.1))
    def forward(s, x, mask):
        y = s.ln1(x); a, _ = s.attn(y, y, y, attn_mask=mask, need_weights=False); x = x + a
        x = x + s.mlp(s.ln2(x)); return x


class TLM(nn.Module):
    def __init__(s, V, d=384, h=6, L=6, ff=1024):
        super().__init__(); s.emb = nn.Embedding(V, d); s.register_buffer('pe', _sin_pe(1024, d))
        s.blocks = nn.ModuleList([Block(d, h, ff) for _ in range(L)]); s.lnf = nn.LayerNorm(d); s.head = nn.Linear(d, V)
    def forward(s, x):
        T = x.size(1); x = s.emb(x) + s.pe[:T].unsqueeze(0)
        mask = torch.triu(torch.ones(T, T, dtype=torch.bool, device=x.device), diagonal=1)
        for b in s.blocks: x = b(x, mask)
        return s.head(s.lnf(x))


_m = None


def _model():
    global _m, _v2i
    if _m is None:
        ck = torch.load(LM_PATH, map_location='cpu', weights_only=False)
        vocab = ck['vocab']; cfg = ck['config']
        _v2i = {c: i for i, c in enumerate(vocab)}
        _m = TLM(len(vocab), **cfg)
        _m.load_state_dict(ck['state']); _m.eval()
    return _m


_PREV = ''


def reset_context():
    global _PREV
    _PREV = ''


def lm_score_ctx(prefix, text):
    m = _model()
    p = [_v2i.get(c, 0) for c in prefix]
    t = [_v2i.get(c, 0) for c in text]
    ids = (p + t)[:512]
    n0 = min(len(p), len(ids) - 1)
    if len(ids) < 2:
        return 0.0
    with torch.no_grad():
        out = m(torch.tensor([ids[:-1]])).log_softmax(-1)
    lp = out[0].gather(1, torch.tensor(ids[1:]).unsqueeze(-1)).squeeze(-1)
    seg = lp[n0 - 1:] if n0 > 0 else lp
    return seg.mean().item() if len(seg) else 0.0


def lm_score(text):
    m = _model()
    ids = [_v2i.get(c, 0) for c in text][:512]
    if len(ids) < 2: return 0.0
    with torch.no_grad():
        out = m(torch.tensor([ids[:-1]])).log_softmax(-1)
        return out[0].gather(1, torch.tensor(ids[1:]).unsqueeze(-1)).squeeze(-1).mean().item()


def _cands(pys, i, data, lex, k=40):
    uni, bi, py2chars = data
    s = pys[i]
    if s in py2chars:
        cs = sorted(py2chars[s], key=lambda c: -uni.get(c, 0))[:k]
        out = [(c, 0.0) for c in cs]
    else:
        out = [(s, 0.0)]
    for L in range(2, 6):
        if i + L <= len(pys):
            out.extend(lex.get(tuple(pys[i:i + L]), []))
    return out


def decode_beam(pys, data, lex, K=100):
    uni, bi, py2chars = data
    n = len(pys); states = {0: [(0.0, '', '')]}
    for i in range(n):
        if i not in states: continue
        for (sc0, text, last) in states[i]:
            for (w, wf) in _cands(pys, i, data, lex):
                L = len(w)
                if i + L > n: continue
                sc = sc0; prev = last
                for ch in w:
                    sc += math.log(uni.get(ch, 0) + 1)
                    if prev:
                        pr = (bi.get(prev + ch, 0) + 0.05) / (uni.get(prev, 1) + 1.0)
                        sc += math.log(pr)
                    prev = ch
                if L > 1: sc += 0.2 * math.log(wf + 1)
                states.setdefault(i + L, []).append((sc, text + w, w[-1]))
        for j in list(states):
            states[j].sort(key=lambda x: -x[0]); states[j] = states[j][:K]
    c = states.get(n, [])
    if not c: return ['']
    return [(t, s) for s, t, _ in c]


_ERRATA = os.path.join(_HERE, '错误本.json')
_errata_cache = None


def _errata():
    global _errata_cache
    if _errata_cache is None:
        try:
            _errata_cache = json.load(open(_ERRATA, encoding='utf-8'))
        except Exception:
            _errata_cache = {}
    return _errata_cache


def add_error(piny, text):
    d = _errata()
    d[' '.join(piny.split())] = text
    json.dump(d, open(_ERRATA, 'w', encoding='utf-8'), ensure_ascii=False)


def pinyin_to_text(s, K=300, lam=5.0):
    global _PREV
    data, lex = _load()
    pys = [x for x in str(s).split() if x]
    if not pys: return ''
    _ek = ' '.join(pys)
    if _ek in _errata():
        global _PREV
        _out = _errata()[_ek]
        _PREV = (_PREV + _out)[-200:]
        return _out
    cands = decode_beam(pys, data, lex, K=K)
    if len(cands) > 1:
        if _PREV:
            best = max(cands, key=lambda x: x[1] / max(1, len(x[0])) + lam * lm_score_ctx(_PREV, x[0]))
        else:
            best = max(cands, key=lambda x: x[1] / max(1, len(x[0])) + lam * lm_score(x[0]))
        out = best[0]
    else:
        out = cands[0][0] if isinstance(cands[0], tuple) else cands[0]
    _PREV = (_PREV + out)[-200:]
    return out


def text_to_pinyin(text):
    return ' '.join(lazy_pinyin(text, style=Style.TONE3))


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1: print(pinyin_to_text(' '.join(sys.argv[1:])))
