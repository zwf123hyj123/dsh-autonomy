#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""矩阵 · DSH 的 OpenAI-compatible 模型提供者。

把 DSH 的 /v1/chat/completions 接到矩阵自己的模型通道：
  模型版矩阵 model/mm2.py ask  →  矩阵控制台 /api/ask  →  本服务

只使用一次请求里最近的用户/助手文字作为对话前文，DSH 的系统提示和工具定义
不转给矩阵：矩阵用它自己的身份、记忆和分层检索来回答。矩阵返回的是纯文本，
不会发出 DSH 工具调用。
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = os.environ.get('MATRIX_MODEL_HOST', '127.0.0.1')
PORT = int(os.environ.get('MATRIX_MODEL_PORT', '11437'))
CONSOLE = os.environ.get('MATRIX_CONSOLE_URL', 'http://127.0.0.1:8796').rstrip('/')
TOKEN = os.environ.get('MATRIX_CONSOLE_TOKEN') or os.environ.get('MATRIX_SCREEN_TOKEN', '')
MODEL_ID = os.environ.get('MATRIX_MODEL_ID', 'matrix')
INJECT_PREFIX = (
    'Current runtime context',
    'Time sampled while preparing',
    '<system-reminder>',
    '这是旧内容摘录',
    'This is an automatically generated checkpoint',
)


def _text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict):
                if b.get('type') in ('text', 'input_text', 'output_text'):
                    t = b.get('text')
                    if isinstance(t, str):
                        parts.append(t)
                elif b.get('type') == 'tool_result':
                    continue
        return ''.join(parts)
    return ''


def _clean_user_text(t):
    t = re.sub(r'<system-reminder>.*?</system-reminder>', '', str(t or ''), flags=re.S)
    return t.strip()


def _injected_user(t):
    s = str(t or '').lstrip()
    return any(s.startswith(p) for p in INJECT_PREFIX)


def build_question(messages):
    """取最后一条真实用户消息；最近几轮真实文字作为前文。"""
    items = []
    for m in messages if isinstance(messages, list) else []:
        if not isinstance(m, dict):
            continue
        role = m.get('role')
        if role not in ('user', 'assistant'):
            continue
        txt = _clean_user_text(_text_of(m.get('content')))
        if not txt:
            continue
        if role == 'user' and _injected_user(txt):
            continue
        if role == 'assistant' and _injected_user(txt):
            continue
        items.append((role, txt))

    idx = None
    for i in range(len(items) - 1, -1, -1):
        if items[i][0] == 'user':
            idx = i
            break
    if idx is None:
        # 只有注入消息时退而用最后一条用户原文，避免空请求
        last = ''
        for m in reversed(messages if isinstance(messages, list) else []):
            if isinstance(m, dict) and m.get('role') == 'user':
                last = _text_of(m.get('content')).strip()
                if last:
                    break
        return last[:6000]

    current = items[idx][1].strip()[:6000]
    hist = items[max(0, idx - 4):idx]
    if not hist:
        return current

    lines = ['【DSH 窗口里的最近对话，供参考】']
    for role, txt in hist:
        who = '用户' if role == 'user' else '助手'
        lines.append('%s：%s' % (who, txt.replace('\n', ' ')[:500]))
    lines.append('')
    lines.append('【当前问题】')
    lines.append(current)
    lines.append('')
    lines.append('请直接回答【当前问题】；前文只作上下文。')
    return '\n'.join(lines)


def matrix_ask(q):
    if not TOKEN:
        return None, '矩阵控制台 token 未配置'
    payload = json.dumps({'q': q}, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(CONSOLE + '/api/ask', data=payload,
                                 headers={'Content-Type': 'application/json', 'X-Token': TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=310) as r:
            data = json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        detail = ''
        try:
            detail = e.read().decode('utf-8', 'replace')[:200]
        except Exception:
            pass
        return None, '矩阵控制台 HTTP %s %s' % (e.code, detail)
    except Exception as e:
        return None, '矩阵控制台不可达：%s' % str(e)[:200]
    out = data.get('out') or ''
    if '模型答：' in out:
        ans = out.rsplit('模型答：', 1)[1].strip()
    else:
        ans = out.strip()
    if not ans:
        err = (data.get('err') or '').strip()
        return None, '矩阵没有返回内容' + (('：' + err[:300]) if err else '')
    if ans == '（通道没出字）':
        return None, '矩阵模型通道没出字'
    return ans, ''


def completion_obj(model, content, finish='stop'):
    return {
        'id': 'chatcmpl-' + uuid.uuid4().hex[:24],
        'object': 'chat.completion',
        'created': int(time.time()),
        'model': model,
        'choices': [{
            'index': 0,
            'message': {'role': 'assistant', 'content': content},
            'finish_reason': finish,
        }],
        'usage': {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'MatrixModel/1.0'

    def log_message(self, *args):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(n)
        return json.loads(raw or b'{}')

    def do_GET(self):
        path = self.path.split('?', 1)[0].rstrip('/')
        if path == '/v1/models':
            return self._json(200, {
                'object': 'list',
                'data': [{'id': MODEL_ID, 'object': 'model', 'created': int(time.time()),
                          'owned_by': 'matrix'}],
            })
        if path == '/health':
            return self._json(200, {'ok': True, 'model': MODEL_ID, 'console': CONSOLE})
        return self._json(404, {'error': {'message': 'not found'}})

    def do_POST(self):
        path = self.path.split('?', 1)[0].rstrip('/')
        if path != '/v1/chat/completions':
            return self._json(404, {'error': {'message': 'not found'}})
        t0 = time.time()
        try:
            body = self._body()
            model = str(body.get('model') or MODEL_ID)
            q = build_question(body.get('messages') or [])
            if not q:
                return self._json(400, {'error': {'message': 'messages 里没有可回答的用户消息'}})
            stream = bool(body.get('stream'))
            rid = 'chatcmpl-' + uuid.uuid4().hex[:24]
            created = int(time.time())
            if stream:
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Cache-Control', 'no-cache')
                self.send_header('Connection', 'close')
                self.end_headers()
                self.close_connection = True
                self._sse({'id': rid, 'object': 'chat.completion.chunk', 'created': created,
                           'model': model, 'choices': [{'index': 0, 'delta': {'role': 'assistant',
                                                                          'content': ''},
                                                       'finish_reason': None}]})
                ans, err = matrix_ask(q)
                answer = ans if ans else ('矩阵暂时无法回答：' + (err or '未知错误'))
                for i in range(0, len(answer), 80):
                    self._sse({'id': rid, 'object': 'chat.completion.chunk', 'created': created,
                               'model': model, 'choices': [{'index': 0,
                                                            'delta': {'content': answer[i:i + 80]},
                                                            'finish_reason': None}]})
                self._sse({'id': rid, 'object': 'chat.completion.chunk', 'created': created,
                           'model': model, 'choices': [{'index': 0, 'delta': {},
                                                        'finish_reason': 'stop'}],
                           'usage': {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}})
                self.wfile.write(b'data: [DONE]\n\n')
                self.wfile.flush()
                print('[matrix-model] stream %.1fs q=%d answer=%d %s' % (
                    time.time() - t0, len(q), len(answer), 'ERR=' + err[:100] if err else 'ok'), flush=True)
                return
            ans, err = matrix_ask(q)
            if err:
                answer = '矩阵暂时无法回答：' + err
            else:
                answer = ans
            print('[matrix-model] %.1fs q=%d answer=%d %s' % (
                time.time() - t0, len(q), len(answer), 'ERR=' + err[:100] if err else 'ok'), flush=True)
            return self._json(200, completion_obj(model, answer))
        except Exception as e:
            print('[matrix-model] error after %.1fs: %s' % (time.time() - t0, str(e)[:160]), flush=True)
            return self._json(500, {'error': {'message': str(e)[:300]}})

    def _sse(self, obj):
        self.wfile.write(('data: ' + json.dumps(obj, ensure_ascii=False) + '\n\n').encode('utf-8'))
        self.wfile.flush()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    if not TOKEN:
        print('WARNING: MATRIX_SCREEN_TOKEN is empty; matrix calls will fail', flush=True)
    srv = Server((HOST, PORT), Handler)
    print('matrix model provider on http://%s:%d/v1 (console %s)' % (HOST, PORT, CONSOLE), flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
