import http.client, json, os, stat, sys, tempfile, threading, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent_viz as av, chat

# Stands in for the `claude` command: same JSON lines, no model.
FAKE = '''#!%s
import json, sys
say = lambda **o: print(json.dumps(o), flush=True)
say(type='system', subtype='init', session_id='new-session')
for line in sys.stdin:
    o = json.loads(line)
    if o['type'] == 'user':
        t = o['message']['content']
        if t == 'ask': say(type='control_request', request_id='r1', request=dict(subtype='can_use_tool', tool_name='Bash', input=dict(command='ls'))); continue
        if t == 'crash': print('it broke', file=sys.stderr); sys.exit(3)
        if t == 'signed out': say(type='assistant', message=dict(model='<synthetic>', content=[dict(type='text', text='OAuth session expired')])); say(type='result', is_error=True, result='OAuth session expired'); continue
        reply = 'args ' + ' '.join(sys.argv[1:])
    elif o['type'] == 'control_response': reply = json.dumps(o['response']['response'])
    else: say(type='result', is_error=True, result='interrupted'); continue
    say(type='stream_event', event=dict(delta=dict(type='text_delta', text=reply[:3])))
    say(type='assistant', message=dict(content=[dict(type='text', text=reply)])); say(type='result', is_error=False)
''' % sys.executable

@unittest.skipIf(os.name == 'nt', 'the stand-in is a Unix script')
class ChatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = Path(tmp.name)
        fake = self.dir / 'claude'; fake.write_text(FAKE); fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        self.c = chat.Chats(str(fake)); self.addCleanup(self.c.end); self.c.places['p'] = ('Shop', str(self.dir)); self.seen = 0
    def send(self, text, **kw): return self.c.handle('send', dict(text=text, **(kw or dict(place='p'))))['chat']
    def until(self, test):
        end, got = time.time() + 10, []
        while time.time() < end:
            r = self.c.poll(dict(after=self.seen), 1); self.seen = r['seq']; got += r['events']
            if any(test(e) for e in got): return got
        self.fail(f'nothing arrived: {got}')
    def idle(self): return self.until(lambda e: e['type'] == 'chat' and e['state'] == 'idle')
    def texts(self, got, kind='text'): return [e['text'] for e in got if e['type'] == kind]

    def test_reply_replaces_its_draft(self):
        self.send('hello'); got = self.idle()
        self.assertIn('--permission-prompt-tool stdio --permission-mode manual', self.texts(got)[0])
        self.assertEqual(self.texts(self.c.poll(dict(after=0), 1)['events'], 'delta'), [])
    def test_auto_is_passed_on(self):
        self.send('hello', place='p', mode='auto'); self.assertIn('--permission-prompt-tool stdio --permission-mode auto', self.texts(self.idle())[0])
    def test_nothing_is_allowed_without_an_answer(self):
        for allow, word in ((True, '"allow"'), (False, '"deny"')):
            c = self.send('ask'); self.until(lambda e: e['type'] == 'ask'); self.assertEqual(self.c.chats[c].state, 'asking')
            with self.assertRaises(chat.Problem): self.send('more', chat=c)
            self.c.handle('answer', dict(chat=c, req='r1', allow=allow)); self.assertIn(word, self.texts(self.idle())[0])
        with self.assertRaises(chat.Problem): self.c.handle('answer', dict(chat=c, req='r1', allow=True))
    def test_stop_is_not_an_error(self):
        c = self.send('ask'); self.until(lambda e: e['type'] == 'ask'); self.c.handle('stop', dict(chat=c)); self.assertEqual(self.texts(self.idle(), 'error'), [])
    def test_problems_are_shown_once(self):
        self.send('crash'); self.assertEqual(self.texts(self.idle(), 'error'), ['it broke'])
        self.send('signed out'); e = [e for e in self.idle() if e['type'] == 'error']; self.assertEqual([x['sign_in'] for x in e], [True])
    def test_continuing_works_on_a_copy(self):
        path = self.dir / 'old.jsonl'
        path.write_text('\n'.join(json.dumps(x) for x in [dict(type='user', message=dict(content='Old <question>')), dict(type='user', message=dict(content='<system-reminder>x</system-reminder>')),
            dict(type='assistant', message=dict(content=[dict(type='text', text='Old answer')])), dict(type='assistant', isSidechain=True, message=dict(content='hidden'))]))
        self.c.sessions['s'] = dict(cli='old', cwd=str(self.dir), path=str(path), title='Old', place='Shop')
        c = self.c.handle('open', dict(session='s'))['chat']; self.assertEqual(self.c.handle('open', dict(session='s'))['chat'], c)
        ev = self.c.poll(dict(after=0), 1)['events']; self.assertEqual((self.texts(ev, 'user'), self.texts(ev)), (['Old <question>'], ['Old answer'])); self.seen = self.c.seq
        self.send('hi', chat=c); self.assertIn('--resume old --fork-session', self.texts(self.idle())[0])
        self.c.chats[c].end(); self.send('hi', chat=c); self.assertTrue(self.texts(self.idle())[0].endswith('--resume new-session'))
    def test_rejects_unknown_settings(self):
        for q in (dict(place='x'), dict(place='p', mode='bypassPermissions'), dict(place='p', model='--evil')):
            with self.assertRaises(chat.Problem): self.send('hi', **q)
        self.assertEqual(self.c.chats, {})
    def test_quiet_chats_make_room(self):
        for _ in range(chat.MAX_LIVE + 2): self.send('hello'); self.idle()
        self.assertEqual(sum(1 for c in self.c.chats.values() if c.proc), chat.MAX_LIVE)

    def test_only_the_page_can_ask(self):
        s = av.make_server(0, dict, self.c); threading.Thread(target=s.serve_forever, daemon=True).start(); self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        host = f'localhost:{s.server_port}'; good = {'Host': host, 'Origin': 'http://' + host, 'X-Agent-Viz': self.c.token}
        def post(**change):
            h = {k: v for k, v in {**good, **{k.replace('_', '-'): v for k, v in change.items()}}.items() if v is not None}
            c = http.client.HTTPConnection('127.0.0.1', s.server_port); c.request('POST', '/chat/send', '{"place":"nope","text":"x"}', h); r = c.getresponse(); r.read(); c.close(); return r.status
        self.assertEqual(post(), 409)  # allowed in, then told the project is unknown
        self.assertEqual([post(Origin=None), post(Origin='http://evil.example'), post(Origin='null'), post(X_Agent_Viz=None), post(X_Agent_Viz='wrong'), post(Host='evil.example', Origin='http://evil.example')], [403] * 6)
    def test_folder_paths_stay_private(self):
        data = dict(areas=[dict(id='p1', name='Shop')], agents=[dict(id='p1:main', area='p1')], runs=[dict(id='s', agent='p1:main', title='T')])
        out = self.c.learn(data, dict(places={'p1': '/secret/shop'}, sessions={'s': dict(cli='c', cwd='/secret/shop', path='/secret/x')}))
        self.assertNotIn('secret', json.dumps(out)); self.assertTrue(out['runs'][0]['chat'])

if __name__ == '__main__': unittest.main()
