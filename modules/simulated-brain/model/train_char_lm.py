#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用字符级 Transformer LM 训练脚本（无任何具体语料/数据）。
用法: python3 train_char_lm.py corpus.txt out.pt [steps]
结构: 6 层 d384 / 6 头 / FF1024 / 正弦位置编码 / 上下文 128。
"""
import sys, math, time
import torch, torch.nn as nn

def sin_pe(maxlen, d):
    pe = torch.zeros(maxlen, d); pos = torch.arange(maxlen).unsqueeze(1)
    div = torch.exp(torch.arange(0, d, 2) * -(math.log(10000.0) / d))
    pe[:, 0::2] = torch.sin(pos * div); pe[:, 1::2] = torch.cos(pos * div)
    return pe

class Block(nn.Module):
    def __init__(s, d, h, ff):
        super().__init__(); s.ln1 = nn.LayerNorm(d)
        s.attn = nn.MultiheadAttention(d, h, batch_first=True, dropout=0.1)
        s.ln2 = nn.LayerNorm(d)
        s.mlp = nn.Sequential(nn.Linear(d, ff), nn.GELU(), nn.Linear(ff, d), nn.Dropout(0.1))
    def forward(s, x, mask):
        y = s.ln1(x); a, _ = s.attn(y, y, y, attn_mask=mask, need_weights=False); x = x + a
        return x + s.mlp(s.ln2(x))

class TLM(nn.Module):
    def __init__(s, V, d=384, h=6, L=6, ff=1024):
        super().__init__(); s.emb = nn.Embedding(V, d)
        s.register_buffer('pe', sin_pe(1024, d))
        s.blocks = nn.ModuleList([Block(d, h, ff) for _ in range(L)])
        s.lnf = nn.LayerNorm(d); s.head = nn.Linear(d, V)
    def forward(s, x):
        T = x.size(1); x = s.emb(x) + s.pe[:T].unsqueeze(0)
        mask = torch.triu(torch.ones(T, T, dtype=torch.bool, device=x.device), diagonal=1)
        for b in s.blocks: x = b(x, mask)
        return s.head(s.lnf(x))

def main():
    text = open(sys.argv[1], encoding='utf-8').read()
    out = sys.argv[2] if len(sys.argv) > 2 else 'char_lm.pt'
    steps = int(sys.argv[3]) if len(sys.argv) > 3 else 8000
    vocab = sorted(set(text)); v2i = {c: i for i, c in enumerate(vocab)}; V = len(vocab)
    ids = torch.tensor([v2i[c] for c in text], dtype=torch.long); n = len(ids)
    dev = 'cuda' if torch.cuda.is_available() else 'cpu'
    m = TLM(V).to(dev); opt = torch.optim.AdamW(m.parameters(), lr=1e-4)
    lf = nn.CrossEntropyLoss(); L = 128; B = 32; t0 = time.time()
    for step in range(1, steps + 1):
        ii = torch.randint(0, n - L - 1, (B,)).tolist()
        x = torch.stack([ids[i:i+L] for i in ii]).to(dev)
        y = torch.stack([ids[i+1:i+L+1] for i in ii]).to(dev)
        loss = lf(m(x).reshape(-1, V), y.reshape(-1))
        opt.zero_grad(); loss.backward()
        torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step()
        if step % 1000 == 0: print('step', step, 'loss', round(loss.item(), 3), 'sec', round(time.time()-t0))
    torch.save({'vocab': vocab, 'config': {'d': 384, 'h': 6, 'L': 6, 'ff': 1024}, 'state': m.state_dict()}, out)
    print('saved', out)

if __name__ == '__main__':
    main()
