"""Chat for agent-viz: talks to the `claude` command on this computer.

Each open chat is one `claude` process that reads and writes JSON lines, so it
uses your own Claude Code sign-in, settings and usage. Nothing here approves an
action by itself: whatever Claude Code asks about is passed to the page. In
"auto" mode Claude Code's own check decides most actions instead of asking.
"""
import hashlib, hmac, json, os, re, secrets, shutil, subprocess, threading, time
from collections import deque

MODES = {'manual', 'acceptEdits', 'auto', 'plan'}  # never bypassPermissions
MODELS = {'', 'opus', 'sonnet', 'haiku'}
MAX_LIVE = 6         # processes kept running; quiet ones are resumed when needed
MAX_TEXT = 200_000
# Left by a Claude session that started agent-viz; they would confuse a new one.
NOT_OURS = {'CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_CODE_CHILD_SESSION', 'CLAUDE_CODE_SSE_PORT', 'CLAUDE_CODE_SIMPLE',
            'CLAUDE_CODE_HOST_SESSION_ID', 'CLAUDE_CODE_MESSAGING_SOCKET', 'CLAUDE_CODE_MESSAGING_TOKEN', 'CLAUDE_AGENT_SDK_VERSION'}
SIGN_IN = re.compile(r'authenticat|/login|OAuth|API key', re.I)

class Problem(Exception):
    """Something to tell the person in the page."""


def tool_line(name, args):
    """One line about a tool call, such as the command it runs."""
    for k in ('description', 'command', 'file_path', 'path', 'pattern', 'query', 'url', 'skill', 'prompt'):
        if isinstance(args.get(k), str) and args[k].strip(): return ' '.join(args[k].split())[:200]
    return ''

def said(message):
    """The plain text of a stored message, without what Claude Code added to it."""
    c = message.get('content') if isinstance(message, dict) else None
    if isinstance(c, list): c = '\n\n'.join(str(b.get('text', '')) for b in c if isinstance(b, dict) and b.get('type') == 'text')
    c = re.sub(r'<(system-reminder|local-command-caveat)>.*?</\1>', '', c if isinstance(c, str) else '', flags=re.S).strip()
    return '' if c.startswith('<') else c

def history(path, keep=20):
    """The last messages of a session, read from its transcript."""
    out = deque(maxlen=keep)
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                if '"user"' not in line and '"assistant"' not in line: continue
                try: o = json.loads(line)
                except ValueError: continue
                if not isinstance(o, dict) or o.get('type') not in ('user', 'assistant') or o.get('isSidechain') or o.get('isMeta') or o.get('isCompactSummary'): continue
                text = said(o.get('message'))
                if text: out.append((o['type'], text))
    except OSError: pass
    return list(out)


class Chat:
    def __init__(self, hub, cid, title, place, cwd, session=None, fork=False, mode='manual', model=''):
        self.hub, self.id, self.title, self.place, self.cwd = hub, cid, title, place, cwd
        self.session, self.fork, self.mode, self.model = session, fork, mode, model
        self.source = session
        self.proc, self.state, self.asks, self.used, self.errors = None, 'idle', {}, time.time(), deque(maxlen=20)

    def emit(self, kind, **data): self.hub.emit(self.id, kind, **data)
    def about(self):
        self.emit('chat', title=self.title, place=self.place, state=self.state, mode=self.mode, model=self.model, source=self.source)
    def set(self, state):
        self.state, self.used = state, time.time(); self.about()

    # Everything below runs with the hub's lock held, except the reader threads' waiting.
    def send(self, text):
        if self.state != 'idle': raise Problem('Claude is still working in this chat.')
        if not self.proc: self.start()
        self.emit('user', text=text); self.set('working')
        self.write(dict(type='user', message=dict(role='user', content=text)))

    def command(self):
        cmd = [self.hub.command, '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose', '--include-partial-messages',
               '--permission-prompt-tool', 'stdio', '--permission-mode', self.mode]
        if self.model: cmd += ['--model', self.model]
        if not self.session or self.fork: cmd.append('--name=' + self.title)  # so it has a title on the map
        if self.session: cmd += ['--resume', self.session] + (['--fork-session'] if self.fork else [])
        return cmd

    def start(self):
        if not self.hub.command: raise Problem('The "claude" command was not found. Install Claude Code for the terminal, then restart agent-viz.')
        if not os.path.isdir(self.cwd): raise Problem('This session\'s folder no longer exists, so it can\'t be continued here.')
        self.hub.make_room()
        env = {k: v for k, v in os.environ.items() if k not in NOT_OURS}
        try: self.proc = subprocess.Popen(self.command(), cwd=self.cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e: raise Problem(f'Claude Code could not be started: {e.strerror}')
        self.errors.clear()
        threading.Thread(target=self.read_errors, args=(self.proc,), daemon=True).start()
        threading.Thread(target=self.read, args=(self.proc,), daemon=True).start()

    def write(self, o):
        try: self.proc.stdin.write(json.dumps(o).encode() + b'\n'); self.proc.stdin.flush()
        except (OSError, ValueError, AttributeError): pass  # the reader notices that it ended

    def read_errors(self, proc):
        with proc.stderr:
            for line in proc.stderr: self.errors.append(line.decode('utf-8', 'replace').strip())

    def read(self, proc):
        with proc.stdout:
            for line in proc.stdout:
                try: o = json.loads(line)
                except ValueError: continue
                with self.hub.cond:
                    if self.proc is proc and isinstance(o, dict): self.handle(o)
        proc.wait()
        try: proc.stdin.close()
        except OSError: pass
        with self.hub.cond:
            if self.proc is not proc: return
            self.proc = None; self.drop_asks()
            if self.state != 'idle':
                self.problem(' '.join(e for e in list(self.errors)[-3:] if e) or 'Claude Code stopped before it finished.'); self.set('idle')

    def problem(self, text):
        self.emit('error', text=str(text)[:2000], sign_in=bool(SIGN_IN.search(str(text))))

    def drop_asks(self):
        for req in list(self.asks): self.emit('answered', req=req, how='withdrawn')
        self.asks.clear()

    def handle(self, o):
        kind, own = o.get('type'), not o.get('parent_tool_use_id')
        if kind == 'system' and o.get('subtype') == 'init': self.session, self.fork = o.get('session_id') or self.session, False
        elif kind == 'stream_event' and own:
            d = (o.get('event') or {}).get('delta') or {}
            if d.get('type') == 'text_delta': self.emit('delta', text=d.get('text', ''))
        elif kind == 'assistant' and own:
            m = o.get('message') or {}
            for c in m.get('content') or []:
                if c.get('type') == 'text' and c.get('text', '').strip():
                    self.hub.forget(self.id, 'delta')
                    if m.get('model') == '<synthetic>': self.problem(c['text']); self.told = c['text']
                    else: self.emit('text', text=c['text'])
                elif c.get('type') == 'tool_use': self.emit('tool', id=c.get('id'), name=c.get('name', ''), line=tool_line(c.get('name', ''), c.get('input') or {}))
        elif kind == 'user' and own:
            content = (o.get('message') or {}).get('content')
            for c in content if isinstance(content, list) else []:
                if isinstance(c, dict) and c.get('type') == 'tool_result': self.emit('tool_done', id=c.get('tool_use_id'), failed=bool(c.get('is_error')))
        elif kind == 'control_request' and (o.get('request') or {}).get('subtype') == 'can_use_tool':
            r = o['request']; self.asks[o['request_id']] = r
            self.emit('ask', req=o['request_id'], name=r.get('tool_name', ''), input=r.get('input') or {}, why=r.get('decision_reason') or ''); self.set('asking')
        elif kind == 'control_request':
            self.write(dict(type='control_response', response=dict(subtype='error', request_id=o.get('request_id'), error='Not supported by agent-viz')))
        elif kind == 'control_cancel_request' and self.asks.pop(o.get('request_id'), None):
            self.emit('answered', req=o['request_id'], how='withdrawn'); self.set('asking' if self.asks else 'working')
        elif kind == 'result':
            self.hub.forget(self.id, 'delta'); self.drop_asks()
            if o.get('is_error') and not self.stopping:
                text = o.get('result') or ' '.join(map(str, o.get('errors') or [])) or 'Claude Code reported a problem.'
                if text != self.told: self.problem(text)
            self.stopping, self.told = False, ''; self.set('idle')
    told, stopping = '', False

    def answer(self, req, allow, answers=None):
        r = self.asks.pop(req, None)
        if not r: raise Problem('That request is no longer open.')
        if allow:
            data = dict(r.get('input') or {})
            if answers: data['answers'] = answers
            reply = dict(behavior='allow', updatedInput=data)
        else: reply = dict(behavior='deny', message='The user declined this.')
        self.emit('answered', req=req, how='allowed' if allow else 'declined', answers=answers or {})
        self.set('asking' if self.asks else 'working')
        self.write(dict(type='control_response', response=dict(subtype='success', request_id=req, response=reply)))

    def stop(self):
        if self.state == 'idle': return
        self.stopping = True; self.drop_asks(); self.set('working'); self.emit('note', text='Stopped by you')
        self.write(dict(type='control_request', request_id=secrets.token_hex(6), request=dict(subtype='interrupt')))

    def end(self):
        proc, self.proc = self.proc, None
        if proc:
            try: proc.stdin.close()
            except OSError: pass
            proc.terminate()


class Chats:
    """All open chats, and one numbered list of events that the page follows."""
    chat_type = Chat
    def __init__(self, command=None):
        self.command = command or shutil.which('claude')
        self.token, self.cond = secrets.token_urlsafe(24), threading.Condition(threading.RLock())
        self.events, self.seq, self.chats, self.places, self.sessions = [], 0, {}, {}, {}

    def learn(self, data, private):
        """Adds what the page needs to `data`; folder paths stay in this process."""
        for a in data['areas']:
            root = private['places'].get(a['id'])
            if not root: continue  # the cloud has no folder here
            a['place'] = hmac.new(self.token.encode(), root.encode(), hashlib.sha256).hexdigest()[:16]
            self.places[a['place']] = (a['name'], root)
        by_agent = {a['id']: next(x['name'] for x in data['areas'] if x['id'] == a['area']) for a in data['agents']}
        for r in data['runs']:
            if r['id'] in private['sessions']: r['chat'] = True; self.sessions[r['id']] = dict(private['sessions'][r['id']], title=r['title'], place=by_agent[r['agent']])
        return {**data, 'chat': dict(token=self.token)}

    def emit(self, chat, kind, **data):
        with self.cond:
            if kind == 'chat': self.forget(chat, 'chat')  # only the latest matters
            self.seq += 1; self.events.append(dict(n=self.seq, chat=chat, type=kind, **data)); self.cond.notify_all()
    def forget(self, chat, kind):
        self.events = [e for e in self.events if e['chat'] != chat or e['type'] != kind]

    def make_room(self):
        live = sorted((c for c in self.chats.values() if c.proc), key=lambda c: c.used)
        for c in [c for c in live if c.state == 'idle'][:max(0, len(live) - MAX_LIVE + 1)]: c.end()

    def find(self, q):
        c = self.chats.get(q.get('chat'))
        if not c: raise Problem('That chat is closed.')
        return c

    def add(self, *args, **kw):
        c = self.chat_type(self, secrets.token_hex(6), *args, **kw); self.chats[c.id] = c; return c

    def handle(self, action, q):
        if action == 'poll': return self.poll(q)
        with self.cond:
            if action == 'open':  # continue a session from the map, as a copy
                s = self.sessions.get(q.get('session'))
                if not s: raise Problem('That session can\'t be continued here. Refresh the map and try again.')
                same = next((c for c in self.chats.values() if s['cli'] in (c.source, c.session)), None)
                if same: return dict(chat=same.id)
                c = self.add(s['title'], s['place'], s['cwd'], session=s['cli'], fork=True); c.about()
                for who, text in self.past(s): c.emit('user' if who == 'user' else 'text', text=text)
                c.emit('note', text='This is a copy of the session. Replies here don\'t change the original.')
                return dict(chat=c.id)
            if action == 'send':
                text = str(q.get('text') or '').strip()
                if not text: raise Problem('Write a message first.')
                if len(text) > MAX_TEXT: raise Problem('That message is too long.')
                if q.get('chat'): c = self.find(q)
                else:
                    if q.get('place') not in self.places: raise Problem('Pick a project first.')
                    if q.get('mode', 'manual') not in MODES or q.get('model', '') not in MODELS: raise Problem('Unknown setting.')
                    name, root = self.places[q['place']]
                    c = self.add(' '.join(text.split())[:60], name, root, mode=q.get('mode', 'manual'), model=q.get('model', ''))
                try: c.send(text)
                except Problem:
                    if not q.get('chat'): self.chats.pop(c.id)
                    raise
                return dict(chat=c.id)
            c = self.find(q)
            if action == 'answer':
                a = q.get('answers')
                c.answer(q.get('req'), q.get('allow') is True, {str(k): str(v) for k, v in a.items()} if isinstance(a, dict) else None)
            elif action == 'stop': c.stop()
            elif action == 'close':
                c.end(); self.chats.pop(c.id); self.events = [e for e in self.events if e['chat'] != c.id]; c.emit('closed')
            else: raise Problem('Unknown request.')
            return {}

    def past(self, s): return history(s['path'])

    def poll(self, q, wait=25):
        after = q.get('after') if isinstance(q.get('after'), int) else 0
        with self.cond:
            self.cond.wait_for(lambda: self.seq > after, wait)
            return dict(seq=self.seq, events=[e for e in self.events if e['n'] > after])

    def end(self):
        with self.cond:
            for c in self.chats.values(): c.end()
