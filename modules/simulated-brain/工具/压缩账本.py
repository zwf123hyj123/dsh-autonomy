#!/usr/bin/env python3
"""压缩账本 v1 — 压缩体检器（2026-11-29 立）

来历：B 站捞到两个同题项目后落地：
  · dsh-lcm（zy-xyz/dsh-lcm）：摘要必须带 `(seq N)` 指针 + expand 才「可发现地可还原」。
  · dsh-live-compact（Tranquillitatis-Lab）：切前备份原文、备份失败就不切、切点地板=最新卡片。

本工具只读会话日志与 shadow 备份，不改任何东西。回答四问：
  1. 这次会话总共压了几刀？摘要里有没有指回原文的指针？
  2. 被压掉的字节，备份里读得回来吗（能读回 = 原文行按字面出现在备份里）？
  3. 备份的哈希自洽吗（raw-*.txt 与 meta.sha256 逐份复算）？
  4. 会话字节构成：工具结果/系统注入/助手/用户各占多少（可压候选有多大）。

用法：
  python3 压缩账本.py audit <session.v4.jsonl.zstd> [--shadow-dir DIR]
  python3 压缩账本.py audit --latest [N]
退出码：0 有数；3 读不到输入。
"""
import sys, os, json, re, glob, hashlib, subprocess, collections

SHADOW_ROOT = os.path.expanduser("~/.dsh/compaction-spine/shadow")
PTR_RE = re.compile(r"\((?:seq\s*(\d+))\)|\[seq\s*(\d+)\]")


def read_rows(path):
    if path.endswith(".zstd"):
        out = subprocess.run(["zstd", "-dc", path], capture_output=True, check=False)
        if out.returncode != 0:
            raise SystemExit(f"[3] 解压失败 {path}: {out.stderr[:200]!r}")
        raw = out.stdout.decode("utf-8", "replace")
    else:
        raw = open(path, encoding="utf-8", errors="replace").read()
    rows = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            pass
    return rows


def ev_text(ev):
    """取一条事件的纯文本：兼容 message.content / data.content 两种存法。"""
    d = ev.get("data") or {}
    blocks = []
    msg = d.get("message")
    if isinstance(msg, dict):
        blocks = msg.get("content") or []
    elif isinstance(d.get("content"), list):
        blocks = d["content"]
    parts = []
    for b in blocks:
        if isinstance(b, dict):
            if b.get("type") == "text" and b.get("text"):
                parts.append(b["text"])
            elif b.get("type") == "reasoning" and b.get("text"):
                parts.append(b["text"])
    return "".join(parts)


def summary_text(ev):
    blocks = (ev.get("data") or {}).get("summary") or []
    return "".join(b.get("text", "") for b in blocks if isinstance(b, dict))


def audit(session_path, shadow_dir=None):
    rows = read_rows(session_path)
    sid = os.path.basename(os.path.dirname(session_path))
    shadow_dir = shadow_dir or os.path.join(SHADOW_ROOT, sid)

    types = collections.Counter(r.get("type") for r in rows)
    share = collections.Counter()
    total = 0
    for r in rows:
        t = r.get("type") or ""
        if t in ("tool/result", "assistant/message", "user/message", "system/message"):
            n = len(ev_text(r))
            share[t] += n
            total += n

    sums = [r for r in rows if r.get("type") == "compaction/summary"]
    with_ptr = [r for r in sums if PTR_RE.search(summary_text(r))]
    sum_len = [len(summary_text(r)) for r in sums]

    # ── 备份审计 ──
    raws = glob.glob(os.path.join(shadow_dir, "raw-*.meta.json")) if os.path.isdir(shadow_dir) else []
    raw_ok = raw_bad = raw_bytes = 0
    for m in raws:
        try:
            j = json.load(open(m, encoding="utf-8"))
            b = open(m[: -len(".meta.json")], "rb").read()
        except Exception:
            raw_bad += 1
            continue
        raw_bytes += len(b)
        if hashlib.sha256(b).hexdigest() == j.get("sha256") and len(b) == j.get("bytes"):
            raw_ok += 1
        else:
            raw_bad += 1

    cuts = sorted(glob.glob(os.path.join(shadow_dir, "cut-*.txt"))) if os.path.isdir(shadow_dir) else []
    cut_bytes = sum(os.path.getsize(c) for c in cuts)

    # 字面还原：从每份 cut 里取最长的 3 行（>=40 字），看是否原样出现在会话事件文本里
    all_text = "\n".join(ev_text(r) for r in rows)
    probes = hit = 0
    for c in cuts:
        try:
            lines = sorted({l.strip() for l in open(c, encoding="utf-8", errors="replace")},
                           key=len, reverse=True)[:3]
        except Exception:
            continue
        for l in lines:
            if len(l) < 40:
                continue
            probes += 1
            if l in all_text:
                hit += 1

    return {
        "session": sid,
        "events": len(rows),
        "types": types.most_common(8),
        "text_bytes": total,
        "share_pct": {k: round(v * 100 / total, 1) for k, v in share.most_common()} if total else {},
        "compactions": len(sums),
        "summaries_with_seq_ptr": len(with_ptr),
        "summary_avg_chars": (sum(sum_len) // len(sum_len)) if sum_len else 0,
        "shadow_dir": shadow_dir,
        "shadow_exists": os.path.isdir(shadow_dir),
        "raw_backups": len(raws),
        "raw_hash_ok": raw_ok,
        "raw_hash_bad": raw_bad,
        "raw_bytes": raw_bytes,
        "cut_files": len(cuts),
        "cut_bytes": cut_bytes,
        "restore_probes": probes,
        "restore_literal_hits": hit,
    }


def build_line_index(rows):
    """行 -> 事件 seq（只收 >=40 字的行，避免短句撞车）。用于反推区间。"""
    idx = collections.defaultdict(list)
    for r in rows:
        seq = r.get("seq")
        if seq is None:
            continue
        for line in ev_text(r).splitlines():
            line = line.strip()
            if len(line) >= 40:
                idx[line].append(seq)
    return idx


def map_cuts(session_path, shadow_dir=None):
    """给每份 cut 备份找回它覆盖的事件 seq 区间 —— 回填缺失的 `(seq N)` 指针。

    口径（写死，便于复查）：
      · 刀口 = 与 cut 文件名毫秒时间戳最接近的 `compaction/start`（±5 秒内），取它的 seq；
      · 区间上界 = 刀口 seq；下界 = 备份里的原文行在日志中「不晚于刀口」的最后一次出现位置的最小值；
      · 匹配不到就写 null，不猜。
    """
    rows = read_rows(session_path)
    sid = os.path.basename(os.path.dirname(session_path))
    shadow_dir = shadow_dir or os.path.join(SHADOW_ROOT, sid)
    starts = sorted((r["time"], r["seq"]) for r in rows if r.get("type") == "compaction/start")
    idx = build_line_index(rows)

    def nearest_start(ms):
        if ms is None:
            return None
        best = min(starts, key=lambda x: abs(x[0] - ms), default=None)
        if best and abs(best[0] - ms) <= 5000:
            return best[1]
        return None

    out = []
    for c in sorted(glob.glob(os.path.join(shadow_dir, "cut-*.txt"))):
        base = os.path.basename(c)
        m = re.match(r"cut-(\d+)-([0-9a-f]+)\.txt$", base)
        ms = int(m.group(1)) if m else None
        end = nearest_start(ms)
        probes = sorted({l.strip() for l in open(c, encoding="utf-8", errors="replace")},
                        key=len, reverse=True)[:20]
        probes = [p for p in probes if len(p) >= 40]
        matched, floors = 0, []
        for p in probes:
            cands = idx.get(p, [])
            if end is not None:
                cands = [x for x in cands if x <= end]
            if cands:
                matched += 1
                floors.append(max(cands))
        out.append({
            "cut": base,
            "cut_ms": ms,
            "seq_end": end,
            "seq_begin": min(floors) if floors else None,
            "probes": len(probes),
            "probes_matched": matched,
            "bytes": os.path.getsize(c),
        })
    return {
        "session": sid,
        "cuts": len(out),
        "mapped": sum(1 for o in out if o["seq_end"] is not None),
        "ranged": sum(1 for o in out if o["seq_begin"] is not None),
        "rows": out,
    }


def latest_sessions(n=2):
    files = glob.glob(os.path.expanduser("~/.dsh/sessions/*/*/session.v4.jsonl.zstd"))
    files.sort(key=os.path.getsize, reverse=True)
    return files[:n]


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 3
    cmd = args[0]
    if cmd == "audit":
        targets = []
        if len(args) > 1 and args[1] == "--latest":
            n = int(args[2]) if len(args) > 2 and args[2].isdigit() else 2
            targets = latest_sessions(n)
        elif len(args) > 1:
            targets = [args[1]]
        if not targets:
            print("[3] 没有输入")
            return 3
        out = []
        for t in targets:
            if not os.path.exists(t):
                print(f"[3] 不存在 {t}")
                return 3
            out.append(audit(t))
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    if cmd == "map":
        if len(args) < 2:
            print("[3] 需要会话路径")
            return 3
        print(json.dumps(map_cuts(args[1]), ensure_ascii=False, indent=1))
        return 0
    print(__doc__)
    return 3


if __name__ == "__main__":
    sys.exit(main())
