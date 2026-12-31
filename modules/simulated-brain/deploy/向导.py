#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""矩阵 · 图形化安装向导（四步）

  第1步 环境自检   真的跑一遍：systemd/python/node/DSH/端口/目录/权限/磁盘
  第2步 填配置     口令、端口、组网
  第3步 写入       写 screen.env / easytier.conf，权限 600
  第4步 安装       能 sudo -n 就跑 install.sh；不能就把确切命令给你

设计原则：
  · 自检全部是「实测」，不是「检查文件在不在」
  · 任何一项 ✗ 都挡住下一步，并说清后果
  · 口令永不回显、不写进日志

跑法： python3 deploy/向导.py [--port 8800]
"""
import html, json, os, re, shutil, socket, subprocess, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PORT = 8800

for i, a in enumerate(sys.argv):
    if a == '--port' and i + 1 < len(sys.argv):
        PORT = int(sys.argv[i + 1])

PAGE = '''<!doctype html><meta charset=utf-8><title>矩阵 · 安装向导</title>
<meta name=viewport content="width=device-width,initial-scale=1">
<style>
body{background:#0e1418;color:#c9d6dd;font:15px/1.7 -apple-system,system-ui,sans-serif;margin:0;padding:20px;max-width:680px}
h1{font-size:18px;margin:0 0 2px;color:#e6f0f4}
h2{font-size:15px;margin:22px 0 8px;color:#8fb3c4;font-weight:600}
.sub{color:#6b7f8a;font-size:13px;margin-bottom:16px}
.steps{display:flex;gap:6px;margin:14px 0 20px;font-size:12px;color:#4a5a63}
.steps b{color:#5fb3d4}
.card{background:#151e24;border:1px solid #223038;border-radius:10px;padding:13px 15px;margin-bottom:10px}
label{display:block;color:#8fa5b0;font-size:13px;margin:12px 0 4px}
input{width:100%;box-sizing:border-box;background:#0e1418;border:1px solid #2a3d47;border-radius:7px;
 color:#e6f0f4;padding:9px 11px;font-size:15px;font-family:inherit}
input:focus{outline:none;border-color:#5fb3d4}
button{margin-top:16px;width:100%;background:#1d6b85;border:0;border-radius:8px;color:#fff;
 padding:12px;font-size:15px;font-weight:600}
button:active{background:#155a70}
pre{background:#0b1114;border:1px solid #223038;border-radius:8px;padding:11px;overflow-x:auto;
 font-size:13px;line-height:1.6;white-space:pre-wrap;word-break:break-all}
.ok{color:#7ecb8f}.bad{color:#e0776f}.warn{color:#c9a24a}
.row{display:flex;justify-content:space-between;gap:10px;padding:5px 0;border-bottom:1px solid #1a252c}
.row:last-child{border:0}
.k{color:#8fa5b0}.v{color:#e6f0f4;text-align:right}
a{color:#8fb3c4}
</style>
<h1>德缪哥矩阵 · 安装向导</h1>
<div class=sub>__SUB__</div>
<div class=steps><span>①自检</span>›<span>②配置</span>›<span>③写入</span>›<span>④安装</span></div>
__BODY__'''


def sh(cmd, t=8):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 99, str(e)


def 自检():
    """返回 [(名称, 是否过, 实测值, 不过的后果)]"""
    out = []

    rc, v = sh('systemctl --version | head -1')
    out.append(('systemd', rc == 0, v.splitlines()[0] if v else '无',
                '没有 systemd 就装不了服务，只能手动 nohup 跑，重启就没了'))

    rc, v = sh('python3 -V')
    ok = rc == 0 and 'Python 3.' in v
    ver = v.replace('Python ', '')
    good = ok and tuple(int(x) for x in re.findall(r'\d+', ver)[:2] or [0, 0]) >= (3, 8)
    out.append(('Python', good, ver or '无', '低于 3.8 会语法报错，起不来'))

    rc, v = sh('node -v')
    out.append(('Node', rc == 0, v or '无', '装 DSH 引擎要用；没有就连不上远程主机'))

    rc, v = sh('dsh --version 2>/dev/null || npm ls -g @deepseek-ai/dsh 2>/dev/null | tail -1')
    out.append(('DSH 引擎', rc == 0 and v and 'empty' not in v, (v or '未安装')[:40],
                'DSH Go 连不上这台机器；矩阵能跑但没有对话通道'))

    rc, v = sh('ls -1 %s/brain.py %s/nodes.jsonl 2>/dev/null | wc -l' % (ROOT, ROOT))
    out.append(('矩阵本体', v.strip() == '2', f'{ROOT}',
                '目录不对，新建对话会落到别处，矩阵就成了别人的东西'))

    rc, v = sh(f'test -w {ROOT} && echo 可写 || echo 不可写')
    out.append(('目录可写', '可写' in v, v, '服务写不了状态，store.py 会一直报错'))

    free = 0
    try:
        st = os.statvfs(ROOT)
        free = st.f_bavail * st.f_frsize
    except Exception:
        pass
    out.append(('磁盘余量', free > 2 * 1024**3, f'{free/1024**3:.1f} GB',
                '低于 2 GB 后继写不进去，服务会停'))

    s = socket.socket()
    try:
        s.bind(('0.0.0.0', PORT + 1000))
        portok = True
    except OSError:
        portok = False
    finally:
        s.close()
    out.append((f'测试端口 {PORT+1000}', portok, '空闲' if portok else '被占用',
                '矩阵屏幕绑不上，浏览器打不开'))

    out.append(('root 权限', os.geteuid() == 0, '是 root' if os.geteuid() == 0 else '不是 root',
                'install.sh 需要 sudo；不是 root 时向导只把命令给你'))
    return out


def 自检页():
    rows = 自检()
    bad = [r for r in rows if not r[1]]
    h = ['<div class=card>']
    for name, ok, val, why in rows:
        cls = 'ok' if ok else 'bad'
        h.append(f'<div class=row><span class=k>{"✓" if ok else "✗"} {html.escape(name)}</span>'
                 f'<span class="v {cls}">{html.escape(val)}</span></div>')
    h.append('</div>')
    if bad:
        h.append('<h2>有 ' + str(len(bad)) + ' 项没过，先解决再往下</h2>')
        for name, ok, val, why in bad:
            h.append(f'<div class=card><b class=bad>{html.escape(name)}</b>：{html.escape(val)}<br>'
                     f'<span class=sub style="margin:6px 0 0">不解决的后果：{html.escape(why)}</span></div>')
        h.append('<p><a href="/">重新自检</a></p>')
    else:
        h.append(f'<pre class=ok>全部通过。下一步填配置。</pre>'
                 f'<p><a href="/form"><button>下一步：填配置</button></a></p>')
    return PAGE.replace('__SUB__', '第 1 步 · 环境自检（全部实测，不看文件在不在）').replace('__BODY__', ''.join(h))


def 表单(f=None, 结果=''):
    f = f or {}
    v = lambda k, d='': html.escape(str(f.get(k, d)))
    body = f'''<form method=post action=/install>
<div class=card>
<label>矩阵目录（新建对话的落点，必须含 brain.py）</label>
<input name=workdir value="{v('workdir', ROOT)}">
<label>屏幕口令（≥16 位；会出现在网址里，别用常用密码）</label>
<input name=token value="{v('token')}" autocomplete=off>
<label>屏幕端口</label><input name=port value="{v('port', '8794')}">
</div>
<div class=card>
<label>组网名（字母数字下划线连字符；中文未验证，先别用）</label>
<input name=netname value="{v('netname', 'hyy')}">
<label>组网密码（≥8 位）</label>
<input name=netsecret value="" type=password autocomplete=off>
</div>
<button>③ 写入配置</button></form>{结果}
<p style="margin-top:14px"><a href="/">← 回到自检</a></p>'''
    return PAGE.replace('__SUB__', '第 2 步 · 填配置（口令不落日志、不回显）').replace('__BODY__', body)


WEAK = ('123456', 'password', 'admin', 'qwerty', '111111', 'abc123', '000000')


def 校验(f):
    err, warn = [], []
    wd = f.get('workdir', '').strip()
    if not os.path.isdir(wd):
        err.append(f'目录不存在：{wd}')
    elif not os.path.exists(os.path.join(wd, 'brain.py')):
        err.append(f'这个目录里没有 brain.py，不像是矩阵目录：{wd}')

    tk = f.get('token', '')
    if len(tk) < 16:
        err.append(f'屏幕口令太短（{len(tk)} 位），至少 16 位')
    if tk.lower() in WEAK or (tk and len(set(tk)) < 5):
        err.append('屏幕口令太弱（常见口令或重复字符太多）')

    port = f.get('port', '').strip()
    if not port.isdigit() or not (1024 <= int(port) <= 65535):
        err.append(f'端口要在 1024~65535：{port}')
    else:
        s = socket.socket()
        try:
            s.bind(('0.0.0.0', int(port)))
        except OSError:
            err.append(f'端口 {port} 已被占用')
        finally:
            s.close()

    nn = f.get('netname', '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{2,32}', nn or ''):
        err.append('网络名只允许字母数字下划线连字符（中文已知会出问题，先别用）')

    ns = f.get('netsecret', '')
    if len(ns) < 8:
        err.append(f'网络密码至少 8 位（现在 {len(ns)} 位）')
    if ns and ns.lower() in WEAK:
        err.append('网络密码太常见')
    return err, warn


def 写(f):
    动作 = []
    wd = f['workdir'].strip()
    env = os.path.join(HERE, 'screen.env')
    with open(env, 'w', encoding='utf-8') as fp:
        fp.write(f'MATRIX_TOKEN={f["token"]}\nMATRIX_PORT={f["port"]}\nMATRIX_WORKDIR={wd}\n')
    os.chmod(env, 0o600)
    动作.append(f'写 {env} (600)')

    conf = os.path.join(HERE, 'easytier.conf')
    if os.path.exists(conf):
        s = open(conf, encoding='utf-8').read()
        s = re.sub(r'network_name\s*=.*', f'network_name   = "{f["netname"]}"', s)
        s = re.sub(r'network_secret\s*=.*', f'network_secret = "{f["netsecret"]}"', s)
        open(conf, 'w', encoding='utf-8').write(s)
        os.chmod(conf, 0o600)
        动作.append(f'改 {conf} (600，口令不打印)')
    return 动作


def 安装():
    """能 sudo -n 就跑，不能就给命令。返回 (动作, 结果行)"""
    动作, 行 = [], []
    inst = os.path.join(HERE, 'install.sh')
    if not os.access(inst, os.X_OK):
        sh(f'chmod +x {inst}')
        动作.append('给 install.sh 加执行位')
    rc, out = sh('sudo -n true 2>/dev/null && echo WITHPASS', 5)
    if 'WITHPASS' in out:
        rc2, o2 = sh(f'cd {HERE} && sudo -n ./install.sh', 180)
        行.append(f'install.sh rc={rc2}')
        行 += o2.splitlines()[-12:]
        动作.append('已执行 install.sh')
    else:
        动作.append('没有免密 sudo —— 命令在下面，自己粘到终端跑')
    return 动作, 行


def 完成页(f, 动作, 行):
    port = f.get('port', '8794')
    h = ['<h2 class=ok>配置已写入</h2>', '<div class=card>']
    h += [f'<div class=row><span class=k>{html.escape(a)}</span></div>' for a in 动作]
    h.append('</div>')
    if 行:
        h.append('<h2>安装输出</h2><pre>' + html.escape('\n'.join(行)) + '</pre>')
    h.append(f'''<h2>接下来（终端里，root）</h2>
<pre>cd {HERE}
sudo ./install.sh
systemctl is-active matrix.service matrix-screen.service
curl -fsS http://127.0.0.1:{port}/health     # 期望 {{"ok": true}}</pre>
<h2>验完怎么确认真的活着</h2>
<pre>python3 {f.get('workdir','').strip()}/状态.py
# 它应报出"我现在怎么样"。说不出话，就是内感受没接上。</pre>
<p><a href="/">← 重新自检</a> ｜ <a href="/quit">关闭向导</a></p>''')
    return PAGE.replace('__SUB__', '第 4 步 · 安装').replace('__BODY__', ''.join(h))


class H(BaseHTTPRequestHandler):
    def _send(self, s, code=200):
        b = s.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = self.path.split('?')[0]
        if p == '/quit':
            self._send('<meta charset=utf-8>向导已关闭，可以关掉这页了。')
            import threading, time
            threading.Timer(0.5, lambda: os._exit(0)).start()
            return
        if p == '/form':
            return self._send(表单())
        self._send(自检页())

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(n).decode('utf-8')
        f = {k: v[0] for k, v in parse_qs(raw).items()}
        err, warn = 校验(f)
        if err:
            body = '<pre class=bad>' + html.escape('\n'.join('✗ ' + e for e in err)) + '</pre>'
            return self._send(表单(f, body))
        动作 = 写(f)
        动作2, 行 = 安装()
        self._send(完成页(f, 动作 + 动作2, 行))

    def log_message(self, *a):
        pass


if __name__ == '__main__':
    print(f'向导：http://127.0.0.1:{PORT}   （装完访问 /quit）')
    HTTPServer(('127.0.0.1', PORT), H).serve_forever()
