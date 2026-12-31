#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Matrix-owned voice: pure local char GPT inference. No teacher / external model calls."""
import os,sys,json,pickle,random,argparse
import torch
sys.path.insert(0,'/home/yiyi/workspace/matrix-cortex/autopilot')
from train_matrix_gen import TinyGPT
BASE='/opt/matrix/德缪哥矩阵'
Q='\ue001'; CTX='\ue004'; A='\ue002'; END='\ue003'
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('q',nargs='?',default=''); ap.add_argument('--temp',type=float,default=0.35); ap.add_argument('--k',type=int,default=5); ap.add_argument('--maxnew',type=int,default=140); ap.add_argument('--seed',type=int,default=1); ap.add_argument('--model',default=os.environ.get('MATRIX_OWN_MODEL','native-gen-v9')); ap.add_argument('--device',default='auto'); a=ap.parse_args()
    model_dir=a.model if os.path.isabs(a.model) else os.path.join(BASE,'model',a.model)
    v=pickle.load(open(os.path.join(model_dir,'vocab.pkl'),'rb')); itos=v['itos']; stoi=v['stoi']
    ck=torch.load(os.path.join(model_dir,'matrix_gen.pt'),map_location='cpu',weights_only=True); cfg=ck['config']
    dev='cpu'
    if a.device!='cpu' and torch.cuda.is_available():
        try:
            free,total=torch.cuda.mem_get_info(); dev='cuda' if a.device=='cuda' or free>3_500*1024*1024 else 'cpu'
        except Exception: dev='cpu'
    m=TinyGPT(cfg['vocab'],cfg['block'],cfg['d'],cfg['nh'],cfg['nl']); m.load_state_dict(ck['model']); m.to(dev).eval()
    q=(a.q.strip() or sys.stdin.read().strip()); p=Q+q[:100]+CTX+A; ids=[stoi.get(c,0) for c in p]
    random.seed(a.seed); x=torch.tensor(ids,dtype=torch.long,device=dev)[None]; out=[]
    with torch.no_grad():
        for _ in range(a.maxnew):
            lg=m(x[:,-cfg['block']:])[:,-1,:]/a.temp
            for t in set(out):
                if out.count(t)>1: lg[0,t]/=1.25
            vals,ix=torch.topk(lg,a.k); probs=torch.softmax(vals,-1); nid=int(ix[0,torch.multinomial(probs,1)].item())
            if nid==stoi.get(END): break
            out.append(nid); x=torch.cat([x,torch.tensor([[nid]],dtype=torch.long,device=dev)],1)
    print(''.join(itos[i] for i in out).strip())
if __name__=='__main__': main()
