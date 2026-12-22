// agent-viz chat panel. app.js calls agentVizChat() once the map's data is loaded.
// With `--chat` it talks to chat.py; with demo data it plays a script inside the page.
window.agentVizChat = (D, map) => {
const $ = (id) => document.getElementById(id), esc = map.esc;
if (!D.chat && !D.demo) return null;
const chats = new Map(); // id → { about, events }
let current = null, seq = 0, busy = false;

// ───────────────────────── Talking to the server ─────────────────────────
async function post(action, body) {
  const r = await fetch('chat/' + action, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Agent-Viz': D.chat.token }, body: JSON.stringify(body) });
  if (r.status === 403) throw Object.assign(new Error('agent-viz was restarted. Reload this page to carry on.'), { gone: true });
  const o = await r.json().catch(() => ({})); if (!r.ok) throw new Error(o.error || 'agent-viz could not do that.');
  return o;
}
async function follow() {
  for (let wait = 1; ;) {
    try { const o = await post('poll', { after: seq }); seq = o.seq; take(o.events); line(''); wait = 1; }
    catch (e) {
      if (e.gone) return line(e.message);
      line('Can’t reach agent-viz. Check that it is still running.');
      await new Promise((r) => setTimeout(r, wait * 1000)); wait = Math.min(15, wait * 2);
    }
  }
}
const call = D.demo ? demo() : post;
async function act(action, body) {
  try { return await call(action, body); }
  catch (e) { line(e.message); return null; }
}

// ───────────────────────── Events ─────────────────────────
function take(events) {
  events.forEach(({ chat, ...e }) => {
    if (e.type === 'closed') { chats.delete(chat); if (current === chat) current = null; return; }
    const c = chats.get(chat) || { about: {}, events: [] }; chats.set(chat, c);
    if (e.type === 'chat') c.about = e;
    else if (e.type === 'tool_done') { const t = c.events.find((x) => x.type === 'tool' && x.id === e.id); if (t) t.done = e.failed ? 'failed' : 'done'; }
    else if (e.type === 'answered') { const a = c.events.find((x) => x.type === 'ask' && x.req === e.req); if (a) { a.how = e.how; a.answers = e.answers; } }
    else if (e.type === 'delta') { const l = c.events.at(-1); if (l?.type === 'draft') l.text += e.text; else c.events.push({ type: 'draft', text: e.text }); }
    else { if (e.type === 'text') c.events = c.events.filter((x) => x.type !== 'draft'); c.events.push(e); }
  });
  if (events.length) draw();
}

// ───────────────────────── Text ─────────────────────────
// A small, safe subset of Markdown: everything is escaped before any tag is added.
function inline(s) {
  const code = [];
  return esc(s).replace(/`([^`\n]+)`/g, (_, c) => `\u0001${code.push(c) - 1}\u0001`)
    .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>').replace(/(^|[\s(])\*([^*\s][^*\n]*)\*/g, '$1<i>$2</i>')
    .replace(/\u0001(\d+)\u0001/g, (_, i) => `<code>${code[i]}</code>`);
}
function markdown(src) {
  const out = [], lines = src.replace(/\u0001/g, '').split('\n'); let m, list = null, para = [];
  const flush = () => { if (para.length) out.push(`<p>${para.map(inline).join('<br>')}</p>`); para = []; if (list) out.push(`</${list}>`); list = null; };
  const cells = (l) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => inline(c.trim()));
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if ((m = l.match(/^\s*(`{3,}|~{3,})/))) { flush(); const body = []; while (++i < lines.length && !lines[i].trim().startsWith(m[1])) body.push(lines[i]); out.push(`<pre>${esc(body.join('\n'))}</pre>`); }
    else if (l.includes('|') && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$/.test(lines[i + 1] || '')) {
      flush(); let h = `<tr>${cells(l).map((c) => `<th>${c}</th>`).join('')}</tr>`; i++;
      while (lines[i + 1]?.includes('|')) h += `<tr>${cells(lines[++i]).map((c) => `<td>${c}</td>`).join('')}</tr>`;
      out.push(`<div class="tbl"><table>${h}</table></div>`);
    } else if ((m = l.match(/^#{1,6}\s+(.*)/))) { flush(); out.push(`<p class="h">${inline(m[1])}</p>`); }
    else if ((m = l.match(/^\s*([-*]|\d+[.)])\s+(.*)/))) {
      const kind = /\d/.test(m[1]) ? 'ol' : 'ul'; if (para.length || list !== kind) { flush(); list = kind; out.push(kind === 'ol' ? `<ol start="${parseInt(m[1], 10)}">` : '<ul>'); }
      out.push(`<li>${inline(m[2])}</li>`);
    } else if (!l.trim()) flush();
    else { if (list) flush(); para.push(l); }
  }
  flush(); return out.join('');
}

// ───────────────────────── Drawing ─────────────────────────
const PLAIN = { Bash: 'Run a command', Edit: 'Edit a file', Write: 'Write a file', Read: 'Read a file', WebFetch: 'Read a web page', WebSearch: 'Search the web', ExitPlanMode: 'Start on this plan', AskUserQuestion: 'Ask you a question' };
const toolName = (n) => PLAIN[n] || n.replace(/^mcp__/, '').replace(/__/g, ': ').replace(/_/g, ' ');
function askCard(e) {
  const qs = e.name === 'AskUserQuestion' && Array.isArray(e.input.questions) ? e.input.questions : null;
  if (e.how) return `<div class="cask done">${esc(qs ? 'Question' : toolName(e.name))} · ${esc(qs && e.how === 'allowed' ? Object.values(e.answers || {}).join('; ') || 'answered' : e.how)}</div>`;
  if (qs) return `<form class="cask" data-req="${esc(e.req)}">${qs.map((q, i) => `<fieldset><legend>${esc(q.question)}</legend>${(q.options || []).map((o) => `<label><input type="${q.multiSelect ? 'checkbox' : 'radio'}" name="q${i}" value="${esc(o.label)}"><span><b>${esc(o.label)}</b>${o.description ? `<br>${esc(o.description)}` : ''}</span></label>`).join('')}<input class="other" name="o${i}" placeholder="Or type an answer" aria-label="Another answer"></fieldset>`).join('')}<div class="acts"><button class="act p" data-allow="1">Answer</button><button type="button" class="act" data-allow="0">Skip</button></div></form>`;
  const plan = e.name === 'ExitPlanMode' && typeof e.input.plan === 'string';
  const rest = { ...e.input }; if (e.name === 'Bash') { delete rest.command; delete rest.description; }
  const body = plan ? markdown(e.input.plan) : (e.name === 'Bash' ? `${e.input.description ? `<p>${esc(e.input.description)}</p>` : ''}<pre>${esc(e.input.command)}</pre>` : '') +
    (Object.keys(rest).length ? `<pre>${esc(Object.entries(rest).map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v, null, 2)}`).join('\n'))}</pre>` : '');
  return `<form class="cask" data-req="${esc(e.req)}"><b>${esc(toolName(e.name))}?</b>${e.why ? `<p class="muted">${esc(e.why)}</p>` : ''}${body}<div class="acts"><button class="act p" data-allow="1">Allow once</button><button type="button" class="act" data-allow="0">Don’t allow</button></div></form>`;
}
const DRAWN = {
  user: (e) => `<div class="me">${esc(e.text)}</div>`,
  text: (e) => `<div class="it">${markdown(e.text)}</div>`, draft: (e) => `<div class="it">${markdown(e.text)}</div>`,
  tool: (e) => `<div class="ctool ${e.done || ''}"><span>${e.done === 'failed' ? '✕' : e.done ? '✓' : '…'}</span><span>${esc(toolName(e.name))}${e.line ? ` · ${esc(e.line)}` : ''}</span></div>`,
  ask: askCard, note: (e) => `<div class="cnote">${esc(e.text)}</div>`,
  error: (e) => `<div class="alert">${esc(e.text)}${e.sign_in ? '<br>Claude Code in the terminal needs you to sign in. Run <code>claude auth login</code> in a terminal, then send your message again.' : ''}</div>`,
};
const shown = []; let shownChat; // what each row holds, so only changed rows are redrawn and half-filled answers survive
function draw() {
  // A chat can be open here just before its first event arrives; only 'closed' takes it away.
  const c = chats.get(current), log = $('c-log'), state = c?.about.state, end = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
  $('c-pick').innerHTML = (current ? '' : `<option value="">New chat</option>`) + [...chats].reverse().map(([id, x]) => `<option value="${id}">${x.about.state === 'asking' ? '● ' : ''}${esc(x.about.title)} · ${esc(x.about.place)}</option>`).join('');
  $('c-pick').value = current || ''; $('c-new').hidden = !current; $('c-close').hidden = !current;
  $('c-opts').hidden = !!current; $('c-stop').hidden = !c || state === 'idle'; $('c-send').disabled = !!(busy || (current && state !== 'idle'));
  if (shownChat !== current) { log.innerHTML = ''; shown.length = 0; shownChat = current; }
  const rows = c ? c.events.map((e) => DRAWN[e.type]?.(e) || '') : current ? ['<div class="cnote">Opening…</div>'] : [`<div class="cempty">${D.demo ? 'This demo chat is a script: it shows what a chat looks like, and nothing is run.<br><br><a href="https://github.com/amngupta/agent-viz" target="_blank" rel="noopener noreferrer">Get agent-viz on GitHub</a>' : 'Pick a project and tell Claude what you need. It works in that project’s folder on this computer.'}</div>`];
  if (state === 'working') rows.push('<div class="cnote">Claude is working…</div>');
  rows.forEach((h, i) => { if (shown[i] === h) return; if (!log.children[i]) log.append(document.createElement('div')); log.children[i].innerHTML = h; shown[i] = h; });
  while (log.children.length > rows.length) log.lastChild.remove(); shown.length = rows.length;
  if (end) log.scrollTop = log.scrollHeight;
  const asking = [...chats.values()].filter((x) => x.about.state === 'asking').length;
  $('c-badge').hidden = !asking; $('c-badge').textContent = asking;
}
const line = (text) => { let n = $('c-line'); if (!n) { n = document.createElement('div'); n.id = 'c-line'; n.className = 'cline'; n.setAttribute('role', 'status'); $('c-form').prepend(n); } n.textContent = text; n.hidden = !text; };
function show(side) {
  $('chat').hidden = side !== 'chat'; $('status').hidden = side === 'chat'; $('side').parentElement.classList.toggle('wide', side === 'chat');
  document.querySelectorAll('[data-side]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.side === side)));
  try { localStorage.setItem('agent-viz-side', side); } catch (e) { }
  if (side === 'chat') $('c-log').scrollTop = $('c-log').scrollHeight;
}
function go(id) { current = id; line(''); draw(); $('c-log').scrollTop = $('c-log').scrollHeight; }

// ───────────────────────── Controls ─────────────────────────
const waiting = D.runs.filter((r) => r.status === 'waiting').length;
$('stabs').hidden = false; $('s-badge').hidden = !waiting; $('s-badge').textContent = waiting;
$('stabs').addEventListener('click', (e) => { const b = e.target.closest('[data-side]'); if (b) show(b.dataset.side); });
$('c-place').innerHTML = D.areas.filter((a) => !a.cloud && !a.shared).map((a) => `<option value="${esc(a.place || a.id)}" data-area="${esc(a.id)}">${esc(a.name)}</option>`).join('');
$('c-pick').addEventListener('change', (e) => go(e.target.value || null));
$('c-new').addEventListener('click', () => { go(null); $('c-text').focus(); });
$('c-close').addEventListener('click', () => act('close', { chat: current }));
$('c-stop').addEventListener('click', () => act('stop', { chat: current }));
$('c-text').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('c-form').requestSubmit(); } });
$('c-form').addEventListener('submit', async (e) => {
  e.preventDefault(); const text = $('c-text').value.trim();
  if (!text || busy || $('c-send').disabled) return;
  busy = true; line(''); draw(); const from = current;
  const o = await act('send', from ? { chat: from, text } : { place: $('c-place').value, mode: $('c-mode').value, model: $('c-model').value, text });
  busy = false; if (o) { if ($('c-text').value.trim() === text) $('c-text').value = ''; if (current === from) current = o.chat; }
  draw(); $('c-log').scrollTop = $('c-log').scrollHeight;
});
function reply(form, allow) {
  const c = chats.get(current), e = c?.events.find((x) => x.type === 'ask' && x.req === form.dataset.req); if (!e) return;
  let answers;
  if (allow && e.name === 'AskUserQuestion') {
    answers = {};
    for (const [i, q] of (e.input.questions || []).entries()) {
      const v = [...form.querySelectorAll(`[name=q${i}]:checked`)].map((x) => x.value), other = form.querySelector(`[name=o${i}]`).value.trim();
      if (other) { if (!q.multiSelect) v.length = 0; v.push(other); } if (!v.length) return line('Answer each question first.');
      answers[q.question] = v.join(', ');
    }
  }
  line(''); act('answer', { chat: current, req: e.req, allow, answers });
}
$('c-log').addEventListener('submit', (e) => { e.preventDefault(); reply(e.target, true); });
$('c-log').addEventListener('click', (e) => { const b = e.target.closest('[data-allow="0"]'); if (b) reply(b.closest('form'), false); });
let side = 'chat'; try { side = localStorage.getItem('agent-viz-side') || side; } catch (e) { }
show(side === 'status' ? 'status' : 'chat'); draw(); if (!D.demo) follow();

return {
  current: () => current, resume: go,
  fresh(area) { const o = [...$('c-place').options].find((x) => x.dataset.area === area); if (o) $('c-place').value = o.value; show('chat'); go(null); $('c-text').focus(); },
  async open(session) { show('chat'); const o = await act('open', { session }); if (o) { go(o.chat); $('c-text').focus(); } },
};

// ───────────────────────── Demo ─────────────────────────
function demo() {
  const now = {}, sleep = (t) => new Promise((r) => setTimeout(r, t)); let n = 0;
  const emit = (chat, type, data) => take([{ chat, type, ...data }]);
  const about = (id, state) => { now[id].state = state; emit(id, 'chat', { ...now[id] }); };
  const tool = async (id, name, text) => { const t = 't' + ++n; emit(id, 'tool', { id: t, name, line: text }); await sleep(700); emit(id, 'tool_done', { id: t }); };
  const say = async (id, run, text) => { for (let i = 0; i < text.length; i += 8) { if (now[id]?.run !== run) return; emit(id, 'delta', { text: text.slice(i, i + 8) }); await sleep(28); } emit(id, 'text', { text }); };
  const make = (title, place) => { const id = 'd' + ++n; now[id] = { title, place, state: 'idle', run: 0 }; about(id, 'idle'); return id; };
  async function play(id) {
    const run = ++now[id].run, on = () => now[id]?.run === run; about(id, 'working'); await sleep(400);
    if (on()) await say(id, run, `I’ll look at how **${now[id].place}** handles this first.`);
    if (on()) await tool(id, 'Read', 'README.md'); if (on()) await tool(id, 'Grep', 'gift wrap');
    if (on()) { emit(id, 'ask', { req: now[id].req = 'r' + ++n, name: 'Bash', input: { command: 'npm test', description: 'Run the tests' } }); about(id, 'asking'); }
  }
  return async (action, q) => {
    const id = q.chat, c = now[id];
    if (action === 'send') { const to = id || make(q.text.slice(0, 60), D.areas.find((a) => a.id === q.place).name); emit(to, 'user', { text: q.text }); play(to); return { chat: to }; }
    if (action === 'open') { const to = make(map.title(q.session), map.area(q.session)); emit(to, 'user', { text: map.title(q.session) + ', please.' }); emit(to, 'text', { text: map.ask(q.session) || 'That’s finished. Is there anything else you’d like?' }); return { chat: to }; }
    if (action === 'close') { delete now[id]; emit(id, 'closed'); }
    if (action === 'stop') { c.run++; if (c.state === 'asking') emit(id, 'answered', { req: c.req, how: 'withdrawn' }); emit(id, 'note', { text: 'Stopped by you' }); about(id, 'idle'); }
    if (action === 'answer') {
      const run = c.run; emit(id, 'answered', { req: q.req, how: q.allow ? 'allowed' : 'declined' }); about(id, 'working');
      (async () => {
        if (q.allow) await tool(id, 'Bash', 'Run the tests');
        await say(id, run, `${q.allow ? 'All tests pass.' : 'Fine, I won’t run the tests.'} Here is what I found:\n\n- The total is worked out in \`cart.js\`\n- Gift wrap is added **after** tax\n\nThis is a scripted demo reply. In your own copy, start agent-viz with \`--chat\` to talk to Claude.`);
        if (now[id]?.run === run) about(id, 'idle');
      })();
    }
    return {};
  };
}
};
