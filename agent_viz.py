#!/usr/bin/env python3
"""agent-viz: a local map of your Claude Code projects, agents, runs and routines.

Reads Claude Code's own records on this computer (never writes to them), turns
them into a small JSON summary, and serves a map of it on 127.0.0.1.
Python 3.9+, standard library only. No network requests, unless you turn on
--chat, which runs the `claude` command for you (see chat.py).
"""
import argparse, hmac, json, os, re, shutil, sys, tempfile, threading, time, webbrowser
from collections import defaultdict
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import chat

HERE = Path(__file__).resolve().parent
WEB = {'/': ('index.html', 'text/html'), '/index.html': ('index.html', 'text/html'),
       '/app.js': ('app.js', 'text/javascript'), '/chat.js': ('chat.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
COLORS = ['#5b8cff', '#b08cff', '#ff6b8a', '#f6c453', '#22c3b6', '#8bd450', '#ff9f6b', '#5cc8ff',
          '#e07be0', '#c9b28a', '#7f9f9b', '#9aa3ff']
MAX_PROJECTS = len(COLORS)
HELPERS = {'general-purpose', 'web-fetch', 'Explore', 'Plan', 'claude', 'fork', 'claude-code-guide', 'statusline-setup', ''}
# Tools that are part of the app itself rather than something you connected.
APP_TOOLS = {'visualize', 'mcp-registry', 'scheduled-tasks', 'claude-code-remote', 'hearthbot'}
TOOL_NAMES = {'Claude_Browser': 'Browser', 'claude-in-chrome': 'Chrome', 'computer-use': 'Computer use',
              'claude-artifacts': 'Artifacts', 'Claude_Code_iOS_Simulator': 'iOS Simulator'}
UUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f-]{27}$')


SHARED = 'shared'  # the area for agents in ~/.claude/agents, which every project can use

# ── small helpers ────────────────────────────────────────────────────────────
def short(text, n=160):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= n else text[:n - 1] + '…'

def ms(stamp):
    try: return datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp() * 1000
    except ValueError: return 0

def load(path, default=None):
    try:
        with open(path, encoding='utf-8') as f: return json.load(f)
    except (OSError, ValueError): return default

def nice(name): return name.replace('-', ' ').replace('_', ' ').strip().capitalize()

def desktop_dir():
    """Where the Claude desktop app keeps its session records, if installed."""
    if sys.platform == 'darwin': base = Path.home() / 'Library/Application Support'
    elif os.name == 'nt': base = Path(os.environ.get('APPDATA') or Path.home() / 'AppData/Roaming')
    else: base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return base / 'Claude' / 'claude-code-sessions'


# ── reading transcripts ──────────────────────────────────────────────────────
_cache = {}
SHOWN_TOOLS = (b'mcp__', b'"Agent"', b'"Task"', b'"WebSearch"', b'"WebFetch"')

def wanted(line, calls):
    """Cheap check before parsing: does this line hold anything the map shows?"""
    if b'"tool_use"' in line and any(t in line for t in SHOWN_TOOLS): return True
    if b'-title"' in line or b'"pr-link"' in line: return True
    return bool(calls) and b'"tool_result"' in line and any(i.decode() in calls for i in RESULT_FOR(line))

RESULT_FOR = re.compile(rb'"tool_use_id":\s*"([^"]+)"').findall
TOOL_NAME = re.compile(rb'"name":\s*"(mcp__[\w-]+|WebSearch|WebFetch)"').findall

def cached(read):
    """Keeps a file's summary until the file changes."""
    def wrap(path):
        st = path.stat(); key = (read.__name__, st.st_mtime_ns, st.st_size)
        hit = _cache.get(str(path))
        if not hit or hit[0] != key: hit = _cache[str(path)] = (key, read(path, st))
        return hit[1]
    return wrap

@cached
def read_subagent(path, st):
    """Only the end time and tool names: there can be thousands of these files."""
    tools, last_line = set(), b''
    with open(path, 'rb') as f:
        for line in f:
            if b'"timestamp"' in line: last_line = line
            if b'"tool_use"' in line and any(t in line for t in SHOWN_TOOLS): tools.update(n.decode() for n in TOOL_NAME(line))
    try: last = ms(json.loads(last_line).get('timestamp'))
    except (ValueError, AttributeError): last = 0
    return dict(tools=tools, last=last or st.st_mtime * 1000)

@cached
def read_transcript(path, st):
    """Summary of one session's .jsonl file."""
    out = dict(cwd='', last=0, title='', prs={}, tools={}, calls={})
    last_line = b''
    with open(path, 'rb') as f:
        for line in f:
            if b'"timestamp"' in line: last_line = line
            # Parsing JSON is the slow part, so skip lines that hold nothing we show.
            if out['cwd'] and not wanted(line, out['calls']): continue
            try: o = json.loads(line)
            except ValueError: continue
            if not isinstance(o, dict): continue
            out['cwd'] = out['cwd'] or o.get('cwd') or ''
            kind, t = o.get('type'), ms(o.get('timestamp'))
            if kind == 'custom-title': out['title'] = o.get('customTitle') or out['title']
            elif kind == 'ai-title': out['title'] = out['title'] or o.get('aiTitle') or ''
            elif kind == 'pr-link' and str(o.get('prUrl', '')).startswith('https://'): out['prs'][o['prUrl']] = o.get('prNumber')
            m = o.get('message')
            content = m.get('content') if isinstance(m, dict) else None
            for c in content if isinstance(content, list) else []:
                if not isinstance(c, dict): continue
                if c.get('type') == 'tool_use':
                    name, args = str(c.get('name', '')), c.get('input') or {}
                    out['tools'][name] = max(t, out['tools'].get(name, 0))
                    if name in ('Agent', 'Task') and args.get('prompt') and c.get('id') not in out['calls']:
                        out['calls'][c.get('id')] = dict(t=t, type=str(args.get('subagent_type') or ''), title=args.get('description'), failed=False, agent=None)
                elif c.get('type') == 'tool_result' and c.get('tool_use_id') in out['calls']:
                    call, r = out['calls'][c['tool_use_id']], o.get('toolUseResult')
                    call['failed'] = bool(c.get('is_error'))
                    call['agent'] = r.get('agentId') if isinstance(r, dict) else None
    try: out['last'] = ms(json.loads(last_line).get('timestamp'))
    except (ValueError, AttributeError): pass
    out['last'] = out['last'] or st.st_mtime * 1000
    return out


# ── projects ─────────────────────────────────────────────────────────────────
class Projects:
    """Turns working folders into projects. A subfolder of a project becomes a
    group inside it; worktrees count as the project they were made from."""
    def __init__(self, home, config):
        self.home, self.conf = str(home).replace('\\', '/').rstrip('/'), config.get('projects', {})
        self.hidden = {self.full(p) for p in config.get('hide', [])}
        self.is_root = {}
        self.temp = tuple(t.rstrip('/') + '/' for t in {'/tmp', '/private/tmp', *(str(f(tempfile.gettempdir())).replace('\\', '/') for f in (str, os.path.realpath))} if not self.home.startswith(t.rstrip('/') + '/'))

    def full(self, p):
        p = str(p).replace('\\', '/').rstrip('/')
        return self.home + p[1:] if p.startswith('~') else p

    def clean(self, cwd):
        return re.sub(r'/\.claude/worktrees/.*$', '', self.full(cwd))

    def marked(self, folder):
        if folder not in self.is_root:
            conf = {self.full(p) for p in self.conf}
            self.is_root[folder] = folder in conf or any(os.path.exists(f'{folder}/{m}') for m in ('.git', '.claude', 'CLAUDE.md'))
        return self.is_root[folder]

    def place(self, cwd):
        """(project folder, group name or '') for a session's folder, or None to leave it out."""
        p = self.clean(cwd)
        if not p or 'scratch-workspaces' in p or (p + '/').startswith(self.temp): return None
        parts, root = p.split('/'), p
        for i in range(2, len(parts)):  # the highest marked folder below home wins
            up = '/'.join(parts[:i])
            if up != self.home and not self.home.startswith(up + '/') and self.marked(up): root = up; break
        if any(p == h or p.startswith(h + '/') for h in self.hidden): return None
        return root, p[len(root) + 1:].split('/')[0]

    def name(self, root):
        for p, c in self.conf.items():
            if self.full(p) == root and c.get('name'): return c['name']
        return 'Home folder' if root == self.home else root.split('/')[-1]

    def helpers(self, root):
        """Named groups for general-purpose subagents: {"Strategy runs": "Run "} takes those whose task starts with "Run "."""
        found = next((c.get('helpers') for p, c in self.conf.items() if self.full(p) == root), None)
        return found if isinstance(found, dict) else {}

    def color(self, root):
        return next((c['color'] for p, c in self.conf.items() if self.full(p) == root and re.fullmatch(r'#[0-9a-fA-F]{6}', c.get('color', ''))), None)


# ── routines ─────────────────────────────────────────────────────────────────
def cron_match(field, value, low):
    for part in field.split(','):
        part, _, step = part.partition('/')
        a, b = (low, 10 ** 6) if part == '*' else (int(part.split('-')[0]), int(part.split('-')[-1]))
        if step and '-' not in part and part != '*': b = 10 ** 6
        if a <= value <= b and (value - a) % int(step or 1) == 0: return True
    return False

def cron_next(expr, now):
    try:
        minute, hour, dom, month, dow = expr.split()
        for i in range(400):
            d = (now + timedelta(days=i)).replace(hour=0, minute=0, second=0, microsecond=0)
            wd = d.isoweekday() % 7
            on_dom, on_dow = cron_match(dom, d.day, 1), cron_match(dow, wd, 0) or (wd == 0 and cron_match(dow, 7, 0) and dow != '*')
            # Cron rule: when both day fields are set, either one is enough.
            if not cron_match(month, d.month, 1) or not ((on_dom or on_dow) if dom != '*' and dow != '*' else (on_dom and on_dow)): continue
            for h in range(24):
                if not cron_match(hour, h, 0): continue
                for m in range(60):
                    t = d.replace(hour=h, minute=m)
                    if t > now and cron_match(minute, m, 0): return t.timestamp() * 1000
    except ValueError: pass
    return None

def cron_words(expr):
    f = expr.split()
    if len(f) != 5 or not (f[0].isdigit() and f[1].isdigit()) or f[2] != '*' or not re.fullmatch(r'[\d,*-]+', f[3] + f[4]): return expr
    days, months = 'Sun Mon Tue Wed Thu Fri Sat Sun'.split(), 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()
    say = lambda s, names, base: re.sub(r'\d+', lambda m: names[int(m[0]) - base], s).replace('-', '–').replace(',', ', ')
    try: return ('Daily' if f[4] == '*' else say(f[4], days, 0)) + f' {int(f[1]):02d}:{int(f[0]):02d}' + ('' if f[3] == '*' else ', ' + say(f[3], months, 1))
    except IndexError: return expr


# ── cloud schedules ──────────────────────────────────────────────────────────
# They live in your Claude account, which this script never contacts. Claude can list
# them for you; --import-cloud keeps only their names, times, last result, connector names and
# the ID of the claude.ai project they belong to, so "cloud" in config.json can say where each goes.
CLOUD_CONNECTORS = ('Airtable', 'Asana', 'Atlassian', 'Box', 'Canva', 'Dropbox', 'Figma', 'GitHub', 'Gmail', 'Google Calendar', 'Google Docs', 'Google Drive', 'Google Sheets',
    'Google Slides', 'HubSpot', 'Intercom', 'Jira', 'Linear', 'Microsoft 365', 'Notion', 'Sentry', 'Slack', 'Spotify', 'Stripe', 'Supabase', 'Zapier')

def cloud_connectors(t):
    """Connectors attached to a schedule, plus well-known ones its instructions call a connector ("the Google Drive connector")."""
    found = {short(c['name'], 40) for c in t.get('mcp_connections') or [] if isinstance(c, dict) and isinstance(c.get('name'), str) and c['name']}
    text = json.dumps(t, ensure_ascii=False)
    return sorted(found | {n for n in CLOUD_CONNECTORS if re.search(rf'\b{re.escape(n)}(?: MCP)? connector\b', text, re.I)})

def slim_cloud(text, now):
    start = text.find('{')
    try: data = json.JSONDecoder().raw_decode(text[start:])[0]['data'] if start >= 0 else None
    except (ValueError, KeyError, TypeError): data = None
    if not isinstance(data, list): return None
    out = []
    for t in data:
        if not isinstance(t, dict) or not t.get('id'): continue
        run = t.get('last_run') or {}
        out.append(dict(id=str(t['id']), name=short(t.get('name') or 'Untitled', 90), enabled=t.get('enabled') is True, cron=str(t.get('cron_expression') or ''),
            group=str(t.get('hearth_channel_id') or t.get('chat_project_id') or ''),
            next=t.get('next_run_at'), last=t.get('last_fired_at'), failed='FAIL' in str(run.get('status', '')).upper(), conns=cloud_connectors(t)))
    return dict(updated=now, schedules=out)

def live_schedules(cloud):
    """The imported schedules, without paused copies of one that is still active."""
    rows = [r for r in (cloud or {}).get('schedules', []) if isinstance(r, dict) and r.get('id')]
    on = [r for r in rows if r.get('enabled')]
    return [r for r in rows if r.get('enabled') or not any(o.get('cron') == r.get('cron') and str(r.get('name')).startswith(str(o.get('name'))) for o in on)]

def add_cloud(data, cloud, now, days, config=None, places=None):
    """Puts each imported schedule under the project it belongs to."""
    rows, config = live_schedules(cloud), config or {}
    if not rows: return data
    seen, projects = datetime.fromtimestamp(cloud['updated'] / 1000).strftime('%d %b %H:%M').lstrip('0'), Projects(Path.home(), config)
    folders, where, made = {root: p for p, root in (places or {}).items()}, config.get('cloud', {}), {}
    def spot(r):
        """The agent a schedule belongs to: config names a project folder, or any other title for an area of its own."""
        to = str(where.get(r['id']) or where.get(r.get('group')) or '')
        path = projects.full(to) if to.startswith(('~', '/')) else ''
        name = projects.name(path) if path else to or 'Claude cloud'
        if name not in made:
            area = folders.get(path)
            if not area:
                area, used = f'cloud{len(made)}', {a['color'] for a in data['areas']}
                color = projects.color(path) if path else None
                data['areas'].append(dict(id=area, name=short(name, 24), color=color or ('#8fd3ff' if not to else next((c for c in COLORS if c not in used), '#8fd3ff')), cloud=True))
            made[name] = f'{area}:cloud'
            data['agents'].append(dict(id=made[name], area=area, name='Cloud schedules' if not to else f'{name} in the cloud', kind='main', desc=f'Schedules that run in your Claude account, as of {seen}', conns=[]))
        return made[name]
    for r in rows:
        who = spot(r)
        mine = next(a for a in data['agents'] if a['id'] == who)
        uses = [c for c in r.get('conns') or [] if isinstance(c, str)]
        mine['conns'] = sorted({*mine['conns'], *uses})
        zone, cron = re.match(r'(?:CRON_TZ=(\S+)\s+)?(.*)', r.get('cron') or '').groups()
        last, nxt = ms(r['last']) if r.get('last') else None, ms(r['next']) if r.get('next') else None
        data['routines'].append(dict(id=r['id'], agent=who, title=r['name'], enabled=bool(r.get('enabled')), last=last, next=nxt if r.get('enabled') else None, conns=uses,
            when=f"{cron_words(cron)} ({(zone or 'UTC').split('/')[-1].replace('_', ' ')})" if cron else 'Once'))
        if last and last >= now - days * 864e5:
            data['runs'].append(dict(id='run-' + r['id'], agent=who, t=last, kind='session', title=r['name'], status='failed' if r.get('failed') else 'unknown', routine=r['id'], ask='',
                detail='The last cloud run failed' if r.get('failed') else 'Started on schedule in the cloud'))
    data['runs'].sort(key=lambda r: -r['t'])
    return data


def agent_files(folder):
    """{agent name: description} for the agent files in a folder."""
    out = {}
    for f in sorted(Path(folder).glob('*.md')):
        try: head = f.read_text(encoding='utf-8', errors='ignore')[:4000]
        except OSError: continue
        name, desc = (re.search(rf'^{k}:\s*(.+)$', head, re.M) for k in ('name', 'description'))
        out[name[1].strip().strip('"\'') if name else f.stem] = short(desc[1].strip().strip('"\'') if desc else '', 200)
    return out


# ── putting it together ──────────────────────────────────────────────────────
def collect(days=14, config=None, claude_dir=None, app_dir=None, home=None, now=None, private=None):
    """The map's data. Folder paths are only put in `private`, for chat."""
    config = config or {}
    claude_dir = Path(claude_dir or os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    app_dir, now = Path(app_dir or desktop_dir()), now or time.time() * 1000
    cut, projects = now - days * 864e5, Projects(home or Path.home(), config)
    names = {**TOOL_NAMES, **config.get('tools', {})}

    records, by_cli = [], {}
    for f in app_dir.glob('**/local_*.json'):
        o = load(f)
        if not isinstance(o, dict) or not o.get('sessionId'): continue
        records.append(o)
        for c in [o.get('cliSessionId'), *(o.get('priorCliSessionIds') or [])]:
            if isinstance(c, str): by_cli[c] = o['sessionId']
        for c in o.get('remoteMcpServersConfig') or []:
            if isinstance(c, dict) and c.get('uuid') and c.get('name'): names.setdefault(c['uuid'], re.sub(r'\s+MCP Server$', '', c['name']))

    def tool(name):
        if name in ('WebSearch', 'WebFetch'): return 'Web search'
        if not name.startswith('mcp__'): return None
        s = name.split('__')[1]
        if s in names: return names[s] if names[s] not in APP_TOOLS else None
        if s in APP_TOOLS or s.startswith('ccd_'): return None
        if UUID.match(s): return 'Connector ' + s[:4]
        s = re.sub(r'^plugin_', '', s).replace('_', ' ')
        return s if not s.islower() else s.upper() if len(s) < 4 else s.capitalize()

    agents, runs, tools, homes = {}, [], defaultdict(set), {}
    def agent(root, key, name, kind, desc=''):
        return agents.setdefault(f'{root}:{key}', dict(id=f'{root}:{key}', area=root, name=name, kind=kind, desc=short(desc, 200)))['id']
    def main(cwd):
        spot = projects.place(cwd) if cwd else None
        if not spot: return None
        root, group = spot
        return agent(root, 'group/' + group, nice(group), 'main', f'Sessions in the {group} folder') if group else \
            agent(root, 'main', projects.name(root) + ' sessions', 'main', 'Your direct sessions with Claude in this project')
    def scheduled(aid):
        root = agents[aid]['area']
        return agent(root, 'scheduled', projects.name(root) + ' scheduled tasks', 'main', 'Sessions that a schedule on this computer started')
    # A project's own agent wins over a shared one with the same name, as in Claude Code.
    shared, own = agent_files(claude_dir / 'agents'), {}
    def owned(root):
        if root not in own: own[root] = {} if Path(root) / '.claude' == claude_dir else agent_files(Path(root) / '.claude/agents')
        return own[root]
    def specialist(root, kind, title=''):
        key = kind.split(':')[-1]
        if kind in HELPERS:
            for name, start in projects.helpers(root).items():
                if title.startswith(str(start)): return agent(root, 'helpers/' + name, short(name, 40), 'helper', f'Subagent runs whose task starts with "{start}"')
        if kind in HELPERS: return agent(root, 'helpers', projects.name(root) + ' helpers', 'helper', 'General-purpose subagents Claude starts for side work')
        if kind in shared and kind not in owned(root): root = SHARED
        return agent(root, 'agent/' + key, nice(key), 'specialist')

    # 1. Sessions known to the desktop app: these carry a status and a question.
    tasks, placed, newest = {}, {}, {}
    for o in records:
        if o.get('scheduledTaskId'): newest[o['scheduledTaskId']] = max(newest.get(o['scheduledTaskId'], 0), o.get('createdAt') or o.get('lastActivityAt') or 0)
    for o in records:
        aid = main(o.get('originCwd') or o.get('cwd') or '')
        if not aid: continue
        if o.get('scheduledTaskId'): aid = tasks[o['scheduledTaskId']] = scheduled(aid)
        placed[o['sessionId']] = aid
        if (o.get('lastActivityAt') or 0) < cut: continue
        p, archived = o.get('postTurnSummary') or {}, bool(o.get('isArchived'))
        state, title = p.get('status_category'), o.get('title') or 'Untitled session'
        if title.startswith('Local session') and p.get('status_detail'): title = short(p['status_detail'], 70)
        status = 'unknown' if not p else 'waiting' if state == 'blocked' and not archived else 'review' if state == 'review_ready' and not archived else 'done'
        # A later run of the same schedule makes an old run's question out of date.
        if status == 'waiting' and o.get('scheduledTaskId') and (o.get('createdAt') or o['lastActivityAt']) < newest[o['scheduledTaskId']]: status = 'done'
        runs.append(dict(id=o['sessionId'], agent=aid, t=o['lastActivityAt'], kind='session', title=short(title, 90), status=status, detail=short(p.get('status_detail')),
            ask=short(p.get('needs_action'), 400) if status == 'waiting' else '', routine=o.get('scheduledTaskId'), turns=o.get('completedTurns'), archived=archived,
            link='claude://claude.ai/epitaxy/' + o['sessionId'],
            pr=[dict(n=x.get('prNumber'), url=x['url']) for x in o.get('prs') or [] if isinstance(x, dict) and str(x.get('url', '')).startswith('https://')][-3:]))

    # 2. Transcripts: terminal sessions, subagent runs and tool use.
    # A continued copy of a session repeats its past calls, so read the older file first and count each call once.
    made = lambda p: getattr(p.stat(), 'st_birthtime', p.stat().st_mtime)
    sources, seen_calls = {}, set()
    for path in sorted((claude_dir / 'projects').glob('*/*.jsonl'), key=made):
        try:
            if path.stat().st_mtime * 1000 < cut: continue
            s = read_transcript(path)
        except OSError: continue
        aid = main(s['cwd'])
        if not aid: continue
        root, sid = agents[aid]['area'], by_cli.get(path.stem)
        aid = placed.get(sid, aid)
        tools[aid] |= {tool(n) for n, t in s['tools'].items() if t >= cut}
        if not sid:
            sid = path.stem
            if s['last'] >= cut: runs.append(dict(id=sid, agent=aid, t=s['last'], kind='session', title=short(s['title'] or 'Untitled session', 90), status='unknown', detail='', ask='',
                pr=[dict(n=n, url=u) for u, n in s['prs'].items()][-3:]))
        if s['last'] >= sources.get(sid, {}).get('last', 0): sources[sid] = dict(cli=path.stem, cwd=s['cwd'], path=str(path), last=s['last'])
        for cid, c in s['calls'].items():
            if c['t'] < cut or cid in seen_calls: continue
            seen_calls.add(cid)
            gid, mins = specialist(root, c['type'], str(c['title'] or '')), None
            sub = path.with_suffix('') / 'subagents' / f"agent-{c['agent']}.jsonl"
            if c['agent'] and re.fullmatch(r'[\w-]+', c['agent']) and sub.exists():
                x = read_subagent(sub); mins = max(0, round((x['last'] - c['t']) / 6e4))
                tools[gid] |= {tool(n) for n in x['tools']}
            runs.append(dict(id=cid, agent=gid, t=c['t'], kind='subagent', title=short(c['title'] or 'Subagent run', 90), status='failed' if c['failed'] else 'done', mins=mins, session=sid))

    # 3. Routines the desktop app runs on this computer.
    routines = []
    for f in app_dir.glob('**/scheduled-tasks.json'):
        for r in (load(f, {}) or {}).get('scheduledTasks', []):
            aid = tasks.get(r.get('id')) or main(r.get('cwd') or '')
            if not aid or not r.get('cronExpression'): continue
            aid = scheduled(aid)
            on = bool(r.get('enabled'))
            routines.append(dict(id=r['id'], agent=aid, title=short(r.get('displayName') or r['id'], 90), when=cron_words(r['cronExpression']), enabled=on,
                next=cron_next(r['cronExpression'], datetime.fromtimestamp(now / 1000)) if on else None, last=ms(r['lastRunAt']) if r.get('lastRunAt') else None))

    # 4. Keep the busiest projects, and list agents defined in them but not used lately.
    count = defaultdict(int)
    for x in runs + routines:
        if agents[x['agent']]['area'] != SHARED: count[agents[x['agent']]['area']] += 1
    roots = sorted(count, key=lambda r: -count[r])
    kept, left_out = roots[:MAX_PROJECTS], len(roots[MAX_PROJECTS:])
    for root in kept:
        for name, desc in owned(root).items():
            aid = specialist(root, name); agents[aid]['desc'] = agents[aid]['desc'] or desc
    for name, desc in shared.items(): agents[agent(SHARED, 'agent/' + name, nice(name), 'specialist')]['desc'] = desc
    # Page ids are p1, p2… so folder paths never leave this script.
    ids = {root: f'p{i + 1}' for i, root in enumerate(kept)}
    places = {p: root for root, p in ids.items()}
    if shared: ids[SHARED] = SHARED
    used = {x['agent'] for x in runs + routines}
    keep = {a['id'] for a in agents.values() if a['area'] in ids and (a['id'] in used or a['kind'] == 'specialist' or a['id'].endswith(':main'))}
    if private is not None: private.update(places=places, sessions=sources)
    swap = lambda aid: ids[agents[aid]['area']] + aid[len(agents[aid]['area']):]
    seen, labels = defaultdict(int), {}
    for r in kept: seen[projects.name(r)] += 1
    for r in kept: labels[r] = projects.name(r) if seen[projects.name(r)] == 1 else '/'.join(r.split('/')[-2:])
    order = {'main': 0, 'specialist': 1, 'helper': 2}
    return dict(generated=now, days=days, left_out=left_out, desktop=bool(records),
        areas=[dict(id=ids[r], name=short(labels[r], 24), color=projects.color(r) or COLORS[i]) for i, r in enumerate(kept)] + ([dict(id=SHARED, name='Shared agents', color='#dbe6ff', shared=True)] if shared else []),
        agents=[{**a, 'id': swap(a['id']), 'area': ids[a['area']], 'conns': sorted(t for t in tools[a['id']] if t)} for a in sorted(agents.values(), key=lambda a: (order[a['kind']], a['name'])) if a['id'] in keep],
        runs=[{**r, 'agent': swap(r['agent'])} for r in sorted(runs, key=lambda r: -r['t']) if r['agent'] in keep],
        routines=[{**r, 'agent': swap(r['agent'])} for r in routines if r['agent'] in keep])


# ── serving ──────────────────────────────────────────────────────────────────
def make_server(port, get_data, chats=None):
    lock = threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            # Only answer to a local name, so another website can't read the map through DNS tricks.
            host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
            if host not in ('127.0.0.1', 'localhost'): return self.reply(403, 'text/plain', b'Local use only')
            path = self.path.split('?')[0]
            if path == '/data.json':
                try:
                    with lock: body = json.dumps(get_data(), ensure_ascii=False).encode()
                except Exception as e:
                    print('Could not read the records:', repr(e), file=sys.stderr)
                    return self.reply(500, 'text/plain', b'Could not read the records')
                return self.reply(200, 'application/json', body)
            if path in WEB: return self.reply(200, WEB[path][1], (HERE / 'web' / WEB[path][0]).read_bytes())
            self.reply(404, 'text/plain', b'Not found')
        def do_POST(self):
            # Chat can start work on this computer, so only the page itself may ask: it must come
            # from this address and carry the key that only this page can read.
            host = self.headers.get('Host') or ''
            if not chats or host.rsplit(':', 1)[0] not in ('127.0.0.1', 'localhost') or self.headers.get('Origin') != 'http://' + host \
                    or not hmac.compare_digest((self.headers.get('X-Agent-Viz') or '').encode(), chats.token.encode()): return self.reply(403, 'text/plain', b'Not allowed')
            try: size = int(self.headers.get('Content-Length') or 0)
            except ValueError: size = -1
            if not 0 < size < 2_000_000: return self.reply(413, 'text/plain', b'Too large')
            try: q = json.loads(self.rfile.read(size))
            except ValueError: q = None
            if not isinstance(q, dict) or not self.path.startswith('/chat/'): return self.reply(400, 'text/plain', b'Bad request')
            try: code, out = 200, chats.handle(self.path[6:], q)
            except chat.Problem as e: code, out = 409, dict(error=str(e))
            try: self.reply(code, 'application/json', json.dumps(out, ensure_ascii=False).encode())
            except OSError: pass  # the page was closed while waiting
        def reply(self, code, kind, body):
            self.send_response(code)
            for k, v in (('Content-Type', kind + '; charset=utf-8'), ('Content-Length', str(len(body))), ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'),
                         ('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")): self.send_header(k, v)
            self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)

def main_cli(argv=None):
    ap = argparse.ArgumentParser(prog='agent_viz.py', description='A local map of your Claude Code projects, agents, runs and routines.')
    ap.add_argument('--demo', action='store_true', help='show made-up data instead of yours')
    ap.add_argument('--days', type=int, default=14, help='how far back to look (default 14)')
    ap.add_argument('--port', type=int, default=8790)
    ap.add_argument('--chat', action='store_true', help='add a chat box that runs Claude Code on this computer')
    ap.add_argument('--config', default=str(HERE / 'config.json'), help='optional settings file')
    ap.add_argument('--import-cloud', metavar='FILE', help='add cloud schedules that Claude listed for you, then stop')
    ap.add_argument('--no-open', action='store_true', help="don't open the browser")
    ap.add_argument('--export', metavar='FOLDER', help='write the page and its data to a folder, then stop')
    a = ap.parse_args(argv)
    if not 1 <= a.days <= 90: ap.error('--days must be between 1 and 90')
    config = load(a.config, {}) if os.path.exists(a.config) else {}
    if not isinstance(config, dict): ap.error(f'{a.config} is not a valid JSON object')
    if os.path.exists(a.config) and load(a.config) is None: ap.error(f'{a.config} is not valid JSON')
    cloud_file = Path(a.config).parent / 'cloud.json'
    if a.import_cloud:
        try: cloud = slim_cloud(Path(a.import_cloud).read_text(encoding='utf-8'), time.time() * 1000)
        except OSError as e: ap.error(f'{a.import_cloud}: {e.strerror}')
        if cloud is None: ap.error('that file does not hold a list of cloud schedules')
        cloud_file.write_text(json.dumps(cloud, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f"Saved the names and times of {len(cloud['schedules'])} cloud schedules. Refresh the map to see them.")
        groups = {}
        for r in live_schedules(cloud):
            if not {r['id'], r['group']} & set(config.get('cloud', {})): groups.setdefault(r['group'] or r['id'], []).append(r['name'])
        if groups: print('To put these under a project, add their IDs to "cloud" in config.json:', *(f"  {g}: {', '.join(n)}" for g, n in groups.items()), sep='\n')
        return
    chats = None
    if a.demo:
        from demo import demo_data as read  # its chat is a script inside the page
    else:
        def read(private=None):
            private = {} if private is None else private
            return add_cloud(collect(a.days, config, private=private), load(cloud_file), time.time() * 1000, a.days, config, private['places'])
        if a.chat and not a.export: chats = chat.Chats()
    def get_data():
        if not chats: return read()
        private = {}; return chats.learn(read(private=private), private)
    if a.export:
        out = Path(a.export); out.mkdir(parents=True, exist_ok=True)
        for name in ('index.html', 'app.js', 'chat.js', 'style.css'): shutil.copyfile(HERE / 'web' / name, out / name)
        (out / 'data.json').write_text(json.dumps(get_data(), ensure_ascii=False, indent=0), encoding='utf-8')
        print(f'Wrote {out}.' + ('' if a.demo else ' It contains your session titles and statuses: check data.json before sharing it.'))
        return
    try: server = make_server(a.port, get_data, chats)
    except OSError: sys.exit(f'Port {a.port} is in use. Try --port {a.port + 1}.')
    url = f'http://127.0.0.1:{a.port}'
    print(f'agent-viz is running at {url}  (Ctrl+C to stop)')
    if not a.no_open: webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: print()
    finally:
        if chats: chats.end()

if __name__ == '__main__': main_cli()
