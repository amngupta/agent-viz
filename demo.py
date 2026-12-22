"""Made-up data for `agent_viz.py --demo`. Every name here is invented."""
import random, time

PROJECTS = [('p1', 'Lantern shop', '#5b8cff', 1.0), ('p2', 'Trail guide app', '#b08cff', .55), ('p3', 'Recipe archive', '#ff6b8a', .35),
            ('p4', 'Garden sensors', '#22c3b6', .3), ('p5', 'Thesis notes', '#f6c453', .15), ('cloud0', 'House move', '#8fd3ff', .1), ('shared', 'Shared agents', '#dbe6ff', .1)]
AGENTS = [('p1', 'main', 'Lantern shop sessions', 'main', ['Browser', 'Stripe']), ('p1', 'group/storefront', 'Storefront', 'main', ['Figma', 'Browser']),
          ('p1', 'agent/test-writer', 'Test writer', 'specialist', []), ('p1', 'agent/reviewer', 'Code reviewer', 'specialist', ['GitHub']),
          ('p1', 'agent/copy-editor', 'Copy editor', 'specialist', ['Google Docs']), ('p1', 'helpers', 'Lantern shop helpers', 'helper', ['Web search']),
          ('p2', 'main', 'Trail guide app sessions', 'main', ['iOS Simulator', 'Supabase']), ('p2', 'agent/map-checker', 'Map checker', 'specialist', ['Web search']),
          ('p2', 'agent/accessibility', 'Accessibility', 'specialist', []), ('p2', 'helpers', 'Trail guide app helpers', 'helper', []),
          ('p3', 'main', 'Recipe archive sessions', 'main', ['Google Drive']), ('p3', 'agent/importer', 'Importer', 'specialist', ['Google Drive']),
          ('p4', 'main', 'Garden sensors sessions', 'main', ['Terminal']), ('p4', 'agent/data-checker', 'Data checker', 'specialist', ['Supabase']),
          ('p5', 'main', 'Thesis notes sessions', 'main', ['Web search', 'Google Docs']),
          ('p1', 'scheduled', 'Lantern shop scheduled tasks', 'main', ['Terminal']), ('p4', 'scheduled', 'Garden sensors scheduled tasks', 'main', ['Supabase']),
          ('p1', 'cloud', 'Lantern shop in the cloud', 'main', ['Google Drive']), ('p2', 'cloud', 'Trail guide app in the cloud', 'main', []), ('cloud0', 'cloud', 'House move in the cloud', 'main', ['Google Docs']),
          ('shared', 'agent/design-reviewer', 'Design reviewer', 'specialist', ['Browser']), ('shared', 'agent/security-reviewer', 'Security reviewer', 'specialist', [])]
TITLES = {'p1': ['Speed up checkout', 'Fix the gift-wrap total', 'Add a returns page', 'Tidy product photos', 'Update shipping rules'],
          'p2': ['Offline maps', 'Fix the elevation chart', 'New onboarding', 'Trim app size'], 'p3': ['Import handwritten cards', 'Merge duplicate recipes', 'Search by ingredient'],
          'p4': ['Soil moisture alerts', 'Replace the logger', 'Weekly garden report'], 'p5': ['Outline chapter two', 'Check citations']}
WORK = ['Check edge cases', 'Review the change', 'Read the module', 'Write missing tests', 'Compare options', 'Summarise findings', 'Look for regressions']
DONE = ['Merged and live', 'Tests pass; nothing left to do', 'Draft written, not yet reviewed', 'Fix confirmed in the browser']
ASKS = [('p1', 2, 'Fix the gift-wrap total', 'Fix ready; waiting for a go-ahead', 'The fix is ready. Should I open a pull request, or do you want to try it first?'),
        ('p2', 9, 'Offline maps', 'Two storage options compared', 'Should offline maps keep the last three regions, or let people choose?'),
        ('p4', 30, 'Replace the logger', 'Old readings not yet moved', 'Can I delete the old readings once the copy is checked?'),
        ('p3', 210, 'Merge duplicate recipes', '14 pairs need a decision', 'Which version should win when both have notes?')]
ROUTINES = [('nightly-tests', 'p1:scheduled', 'Nightly test run', 'Daily 02:00', 24), ('stock-check', 'p1:scheduled', 'Low stock check', 'Mon–Fri 09:00', 24),
            ('garden-report', 'p4:scheduled', 'Weekly garden report', 'Sun 18:00', 168),
            ('trail-news', 'p2:cloud', 'Morning trail news', 'Daily 07:00 (London)', 24), ('order-digest', 'p1:cloud', 'Shop order digest', 'Mon–Fri 17:00 (London)', 24),
            ('flat-listings', 'cloud0:cloud', 'New flat listings', 'Sat 09:00 (London)', 168)]

def demo_data():
    rnd, now, H = random.Random(7), time.time() * 1000, 36e5
    share, runs = {p[0]: p[3] for p in PROJECTS}, []
    when = lambda: now - rnd.random() ** 1.5 * 14 * 24 * H - H
    for i, (area, hours, title, detail, ask) in enumerate(ASKS):
        runs.append(dict(id=f'ask{i}', agent=f'{area}:main', t=now - hours * H, kind='session', title=title, status='waiting', detail=detail, ask=ask, turns=rnd.randint(4, 30)))
    for area, key, name, kind, _ in AGENTS:
        if key in ('scheduled', 'cloud') or kind != 'main': continue
        for i in range(int(4 + 14 * share[area])):
            runs.append(dict(id=f'{area}-{key}-{i}', agent=f'{area}:{key}', t=when(), kind='session', title=rnd.choice(TITLES[area]), status='review' if i == 1 else 'done', detail=rnd.choice(DONE), ask='', turns=rnd.randint(2, 40)))
    for rid, who, *_, every in ROUTINES:
        for i in range(min(10, int(14 * 24 / every))):
            runs.append(dict(id=f'{rid}-{i}', agent=who, t=now - (5 + i * every) * H, kind='session', title=next(r[2] for r in ROUTINES if r[0] == rid), status='done', detail='Finished with no problems', ask='', routine=rid, turns=1))
    parents = {p[0]: [r for r in runs if r['agent'].startswith(p[0] + ':')] for p in PROJECTS}
    parents['shared'] = [r for r in runs if r['agent'] in ('p1:main', 'p1:group/storefront', 'p2:main', 'p4:main')]
    for area, key, name, kind, _ in AGENTS:
        if kind == 'main': continue
        for i in range(int(8 + rnd.randint(14, 34) * share[area] * (1.6 if kind == 'helper' else 1))):
            p = rnd.choice(parents[area])
            runs.append(dict(id=f'{area}-{key}-{i}', agent=f'{area}:{key}', t=max(now - 13.9 * 24 * H, p['t'] - rnd.random() * 2 * H), kind='subagent', title=rnd.choice(WORK), status='failed' if rnd.random() < .02 else 'done', mins=rnd.randint(1, 25), session=p['id']))
    return dict(generated=now, days=14, left_out=0, desktop=True, demo=True, areas=[dict(id=p[0], name=p[1], color=p[2], cloud=p[0] == 'cloud0', shared=p[0] == 'shared') for p in PROJECTS],
        agents=[dict(id=f'{a[0]}:{a[1]}', area=a[0], name=a[2], kind=a[3], desc='An invented agent for the demo', conns=a[4]) for a in AGENTS],
        runs=sorted(runs, key=lambda r: -r['t']),
        routines=[dict(id=r[0], agent=r[1], title=r[2], when=r[3], enabled=True, next=now + (r[4] - 5) * H, last=now - 5 * H,
            conns=next(a[4] for a in AGENTS if f'{a[0]}:{a[1]}' == r[1]) if r[1].endswith(':cloud') else []) for r in ROUTINES])

