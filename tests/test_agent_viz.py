import http.client, json, sys, tempfile, threading, unittest
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent_viz as av
from demo import demo_data

NOW = datetime(2026, 1, 15, 12, tzinfo=timezone.utc).timestamp() * 1000
iso = lambda hours: datetime.fromtimestamp(NOW / 1000 - hours * 3600, timezone.utc).isoformat().replace('+00:00', 'Z')

class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name).resolve() / 'home'; self.claude = self.home / '.claude'; self.app = self.home / 'app'
        self.shop = self.home / 'code/shop'
        (self.shop / '.git').mkdir(parents=True); (self.shop / 'web').mkdir()
        (self.shop / '.claude/agents').mkdir(parents=True)
        (self.shop / '.claude/agents/test-writer.md').write_text('---\nname: test-writer\ndescription: Writes tests\n---\n')
        (self.shop / '.claude/agents/unused-one.md').write_text('---\ndescription: Never ran\n---\n')
        self.app.mkdir()
    def transcript(self, name, cwd, extra=(), hours=1):
        d = self.claude / 'projects/x'; d.mkdir(parents=True, exist_ok=True)
        lines = [dict(type='user', cwd=str(cwd), timestamp=iso(hours), message=dict(content='SECRET PROMPT'))] + list(extra)
        (d / f'{name}.jsonl').write_text('\n'.join(json.dumps(x) for x in lines) + '\nnot json\n')
    def collect(self, **config):
        # File times are "now", so only the record times decide what is in range.
        return av.collect(14, config, self.claude, self.app, self.home, NOW)

class Collect(Fixture):
    def test_terminal_only(self):
        use = dict(type='assistant', timestamp=iso(1), message=dict(content=[
            dict(type='tool_use', id='t1', name='Agent', input=dict(prompt='SECRET', subagent_type='test-writer', description='Cover checkout')),
            dict(type='tool_use', id='t2', name='mcp__github__list', input={}), dict(type='tool_use', id='t3', name='mcp__ccd_turn__x', input={})]))
        self.transcript('s1', self.shop, [use, dict(type='custom-title', customTitle='Fix checkout')])
        d = self.collect(); names = {a['name']: a for a in d['agents']}
        self.assertEqual([a['name'] for a in d['areas']], ['shop']); self.assertFalse(d['desktop'])
        self.assertEqual({r['title'] for r in d['runs']}, {'Fix checkout', 'Cover checkout'})
        self.assertIn('Unused one', names); self.assertEqual(names['Test writer']['desc'], 'Writes tests')
        self.assertEqual(names['shop sessions']['conns'], ['Github'])
        self.assertNotIn('SECRET', json.dumps(d)); self.assertNotIn(str(self.home), json.dumps(d))
    def test_shared_agents_have_their_own_area(self):
        (self.claude / 'agents').mkdir(parents=True)
        for n in ('ui-check', 'test-writer', 'idle-one'): (self.claude / f'agents/{n}.md').write_text(f'---\nname: {n}\ndescription: Shared {n}\n---\n')
        use = lambda i, k: dict(type='assistant', timestamp=iso(1), message=dict(content=[dict(type='tool_use', id=i, name='Agent', input=dict(prompt='x', subagent_type=k, description=k + i))]))
        self.transcript('a', self.shop, [use('1', 'ui-check'), use('2', 'test-writer')]); self.transcript('b', self.home / 'code/other', [use('3', 'ui-check'), use('4', 'test-writer')])
        self.transcript('c', self.home, [use('5', 'ui-check')])
        private = {}; d = av.collect(14, {}, self.claude, self.app, self.home, NOW, private); area = {a['id']: a['area'] for a in d['agents']}
        self.assertEqual([a['name'] for a in d['areas'] if a.get('shared')], ['Shared agents']); self.assertNotIn('shared', private['places'])
        self.assertEqual({a['id']: a['desc'] for a in d['agents'] if a['area'] == 'shared'}, {f'shared:agent/{n}': f'Shared {n}' for n in ('ui-check', 'test-writer', 'idle-one')})
        self.assertEqual({r['title']: area[r['agent']] == 'shared' for r in d['runs'] if r['kind'] == 'subagent'}, {'ui-check1': True, 'test-writer2': False, 'ui-check3': True, 'test-writer4': True, 'ui-check5': True})
        self.assertNotIn(str(self.home), json.dumps(d))
    def test_subfolders_and_worktrees_join_their_project(self):
        self.transcript('a', self.shop / 'web'); self.transcript('b', self.shop / '.claude/worktrees/quiet-fox'); self.transcript('c', self.home / 'code/other')
        d = self.collect()
        self.assertEqual(sorted(a['name'] for a in d['areas']), ['other', 'shop'])
        self.assertEqual(sorted(a['name'] for a in d['agents'] if a['kind'] == 'main'), ['Web', 'other sessions', 'shop sessions'])
    def test_a_continued_copy_does_not_repeat_runs(self):
        use = dict(type='assistant', timestamp=iso(1), message=dict(content=[dict(type='tool_use', id='t1', name='Agent', input=dict(prompt='x', description='Once'))]))
        self.transcript('a', self.shop, [use]); self.transcript('b', self.shop, [use])
        self.assertEqual([r['title'] for r in self.collect()['runs']].count('Once'), 1)
    def test_old_sessions_are_left_out(self):
        self.transcript('a', self.shop, hours=24 * 20); self.assertEqual(self.collect()['runs'], [])
    def test_config_names_and_hides(self):
        self.transcript('a', self.shop); self.transcript('b', self.home / 'code/other')
        d = self.collect(projects={'~/code/shop': {'name': 'My shop', 'color': '#123456'}}, hide=['~/code/other'])
        self.assertEqual([(a['name'], a['color']) for a in d['areas']], [('My shop', '#123456')])
    def test_desktop_records_add_status_and_routines(self):
        self.transcript('cli1', self.shop)
        (self.app / 'local_1.json').write_text(json.dumps(dict(sessionId='local_1', cliSessionId='cli1', cwd=str(self.shop), title='Ship it', lastActivityAt=NOW - 1e6, scheduledTaskId='nightly',
            postTurnSummary=dict(status_category='blocked', status_detail='Ready', needs_action='Open a PR?'))))
        (self.app / 'scheduled-tasks.json').write_text(json.dumps(dict(scheduledTasks=[dict(id='nightly', displayName='Nightly', cronExpression='0 2 * * *', enabled=True, cwd=str(self.shop))])))
        d = self.collect(); self.assertEqual(len(d['runs']), 1)
        self.assertEqual((d['runs'][0]['status'], d['runs'][0]['ask']), ('waiting', 'Open a PR?')); self.assertEqual(d['routines'][0]['when'], 'Daily 02:00')

    def test_scheduled_runs_have_their_own_agent_and_only_the_newest_waits(self):
        for i, at in (('1', NOW - 9e7), ('2', NOW - 1e6)):
            (self.app / f'local_{i}.json').write_text(json.dumps(dict(sessionId='local_' + i, cwd=str(self.shop), title='Nightly', createdAt=at, lastActivityAt=at + 10, scheduledTaskId='nightly', postTurnSummary=dict(status_category='blocked', needs_action='Go on?'))))
        d = self.collect(); self.assertEqual([(r['status'], r['ask']) for r in d['runs']], [('waiting', 'Go on?'), ('done', '')])
        self.assertEqual({a['name'] for a in d['agents'] if a['id'] == d['runs'][0]['agent']}, {'shop scheduled tasks'})
    def test_helpers_can_be_grouped_by_task_name(self):
        use = lambda i, d: dict(type='tool_use', id=i, name='Agent', input=dict(prompt='x', description=d))
        self.transcript('a', self.shop, [dict(type='assistant', timestamp=iso(1), message=dict(content=[use('t1', 'Check links'), use('t2', 'Look around')]))])
        d = self.collect(projects={'~/code/shop': {'helpers': {'Checks': 'Check '}}}); names = {a['id']: a['name'] for a in d['agents']}
        self.assertEqual({r['title']: names[r['agent']] for r in d['runs'] if r['kind'] == 'subagent'}, {'Check links': 'Checks', 'Look around': 'shop helpers'})

class Cloud(unittest.TestCase):
    raw = 'HTTP 200\n' + json.dumps(dict(data=[dict(id='t1', name='Digest', enabled=True, cron_expression='CRON_TZ=Asia/Dubai 0 8 * * 1-5', next_run_at='2026-01-16T04:00:00Z', last_fired_at=iso(8), last_run=dict(status='X_FAILED'), derived_state=dict(prompt='SECRET')),
        dict(id='t2', name='Old', enabled=False, cron_expression='0 5 * * 0', next_run_at='2026-01-18T05:00:00Z', last_fired_at=iso(24 * 90))])) + '\n\nnote'
    def test_import_keeps_names_and_times_only(self):
        c = av.slim_cloud(self.raw, NOW); self.assertNotIn('SECRET', json.dumps(c)); self.assertIsNone(av.slim_cloud('nothing here', NOW)); self.assertIsNone(av.slim_cloud('{"a":1}', NOW))
        d = av.add_cloud(dict(areas=[], agents=[], runs=[], routines=[]), c, NOW, 14)
        self.assertEqual([(r['when'], r['enabled'], bool(r['next'])) for r in d['routines']], [('Mon–Fri 08:00 (Dubai)', True, True), ('Sun 05:00 (UTC)', False, False)])
        self.assertEqual([(r['title'], r['status']) for r in d['runs']], [('Digest', 'failed')])
    def test_schedules_go_to_their_project(self):
        row = lambda i, name, on, group, cron='0 8 * * *': dict(id=i, name=name, enabled=on, cron=cron, group=group, last=None, next=None)
        cloud = dict(updated=NOW, schedules=[row('a', 'Digest', True, 'g1'), row('b', 'Digest (old copy)', False, 'g9'), row('c', 'Flats', True, 'g2'), row('d', 'Loose', True, 'g3'), row('e', 'Paused only', False, 'g1', '0 9 * * *')])
        data = dict(areas=[dict(id='p1', name='shop', color='#5b8cff')], agents=[], runs=[], routines=[])
        d = av.add_cloud(data, cloud, NOW, 14, dict(cloud={'g1': '~/code/shop', 'g2': 'House move'}), {'p1': str(Path.home() / 'code/shop').replace('\\', '/')})
        self.assertEqual([a['name'] for a in d['areas']], ['shop', 'House move', 'Claude cloud'])
        self.assertEqual([(r['title'], r['agent']) for r in d['routines']], [('Digest', 'p1:cloud'), ('Flats', 'cloud1:cloud'), ('Loose', 'cloud2:cloud'), ('Paused only', 'p1:cloud')])
    def test_connectors_named_in_a_schedule_are_shown(self):
        row = lambda i, name, prompt, **k: dict(id=i, name=name, enabled=True, cron_expression='0 8 * * *', derived_state=dict(prompt=prompt), **k)
        c = av.slim_cloud(json.dumps(dict(data=[row('a', 'Sheet', 'Get SECRET with the Google Drive connector, not from Slack'), row('b', 'Post', 'x', mcp_connections=[dict(name='Acme CRM', url='SECRET')])])), NOW)
        self.assertNotIn('SECRET', json.dumps(c)); self.assertEqual([s['conns'] for s in c['schedules']], [['Google Drive'], ['Acme CRM']])
        d = av.add_cloud(dict(areas=[], agents=[], runs=[], routines=[]), c, NOW, 14); self.assertEqual([a['conns'] for a in d['agents']], [['Acme CRM', 'Google Drive']]); self.assertEqual([r['conns'] for r in d['routines']], [['Google Drive'], ['Acme CRM']])
    def test_nothing_imported_changes_nothing(self):
        self.assertEqual(av.add_cloud(dict(areas=[]), None, NOW, 14), dict(areas=[]))

class Places(unittest.TestCase):
    def test_temporary_folders_are_left_out(self):
        p = av.Projects('/nowhere/home', {})
        for t in ('/tmp/x', '/tmp', tempfile.gettempdir() + '/x', str(Path(tempfile.gettempdir()).resolve() / 'x')): self.assertIsNone(p.place(t))
        self.assertEqual(p.place('/nowhere/home/tmpfoo'), ('/nowhere/home/tmpfoo', ''))

class Cron(unittest.TestCase):
    at = datetime(2026, 1, 15, 12, 0)  # a Thursday
    def next(self, e): return datetime.fromtimestamp(av.cron_next(e, self.at) / 1000)
    def test_next(self):
        self.assertEqual(self.next('30 9 * * 1-5'), datetime(2026, 1, 16, 9, 30)); self.assertEqual(self.next('0 18 * * 0'), datetime(2026, 1, 18, 18))
        self.assertEqual(self.next('0 18 * * 7'), datetime(2026, 1, 18, 18)); self.assertEqual(self.next('*/20 * * * *'), datetime(2026, 1, 15, 12, 20))
        self.assertEqual(self.next('0 7 * 10,11 *'), datetime(2026, 10, 1, 7)); self.assertIsNone(av.cron_next('nonsense', self.at))
    def test_words(self):
        self.assertEqual(av.cron_words('0 11 * * 1-5'), 'Mon–Fri 11:00'); self.assertEqual(av.cron_words('*/5 * * * *'), '*/5 * * * *')

class Server(unittest.TestCase):
    def test_only_answers_locally_and_serves_known_files(self):
        s = av.make_server(0, demo_data); threading.Thread(target=s.serve_forever, daemon=True).start(); self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        def get(path, host='localhost'):
            c = http.client.HTTPConnection('127.0.0.1', s.server_port); c.request('GET', path, headers={'Host': host}); r = c.getresponse(); body = r.read(); c.close(); return r.status, body
        self.assertEqual(get('/')[0], 200); self.assertEqual(get('/data.json', 'evil.example')[0], 403); self.assertEqual(get('/../agent_viz.py')[0], 404)
        d = json.loads(get('/data.json')[1]); ids = {a['id'] for a in d['agents']}
        self.assertTrue(d['demo'] and all(r['agent'] in ids for r in d['runs'] + d['routines'])); self.assertEqual(len({r['id'] for r in d['runs']}), len(d['runs']))

if __name__ == '__main__': unittest.main()
