# -*- coding: utf-8 -*-
"""模型通道（内部实验，不发布）。
三级：本机 ollama → 云端 coarena → 云端 modelscope。任何一级出字即返回。
mock 模式：MM_MOCK=1 时不联网，返回固定样例，用于离线自测。
"""
import json, os, time, urllib.request

OLLAMA = "http://127.0.0.1:11436/api/generate"
OLLAMA_CHAT = "http://127.0.0.1:11436/api/chat"
OLLAMA_MODEL = os.environ.get("MM_LOCAL_MODEL", "qwen2.5:3b-instruct")
_PICKED = None
def _pick_model():
    """环境变量指定优先；否则本机有更强的 7b 就用 7b，没有就 3b。"""
    global _PICKED
    if _PICKED: return _PICKED
    if os.environ.get("MM_LOCAL_MODEL"):
        _PICKED = os.environ["MM_LOCAL_MODEL"]; return _PICKED
    try:
        with urllib.request.urlopen("http://127.0.0.1:11436/api/tags", timeout=2) as r:
            names = [x.get("name", "") for x in json.loads(r.read().decode("utf-8", "ignore")).get("models", [])]
        for c in ("qwen2.5:7b-instruct", "qwen2.5:3b-instruct"):
            if c in names:
                _PICKED = c; return c
    except Exception:
        pass
    _PICKED = OLLAMA_MODEL; return _PICKED
KEYS = os.environ.get("MATRIX_KEYS") or ("/opt/matrix/.secrets" if os.path.isdir("/opt/matrix/.secrets") else "/root/.dsh/secrets")

def _post(url, payload, headers=None, timeout=120):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))

def _key(name):
    p = os.path.join(KEYS, name)
    return open(p).read().strip() if os.path.exists(p) else ""

def ask(prompt, system="", max_tokens=400, temp=0.6):
    """返回 (文本, 元信息 dict)。空文本视为失败，继续下一级。"""
    meta = {"tries": [], "t0": time.time()}
    if os.environ.get("MM_MOCK") == "1":
        return ("【mock】这是离线样例：模型只出候选，判断归矩阵。", {"mock": True, "tries": [("mock", 0)]})

    # 1) 本机 ollama（优先 /api/chat：instruct 模型需要真正的 system/user 消息，
    #    之前把 system+prompt 拼成一段喂 /api/generate，模型常听不懂人话）
    try:
        t = time.time()
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        r = _post(OLLAMA_CHAT, {"model": _pick_model(), "messages": msgs,
                                "stream": False, "keep_alive": os.environ.get("MM_KEEP_ALIVE", "30m"),
                                "options": {"num_predict": max_tokens, "temperature": temp}})
        out = ((r.get("message") or {}).get("content") or r.get("response") or "").strip()
        meta["tries"].append(("ollama-chat", round(time.time() - t, 1)))
        if out: return out, meta
    except Exception as e:
        meta["tries"].append(("ollama-chat", type(e).__name__))
    # 1b) 退回 /api/generate
    try:
        t = time.time()
        r = _post(OLLAMA, {"model": _pick_model(), "prompt": (system + "\n\n" + prompt).strip(),
                           "stream": False, "keep_alive": os.environ.get("MM_KEEP_ALIVE", "30m"),
                           "options": {"num_predict": max_tokens, "temperature": temp}})
        out = (r.get("response") or "").strip()
        meta["tries"].append(("ollama", round(time.time() - t, 1)))
        if out: return out, meta
    except Exception as e:
        meta["tries"].append(("ollama", type(e).__name__))

    # 2) coarena（anthropic-messages）
    k = _key("coa.key")
    if k:
        try:
            t = time.time()
            r = _post("https://coarena.ai/api/v1/messages",
                      {"model": "deepseek-v4-1-flash-1017", "max_tokens": max(max_tokens, 200),
                       "system": system, "messages": [{"role": "user", "content": prompt}]},
                      {"x-api-key": k, "anthropic-version": "2023-06-01"})
            out = "".join(b.get("text", "") for b in r.get("content", []) if isinstance(b, dict)).strip()
            meta["tries"].append(("coarena", round(time.time() - t, 1)))
            if out: return out, meta
        except Exception as e:
            meta["tries"].append(("coarena", type(e).__name__))

    # 3) modelscope（openai-completions 兼容）
    k = _key("modelscope.key")
    if k:
        try:
            t = time.time()
            r = _post("https://api-inference.modelscope.cn/v1/chat/completions",
                      {"model": "deepseek-ai/DeepSeek-V4.1-Flash-1017", "max_tokens": max(max_tokens, 200),
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]},
                      {"Authorization": "Bearer " + k})
            out = (r.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
            meta["tries"].append(("modelscope", round(time.time() - t, 1)))
            if out: return out, meta
        except Exception as e:
            meta["tries"].append(("modelscope", type(e).__name__))

    meta["elapsed"] = round(time.time() - meta["t0"], 1)
    return "", meta
