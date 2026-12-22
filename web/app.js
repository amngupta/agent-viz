// agent-viz page. Everything it shows comes from data.json (see agent_viz.py).
(async () => {
const load = async () => { const r = await fetch('data.json'); if (!r.ok) throw new Error('data.json: ' + r.status); return r.json(); };
// When the map updates itself it reloads the page, handing over the new data and what you were looking at.
let kept = null; try { kept = JSON.parse(sessionStorage.getItem('agent-viz-next')); sessionStorage.removeItem('agent-viz-next'); } catch (e) { }
const D = kept?.data || await load();
if (D.demo) { // a hosted demo stays fresh: move its times up to now
  const by = Date.now() - D.generated; D.generated += by; D.runs.forEach((r) => { r.t += by; }); D.routines.forEach((r) => { r.last += by; r.next += by; });
}
const DEPTS = D.areas, DC = Object.fromEntries(DEPTS.map((d) => [d.id, d.color]));
const NOW = D.generated, DAY = 864e5, DAYS = D.days;
const STATUS = { working: 'active in the last 24 hours', approval: 'waiting for you', idle: 'idle' };
const RUN = { waiting: 'waiting for you', review: 'ready for review', failed: 'failed', done: 'finished its last turn', unknown: 'no status recorded' };
const AG = D.agents.map((a) => ({ ...a, dept: a.area }));
const CONNECTORS = [...new Set(AG.flatMap((a) => a.conns))].sort();
let seed = 42; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;

// ───────────────────────── Items ─────────────────────────
const items = [], byId = {}, links = [];
const add = (o) => { o.x = o.y = o.z = 0; o.a = 0; items.push(o); byId[o.id] = o; return o; };
add({ id: 'core', type: 'core', dept: null, label: 'CLAUDE', color: '#2a6bdc' });
AG.forEach((a) => {
  const rs = D.runs.filter((r) => r.agent === a.id);
  a.runs = rs.length; a.last = rs[0]?.t; a.pending = rs.filter((r) => r.status === 'waiting').length;
  a.status = a.pending ? 'approval' : NOW - a.last < DAY ? 'working' : 'idle';
  add({ id: a.id, type: 'agent', dept: a.dept, label: a.name, color: DC[a.dept], agent: a });
  links.push(['core', a.id]);
  rs.forEach((r) => add({ id: r.id, type: 'run', dept: a.dept, label: r.title, color: DC[a.dept], t: r.t, parent: a.id, run: r, pending: r.status === 'waiting', failed: r.status === 'failed' }));
});
D.routines.forEach((r) => {
  const a = byId[r.agent].agent;
  add({ id: 'rt-' + r.id, type: 'routine', dept: a.dept, label: r.title, when: r.when, color: DC[a.dept], parent: r.agent, t: r.last, routine: r });
  links.push(['rt-' + r.id, r.agent]);
});
CONNECTORS.forEach((c) => {
  add({ id: 'cx-' + c, type: 'connector', dept: null, label: c, color: '#c5cddb' });
  AG.filter((a) => a.conns.includes(c)).forEach((a) => links.push([a.id, 'cx-' + c]));
  D.routines.filter((r) => r.conns?.includes(c)).forEach((r) => links.push(['rt-' + r.id, 'cx-' + c]));
});
items.filter((i) => i.type === 'run').forEach((r) => links.push([r.id, r.parent]));
// A shared agent is joined to each agent whose sessions started it, so you can see which projects use it.
const SHARED = new Set(DEPTS.filter((d) => d.shared).map((d) => d.id));
AG.filter((a) => SHARED.has(a.dept)).forEach((a) => {
  const n = new Map(); D.runs.forEach((r) => { const by = r.agent === a.id && byId[r.session]?.parent; if (by) n.set(by, (n.get(by) || 0) + 1); });
  a.usedBy = [...n].sort((x, y) => y[1] - x[1]); a.usedBy.forEach(([by]) => links.push([a.id, by]));
});
const runsOf = (d) => items.filter((i) => i.type === 'run' && i.dept === d);
// core particle cloud (drawn around the core)
const cloud = Array.from({ length: 420 }, () => { const r = Math.abs(gauss()) * 26, a = rnd() * 6.283; return { x: Math.cos(a) * r, y: Math.sin(a) * r * 0.9, z: (rnd() - 0.5) * 40, p: rnd() * 6.28 }; });
function gauss() { return Math.sqrt(-2 * Math.log(rnd() + 1e-9)) * Math.cos(6.283 * rnd()); }

// ───────────────────────── Layouts ─────────────────────────
const ROWH = Math.min(28, 580 / AG.length);
const TX = () => (innerWidth < 600 ? -90 : -250); // timeline's left edge: narrow screens need room for names
const S = { view: 'rings', area: null, types: { agent: true, run: true, routine: true, connector: true }, names: true, motion: !matchMedia('(prefers-reduced-motion: reduce)').matches, q: '', sel: null, hover: null, zoom: 1, panX: 0, panY: 0, rotY: 0, rotX: -0.35, k3d: 0 };
const sectors = (() => { // angular sector per department, sized by item count
  const w = DEPTS.map((d) => 40 + runsOf(d.id).length ** 0.75), tot = w.reduce((a, b) => a + b, 0), gap = 0.07;
  let a0 = -Math.PI / 2 - (w[0] / tot) * (Math.PI * 2 - gap * DEPTS.length) / 2; const out = {};
  DEPTS.forEach((d, i) => { const span = (w[i] / tot) * (Math.PI * 2 - gap * DEPTS.length); out[d.id] = { a0, a1: a0 + span, mid: a0 + span / 2 }; a0 += span + gap; });
  return out;
})();
const pol = (r, a) => [Math.cos(a) * r, Math.sin(a) * r, 0];

const LAYOUTS = {
  rings() {
    const P = {};
    P.core = [0, 0, 0];
    DEPTS.forEach((d) => {
      const s = sectors[d.id], ags = AG.filter((a) => a.dept === d.id);
      ags.forEach((a, i) => { P[a.id] = pol(92, s.a0 + (s.a1 - s.a0) * (i + 0.5) / ags.length); });
      const runs = runsOf(d.id).sort((a, b) => b.t - a.t);
      let k = 0, st = 11; // tighten the spacing until every run fits inside the routines ring
      const cap = (q) => { let n = 0; for (let r = 140; r < 262; r += q) n += Math.max(1, Math.floor((s.a1 - s.a0) * r / q)); return n; };
      while (st > 3 && cap(st) < runs.length) st -= 0.5;
      for (let r = 140; k < runs.length; r += st) { const n = Math.max(1, Math.floor((s.a1 - s.a0) * r / st)); for (let j = 0; j < n && k < runs.length; j++) P[runs[k++].id] = pol(r, s.a0 + (s.a1 - s.a0) * (j + 0.5) / n); }
      const rts = items.filter((i) => i.type === 'routine' && i.dept === d.id);
      rts.forEach((t, i) => { P[t.id] = pol(272, s.a0 + (s.a1 - s.a0) * (i + 0.5) / rts.length); });
    });
    const cx = items.filter((i) => i.type === 'connector');
    cx.forEach((c, i) => { P[c.id] = pol(318, -Math.PI / 2 + (i + 0.5) * Math.PI * 2 / cx.length); });
    return P;
  },
  areas(spread = 1) {
    const P = { core: [0, 0, 0] };
    DEPTS.forEach((d, di) => {
      const s = sectors[d.id], R = 205 * spread, c = pol(R, s.mid);
      const runs = runsOf(d.id);
      runs.forEach((r, i) => { const rr = 5.6 * spread * Math.sqrt(i + 4), a = i * 2.39996; P[r.id] = [c[0] + Math.cos(a) * rr, c[1] + Math.sin(a) * rr, 0]; });
      const ags = AG.filter((a) => a.dept === d.id), edge = 5.6 * spread * Math.sqrt(runs.length + 4);
      ags.forEach((a, i) => { const ang = s.mid + Math.PI + (i - (ags.length - 1) / 2) * 0.32; P[a.id] = [c[0] + Math.cos(ang) * (edge + 14), c[1] + Math.sin(ang) * (edge + 14), 0]; });
      const rts = items.filter((i) => i.type === 'routine' && i.dept === d.id), step = Math.min(0.45, 4 / rts.length); // spread evenly on the outer side
      rts.forEach((t, i) => { const ang = s.mid + (i - (rts.length - 1) / 2) * step; P[t.id] = [c[0] + Math.cos(ang) * (edge + 18), c[1] + Math.sin(ang) * (edge + 18), 0]; });
    });
    const cx = items.filter((i) => i.type === 'connector');
    cx.forEach((c, i) => { P[c.id] = pol(95 * spread, (i + 0.5) * Math.PI * 2 / cx.length); });
    return P;
  },
  timeline() {
    const P = {}, rows = AG.slice().sort((a, b) => DEPTS.findIndex((d) => d.id === a.dept) - DEPTS.findIndex((d) => d.id === b.dept));
    const top = -300, h = ROWH, x0 = TX(), x1 = 330, tx = (t) => x0 + (1 - (NOW - t) / (DAYS * DAY)) * (x1 - x0);
    // The core has no row here, so it is left out: that also hides its links.
    rows.forEach((a, i) => { P[a.id] = [x0 - 14, top + i * h, 0]; });
    items.forEach((it) => {
      if (it.type === 'run' || it.type === 'routine') { const i = rows.findIndex((a) => a.id === it.parent); if (it.t >= NOW - DAYS * DAY) P[it.id] = [tx(it.t), top + i * h + (it.type === 'routine' ? 0 : (Math.floor(it.t / 1000) % 9) - 4), 0]; }
    });
    const cx = items.filter((i) => i.type === 'connector');
    cx.forEach((c, i) => { P[c.id] = [x0 + i * ((x1 - x0) / Math.max(1, cx.length - 1)), top + rows.length * h + 40, 0]; });
    return P;
  },
  orbit() {
    const P = { core: [0, 0, 0] };
    const pts = items.filter((i) => i.type === 'run' || i.type === 'agent' || i.type === 'routine');
    // group by department so each area is a patch of the sphere
    pts.sort((a, b) => DEPTS.findIndex((d) => d.id === a.dept) - DEPTS.findIndex((d) => d.id === b.dept) || (a.type === 'agent' ? -1 : 1));
    const n = pts.length, R = 200;
    pts.forEach((it, i) => { const y = 1 - (i + 0.5) / n * 2, r = Math.sqrt(1 - y * y), th = i * 2.39996; const rr = it.type === 'agent' ? R * 1.08 : it.type === 'routine' ? R * 1.14 : R; P[it.id] = [Math.cos(th) * r * rr, y * rr, Math.sin(th) * r * rr]; });
    const cx = items.filter((i) => i.type === 'connector');
    cx.forEach((c, i) => { const a = i / cx.length * Math.PI * 2; P[c.id] = [Math.cos(a) * 330, Math.sin(a) * 40, Math.sin(a) * 330 * 0.35 + Math.cos(a) * 0]; });
    return P;
  },
};
// Areas has two modes that share one tab: 2D ('areas') and 3D ('orbit').
const VIEWS = [['rings', 'Rings'], ['areas', 'Areas'], ['timeline', 'Timeline']];
const inAreas = () => S.view === 'areas' || S.view === 'orbit';
function setView(v) {
  if (v !== S.view) unshift();
  S.view = v; const P = LAYOUTS[v]();
  items.forEach((it) => { it.T = P[it.id] || [it.x, it.y, it.z]; it.hidden = !P[it.id]; });
  document.querySelectorAll('#tabs [data-v]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === (v === 'orbit' ? 'areas' : v))));
  if (inAreas()) S.areaMode = v;
  $('dim').hidden = !inAreas();
  document.querySelectorAll('#dim [data-dim]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.dim === v)));
  if (!S.motion) items.forEach((it) => { [it.x, it.y, it.z] = it.T; });
  try { localStorage.setItem('agent-viz-view', v); } catch (e) { }
}

// ───────────────────────── UI chrome ─────────────────────────
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
$('tabs').innerHTML = VIEWS.map(([v, l]) => `<button data-v="${v}">${l}</button>`).join('') +
  '<span class="sep"></span><button class="tg" id="t-names">names</button><button class="tg" id="t-motion">motion</button><input id="q" placeholder="search" aria-label="Search the map"><button class="tg" id="t-fit">fit</button>';
$('tabs').addEventListener('click', (e) => { const v = e.target.dataset?.v; if (v) setView(v === 'areas' ? S.areaMode || 'areas' : v); });
$('dim').addEventListener('click', (e) => { const v = e.target.dataset?.dim; if (v) { S.panX = S.panY = 0; setView(v); } });
$('t-names').addEventListener('click', () => { S.names = !S.names; syncToggles(); });
$('t-motion').addEventListener('click', () => { S.motion = !S.motion; syncToggles(); });
$('t-fit').addEventListener('click', fit);
$('b-reset').addEventListener('click', () => { fit(); S.area = null; S.sel = null; $('card').hidden = true; syncChips(); setView('rings'); });
$('q').addEventListener('input', (e) => { S.q = e.target.value.trim().toLowerCase(); });
function syncToggles() { document.body.classList.toggle('still', !S.motion); $('t-names').setAttribute('aria-pressed', S.names); $('t-motion').setAttribute('aria-pressed', S.motion); }
function fit() { S.zoom = 1; S.panX = S.panY = 0; S.cardShift = 0; S.rotY = 0; S.rotX = -0.35; }
$('areas').innerHTML = `<button class="chip" data-a="">all areas</button>` + DEPTS.map((d) => `<button class="chip" data-a="${d.id}"><i style="background:${d.color}"></i>${d.name} <span class="c">${runsOf(d.id).length}</span></button>`).join('');
$('areas').addEventListener('click', (e) => { const b = e.target.closest('[data-a]'); if (!b) return; S.area = b.dataset.a || null; syncChips(); });
$('types').innerHTML = [['agent', '◆ agent'], ['run', '• run'], ['routine', '◎ routine'], ['connector', '⬡ tool']].map(([t, l]) => `<button class="chip" data-t="${t}">${l}</button>`).join('');
$('types').addEventListener('click', (e) => { const b = e.target.closest('[data-t]'); if (!b) return; S.types[b.dataset.t] = !S.types[b.dataset.t]; syncChips(); });
function syncChips() {
  document.querySelectorAll('[data-a]').forEach((b) => b.classList.toggle('on', (b.dataset.a || null) === S.area));
  document.querySelectorAll('[data-t]').forEach((b) => b.setAttribute('aria-pressed', S.types[b.dataset.t]));
}

// side panels
const go = (id, a, b, cls = '') => `<button data-go="${esc(id)}"><span>${esc(a)}</span><span class="${cls}">${esc(b)}</span></button>`;
const areaName = (id) => DEPTS.find((d) => d.id === id).name;
const runs = items.filter((i) => i.type === 'run');
function until(t) { const m = Math.max(0, Math.round((t - Date.now()) / 6e4)); return m < 60 ? `${m} min` : m < 2880 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.round(m / 1440)} days`; }
const day = (t) => new Date(t).toLocaleDateString([], { day: 'numeric', month: 'short' });
function renderPanels() {
  const wait = runs.filter((r) => r.pending).sort((a, b) => b.t - a.t), rev = runs.filter((r) => r.run.status === 'review');
  $('l-wait-n').textContent = $('t-wait').textContent = wait.length;
  const ask = (r) => `<button class="ask" data-go="${esc(r.id)}"><span class="who"><i style="background:${r.color}"></i>${esc(areaName(r.dept))} · ${ago(r.t)}</span><b>${esc(r.label)}</b><span class="q">${esc(r.run.ask)}</span></button>`;
  const fresh = wait.filter((r) => NOW - r.t < 6.5 * DAY), old = wait.filter((r) => !fresh.includes(r));
  $('l-wait').innerHTML = (fresh.map(ask).join('') || `<div class="muted small">${D.desktop === false ? 'This list needs the Claude desktop app. Terminal sessions don\u2019t record what they are waiting for.' : 'Nothing new is waiting for you.'}</div>`) + (old.length ? `<details class="older"><summary>${old.length} older, may be out of date</summary>${old.map(ask).join('')}</details>` : '');
  $('l-wait-n').hidden = !wait.length;
  $('s-rev').textContent = rev.length;
  $('l-rev').innerHTML = rev.map((r) => go(r.id, r.label, ago(r.t))).join('') || '<div class="muted small">Nothing to review.</div>';
  const active = AG.filter((a) => a.last && NOW - a.last < DAY);
  $('t-workers').textContent = `${active.length} of ${AG.length}`; $('s-deck').textContent = active.length;
  $('r-deck').innerHTML = active.map((a) => `<button data-go="${esc(a.id)}"><b style="background:${DC[a.dept]}">${esc(a.name.split(/[ /]+/).map((w) => w[0]).join('').slice(0, 2).toUpperCase())}</b>${esc(a.name)}</button>`).join('');
  $('s-rt').textContent = D.routines.length;
  $('r-routines').innerHTML = D.routines.map((r) => `<tr><td><button class="mini" style="border:0;padding:0;text-align:left" data-go="rt-${esc(r.id)}">${esc(r.title)}</button><div class="muted">${esc(r.when)}</div></td><td>${r.enabled ? (r.last ? day(r.last) : 'never') : 'paused'}</td></tr>`).join('');
  const maxR = Math.max(1, ...DEPTS.map((d) => runsOf(d.id).length));
  $('l-activity').innerHTML = DEPTS.map((d) => { const n = runsOf(d.id).length; return `<div class="bar"><span>${esc(d.name)}</span><div><i style="width:${n / maxR * 100}%;background:${d.color}"></i></div><span>${n}</span></div>`; }).join('');
  $('s-act').textContent = `${runs.length} runs`;
  $('r-foot').textContent = `${runs.filter((r) => r.run.kind === 'session').length} sessions and ${runs.filter((r) => r.run.kind === 'subagent').length} subagent runs`;
}
function nextUp() {
  const n = D.routines.filter((r) => r.enabled && r.next > Date.now()).sort((a, b) => a.next - b.next)[0];
  $('s-next').textContent = $('r-next').textContent = n ? until(n.next) : 'none'; $('r-next-name').textContent = n ? `${n.title} · ${n.when}` : 'No upcoming run in this snapshot.';
}
function toast(msg) { const t = $('toast'); t.textContent = msg; t.hidden = false; clearTimeout(toast.h); toast.h = setTimeout(() => { t.hidden = true; }, 3200); }
const ACT = {
  review(id) { select(id, true); },
  copy(id) { const u = byId[id].run.link; navigator.clipboard.writeText(u).then(() => toast('Link copied. Paste it into your browser to open the session.'), () => toast('Copying was blocked by the browser.')); },
};
$('card').addEventListener('click', (e) => { const b = e.target.closest('[data-act]'); if (b) ACT[b.dataset.act](b.dataset.id); });
$('h-days').textContent = `Last ${DAYS} days`; $('demo').hidden = !D.demo; $('b-reload').addEventListener('click', () => location.reload());
if (!runs.length) { $('empty').hidden = false; }
$('loading').hidden = true;
renderPanels(); nextUp();
document.addEventListener('click', (e) => { const g = e.target.closest('[data-go]'); if (g) select(g.dataset.go, true); });
$('card').addEventListener('click', (e) => { if (e.target.closest('.x')) { S.sel = null; $('card').hidden = true; unshift(); } });
function unshift() { S.panX -= S.cardShift || 0; S.cardShift = 0; }

function clock() {
  const d = new Date(NOW), old = Date.now() - NOW > DAY;
  $('t-stamp').textContent = d.toLocaleDateString([], { day: 'numeric', month: 'short' }) + ', ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) + ` (${ago(NOW)})`;
  $('t-dot').className = 'dot ' + (old ? 'old' : 'ok'); nextUp();
}
setInterval(clock, 30000); clock();

// ───────────────────────── Render ─────────────────────────
const cv = $('cv'), ctx = cv.getContext('2d');
let W = 0, H = 0, DPR = 1;
function resize() { const r = cv.getBoundingClientRect(); DPR = Math.min(2, devicePixelRatio || 1); W = r.width; H = r.height; cv.width = W * DPR; cv.height = H * DPR; }
new ResizeObserver(resize).observe(cv); resize();

function project(x, y, z) {
  const sc = Math.min(W, H) / 720 * S.zoom;
  // 3D: rotate then perspective; blended with flat by k3d
  const cy = Math.cos(S.rotY), sy = Math.sin(S.rotY), cx = Math.cos(S.rotX), sx = Math.sin(S.rotX);
  let X = x * cy + z * sy, Z = -x * sy + z * cy; let Y = y * cx - Z * sx; Z = y * sx + Z * cx;
  const f = 900 / (900 + Z);
  const k = S.k3d;
  const px = (x * (1 - k) + X * f * k) * sc, py = (y * (1 - k) + Y * f * k) * sc;
  return [W / 2 + S.panX + px, H / 2 + S.panY + py, Z * k, sc * (1 - k + f * k)];
}
function visible(it) {
  if (it.hidden) return false;
  if (it.type !== 'core' && !S.types[it.type]) return false;
  return true;
}
function dimmed(it) {
  if (S.area && it.dept && it.dept !== S.area) return true;
  if (S.area && it.type === 'connector') return !AG.some((a) => a.dept === S.area && a.conns.includes(it.label));
  if (S.q && it.type !== 'core' && !it.label.toLowerCase().includes(S.q)) return true;
  return false;
}
function shape(it, x, y, s, alpha) {
  ctx.globalAlpha = alpha;
  if (it.type === 'run') {
    ctx.fillStyle = it.failed ? '#ff4d6d' : it.pending ? '#ffae3d' : it.color;
    ctx.beginPath(); ctx.arc(x, y, Math.max(1.4, 2.6 * s), 0, 7); ctx.fill();
  } else if (it.type === 'agent') {
    const r = Math.max(4, 8 * s);
    ctx.fillStyle = it.color; ctx.beginPath(); ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath(); ctx.fill();
    if (it.agent.status === 'working' && S.motion) { const ph = (performance.now() / 1400 + it.id.length * 0.13) % 1; ctx.strokeStyle = it.color; ctx.globalAlpha = alpha * (1 - ph); ctx.lineWidth = 1.2; ctx.beginPath(); ctx.arc(x, y, r + ph * 12, 0, 7); ctx.stroke(); }
    if (it.agent.status === 'error') { ctx.globalAlpha = alpha; ctx.strokeStyle = '#ff4d6d'; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(x, y, r + 4, 0, 7); ctx.stroke(); }
    if (it.agent.pending) { ctx.globalAlpha = alpha; ctx.fillStyle = '#ffae3d'; ctx.beginPath(); ctx.arc(x + r, y - r, 6, 0, 7); ctx.fill(); ctx.fillStyle = '#ffffff'; ctx.font = '700 8px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.fillText(it.agent.pending, x + r, y - r + 3); }
  } else if (it.type === 'routine') {
    const r = Math.max(3.5, 6 * s);
    ctx.strokeStyle = it.failed ? '#ff4d6d' : it.color; ctx.lineWidth = 1.4; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.stroke();
    ctx.fillStyle = ctx.strokeStyle; ctx.beginPath(); ctx.arc(x, y, r * 0.38, 0, 7); ctx.fill();
  } else if (it.type === 'connector') {
    const r = Math.max(6, 10 * s);
    ctx.fillStyle = '#0b121f'; ctx.strokeStyle = '#d6e0f2'; ctx.lineWidth = 1.3; ctx.beginPath();
    for (let i = 0; i < 6; i++) { const a = Math.PI / 6 + i * Math.PI / 3; ctx[i ? 'lineTo' : 'moveTo'](x + Math.cos(a) * r, y + Math.sin(a) * r); }
    ctx.closePath(); ctx.fill(); ctx.stroke();
    ctx.fillStyle = '#c5cddb'; ctx.font = `700 ${Math.max(7, 8 * s)}px system-ui, sans-serif`; ctx.textAlign = 'center'; ctx.fillText(it.label[0], x, y + 3);
  }
}
// Labels are pills placed without overlap: each one tries a few positions and
// takes the first free spot. Optional labels are skipped when no spot is free
// (their names still show on hover and in the card).
let LBL = [];
const hitL = (r) => LBL.some((o) => r.x < o.x + o.w && r.x + r.w > o.x && r.y < o.y + o.h && r.y + r.h > o.y);
function label(text, x, y, color, bg = true, o = {}) {
  ctx.font = `${bg ? 600 : 500} 10px system-ui, sans-serif`; ctx.textAlign = 'left';
  const dot = o.dot ? 13 : 0, w = ctx.measureText(text).width + 14 + dot, h = 17;
  const alts = o.around ? [[0, o.around], [0, -o.around], [w / 2 + 12, 0], [-(w / 2 + 12), 0]] : (o.alts || [[0, 0]]);
  let r = null;
  for (const [dx, dy] of alts) { const c = { x: x + dx - w / 2, y: y + dy - h / 2, w, h }; if (!hitL(c)) { r = c; break; } }
  if (!r) { if (o.optional) return null; r = { x: x + alts[0][0] - w / 2, y: y + alts[0][1] - h / 2, w, h }; }
  LBL.push({ x: r.x - 3, y: r.y - 2, w: r.w + 6, h: r.h + 4 });
  if (bg) { ctx.fillStyle = 'rgba(7,12,22,.9)'; ctx.beginPath(); ctx.roundRect(r.x, r.y, w, h, 8.5); ctx.fill(); ctx.strokeStyle = 'rgba(255,255,255,.16)'; ctx.lineWidth = 1; ctx.stroke(); }
  if (dot) { ctx.fillStyle = o.dot; ctx.beginPath(); ctx.arc(r.x + 11, r.y + h / 2, 4, 0, 7); ctx.fill(); }
  ctx.fillStyle = color; ctx.fillText(text, r.x + 7 + dot, r.y + h / 2 + 3.5);
  return r;
}

let last = performance.now();
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000); last = now;
  const target3d = S.view === 'orbit' ? 1 : 0;
  const ease = S.motion ? 1 - Math.pow(0.002, dt) : 1;
  S.k3d += (target3d - S.k3d) * ease;
  if (S.view === 'orbit' && S.motion && !drag) S.rotY += dt * 0.18;
  items.forEach((it) => { it.x += (it.T[0] - it.x) * ease; it.y += (it.T[1] - it.y) * ease; it.z += (it.T[2] - it.z) * ease; const ta = visible(it) ? (dimmed(it) ? 0.12 : 1) : 0; it.a += (ta - it.a) * ease; });

  ctx.setTransform(DPR, 0, 0, DPR, 0, 0); ctx.clearRect(0, 0, W, H);
  LBL = [{ x: 0, y: H - 24, w: W, h: 24 }]; // keep the legend line clear
  const sc = Math.min(W, H) / 720 * S.zoom, cx0 = W / 2 + S.panX, cy0 = H / 2 + S.panY;

  // guides
  const flat = 1 - S.k3d;
  if (S.view === 'rings') {
    ctx.globalAlpha = 0.5 * flat; ctx.lineWidth = 1;
    const rings = [[92, 'AGENTS', '#c5cddb'], [130, 'RUNS', '#7f9fd6'], [272, 'ROUTINES', '#ffae3d'], [318, 'TOOLS', '#a4aec0']];
    rings.forEach(([r, l, c]) => { ctx.strokeStyle = c; ctx.globalAlpha = 0.22 * flat; ctx.beginPath(); ctx.arc(cx0, cy0, r * sc, 0, 7); ctx.stroke(); if (l) { ctx.globalAlpha = flat; label(l, cx0, cy0 - r * sc - (l === 'RUNS' ? -2 : 12), c, true, { alts: [[0, 0], [0, -20], [0, 20]] }); } });
    { ctx.globalAlpha = 0.25 * flat; ctx.strokeStyle = '#939baa'; for (let i = 0; i < 120; i++) { const a = i / 120 * 6.283, r0 = 336 * sc, r1 = (i % 10 ? 340 : 346) * sc; ctx.beginPath(); ctx.moveTo(cx0 + Math.cos(a) * r0, cy0 + Math.sin(a) * r0); ctx.lineTo(cx0 + Math.cos(a) * r1, cy0 + Math.sin(a) * r1); ctx.stroke(); } }
  }
  if (S.view === 'timeline') {
    ctx.globalAlpha = 0.5; ctx.strokeStyle = '#202d44'; ctx.fillStyle = '#9cacc9'; ctx.font = '10px system-ui, sans-serif'; ctx.textAlign = 'center';
    for (let d = 0; d <= DAYS; d++) { const [x, y] = project(TX() + d / DAYS * (330 - TX()), -315, 0); const [, y2] = project(0, -300 + AG.length * ROWH, 0); ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x, y2); ctx.stroke(); ctx.fillText(d === DAYS ? 'now' : d % (innerWidth < 600 ? 4 : 2) ? '' : day(NOW - (DAYS - d) * DAY), x, y - 4); }
  }

  // links
  const P = {}; items.forEach((it) => { P[it.id] = project(it.x, it.y, it.z); });
  const showLinks = S.view !== 'timeline';
  if (showLinks) {
    ctx.lineWidth = 0.6;
    links.forEach(([a, b]) => {
      const A = byId[a], B = byId[b]; if (!visible(A) || !visible(B)) return;
      if (A.type === 'run') return;
      const al = Math.min(A.a, B.a) * 0.18;
      if (al < 0.01) return;
      ctx.globalAlpha = al; ctx.strokeStyle = B.type === 'connector' ? '#7f9fd6' : (A.color || '#888');
      ctx.beginPath(); ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[b][0], P[b][1]); ctx.stroke();
    });
  }
  // selected item's links, bright
  if (S.sel) {
    ctx.lineWidth = 1.2;
    links.forEach(([a, b]) => { if (a !== S.sel && b !== S.sel) return; const A = byId[a], B = byId[b]; if (!visible(A) || !visible(B)) return; ctx.globalAlpha = 0.8; ctx.strokeStyle = '#fff'; ctx.beginPath(); ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[b][0], P[b][1]); ctx.stroke(); });
  }

  // core cloud
  const t = now / 1000;
  const [chx, chy, , chs] = P.core;
  const O = project(0, 0, 0);
  const showCore = S.view !== 'timeline';
  if (showCore) { const gr = 70 * (chs || 1), g = ctx.createRadialGradient(chx, chy, 0, chx, chy, gr); g.addColorStop(0, 'rgba(110,154,230,.55)'); g.addColorStop(0.35, 'rgba(57,120,229,.28)'); g.addColorStop(1, 'rgba(57,120,229,0)'); ctx.globalAlpha = 0.85 + 0.15 * Math.sin(t * 1.2); ctx.fillStyle = g; ctx.beginPath(); ctx.arc(chx, chy, gr, 0, 7); ctx.fill(); }
  if (showCore) cloud.forEach((p, i) => {
    const wob = S.motion ? Math.sin(t * 1.3 + p.p) * 2 : 0;
    const [x, y] = project(p.x + wob, p.y + Math.cos(t + p.p) * (S.motion ? 1.5 : 0), p.z);
    const dx = x - O[0], dy = y - O[1];
    ctx.globalAlpha = 0.55 + 0.45 * Math.abs(Math.sin(t * 0.8 + p.p)); ctx.fillStyle = i % 4 ? (i % 3 ? '#7fa3e0' : '#2a6bdc') : '#ffffff';
    ctx.fillRect(chx + dx - 0.8, chy + dy - 0.8, 1.6, 1.6);
  });

  // items, depth sorted in 3D
  const order = items.filter((it) => it.a > 0.01 && it.type !== 'core');
  if (S.k3d > 0.01) order.sort((a, b) => P[b.id][2] - P[a.id][2]);
  order.forEach((it) => { const [x, y, z, s] = P[it.id]; const depth = S.k3d > 0.01 ? Math.max(0.25, Math.min(1, 1 - z / 500)) : 1; shape(it, x, y, s, it.a * depth); });
  ctx.globalAlpha = 1; if (showCore) label('CLAUDE', chx, chy, '#ffffff');

  // area badges + names
  if (S.view === 'orbit' && S.k3d > 0.6) {
    // each area is a band of the sphere: name it in a column left of the orbiting connectors
    DEPTS.forEach((d) => {
      const pts = items.filter((i) => i.dept === d.id && i.type === 'run'); if (!pts.length) return;
      const my = pts.reduce((t, i) => t + P[i.id][1], 0) / pts.length, lx = Math.max(64, cx0 - 400 * sc);
      ctx.globalAlpha = S.area && S.area !== d.id ? 0.3 : 1;
      label(`${d.name.toUpperCase()}  ${pts.length}`, lx, my, '#ffffff', true, { dot: d.color, alts: [[0, 0], [0, -22], [0, 22], [0, -44], [0, 44]] });
    });
  } else if (S.view !== 'timeline' && flat > 0.3) {
    const [chx0, chy0] = P.core;
    DEPTS.forEach((d) => {
      let pts = items.filter((i) => i.dept === d.id && i.type === 'run'); const n = pts.length; if (!n) pts = items.filter((i) => i.dept === d.id);
      let mx = 0, my = 0; pts.forEach((i) => { mx += P[i.id][0]; my += P[i.id][1]; }); mx /= pts.length; my /= pts.length;
      let out = []; // where a small area's label goes when its first spot is taken: further out, so it never covers its own agents
      if (n < 60) { const all = items.filter((i) => i.dept === d.id), a = Math.atan2(my - chy0, mx - chx0), far = Math.max(...all.map((i) => (P[i.id][0] - chx0) * Math.cos(a) + (P[i.id][1] - chy0) * Math.sin(a))); mx = chx0 + Math.cos(a) * (far + 22 + 34 * Math.abs(Math.cos(a))); my = chy0 + Math.sin(a) * (far + 22); out = [22, 44, 66].map((o) => [Math.cos(a) * o * 2, Math.sin(a) * o]); }
      ctx.globalAlpha = flat * (S.area && S.area !== d.id ? 0.3 : 1);
      label(`${d.name.toUpperCase()}  ${n}`, mx, my, '#ffffff', true, { dot: d.color, alts: [[0, 0], ...out, [0, -24], [0, 24], [0, -48], [0, 48], [60, 0], [-60, 0]] });
    });
  }
  if (S.names) {
    order.forEach((it) => {
      if (!(it.type === 'agent' || it.type === 'connector')) return;
      if (it.a < 0.5) return;
      const [x, y] = P[it.id];
      ctx.globalAlpha = it.a * (S.k3d > 0.5 ? 0.8 : 1);
      if (S.view === 'timeline' && it.type === 'agent') { ctx.font = '10px system-ui, sans-serif'; ctx.textAlign = 'right'; ctx.fillStyle = '#c5cddb'; ctx.fillText(it.label, x - 12, y + 3); return; }
      if (it.type === 'agent' && S.view !== 'timeline') return; // dense: agent names show on hover and in the card
      if (it.type === 'connector' && (S.view === 'areas' || S.view === 'timeline')) return;
      label(it.label, x, y, it.type === 'connector' ? '#c4cee0' : '#e4e8f0', false, { around: it.type === 'connector' ? 20 : 17, optional: true });
    });
  }
  // hover ring
  if (S.hover && byId[S.hover]) { const [x, y] = P[S.hover]; ctx.globalAlpha = 1; ctx.strokeStyle = '#fff'; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(x, y, byId[S.hover].type === 'core' ? 32 : 11, 0, 7); ctx.stroke(); }
  if (S.sel && byId[S.sel] && !byId[S.sel].hidden) { const [x, y] = P[S.sel]; ctx.globalAlpha = 1; ctx.strokeStyle = '#ffae3d'; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(x, y, byId[S.sel].type === 'core' ? 35 : 14, 0, 7); ctx.stroke(); }
  lastP = P;
  requestAnimationFrame(frame);
}
let lastP = {};

// ───────────────────────── Interaction ─────────────────────────
let drag = null;
function pick(mx, my) {
  let best = null, bd = 12 * 12;
  items.forEach((it) => { if (it.a < 0.3 || !lastP[it.id]) return; const [x, y] = lastP[it.id]; const d = (x - mx) ** 2 + (y - my) ** 2; const rad = it.type === 'core' ? 30 * 30 : bd; if (d < rad && (best === null || d < best.d)) best = { it, d }; });
  return best && best.it;
}
cv.addEventListener('pointerdown', (e) => { drag = { x: e.clientX, y: e.clientY, moved: false }; cv.setPointerCapture(e.pointerId); });
cv.addEventListener('pointermove', (e) => {
  const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
  if (drag) {
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    if (S.view === 'orbit') { S.rotY += dx * 0.006; S.rotX = Math.max(-1.3, Math.min(1.3, S.rotX + dy * 0.006)); } else { S.panX += dx; S.panY += dy; }
    drag.x = e.clientX; drag.y = e.clientY; return;
  }
  const it = pick(mx, my); S.hover = it ? it.id : null;
  const tip = $('tip');
  if (it) { tip.hidden = false; tip.style.left = mx + 'px'; tip.style.top = my + 'px'; tip.textContent = tipText(it); } else tip.hidden = true;
});
cv.addEventListener('pointerup', (e) => {
  const r = cv.getBoundingClientRect();
  if (drag && !drag.moved) { const it = pick(e.clientX - r.left, e.clientY - r.top); if (it) select(it.id); else { S.sel = null; $('card').hidden = true; } }
  drag = null;
});
cv.addEventListener('pointerleave', () => { S.hover = null; $('tip').hidden = true; });
cv.addEventListener('wheel', (e) => { e.preventDefault(); S.zoom = Math.max(0.4, Math.min(5, S.zoom * Math.exp(-e.deltaY * 0.0012))); }, { passive: false });

function tipText(it) {
  if (it.type === 'run') return `${byId[it.parent].label} · ${it.label} · ${ago(it.t)}${it.pending ? ' · waiting for you' : it.failed ? ' · failed' : ''}`;
  if (it.type === 'routine') return `${it.label} · ${it.when}`;
  if (it.type === 'agent') return `${it.label} · ${STATUS[it.agent.status]}`;
  if (it.type === 'core') return 'Claude · click for an overview';
  return `${it.label} · used by ${links.filter(([a, b]) => b === it.id && byId[a].type === 'agent').length} agents`;
}
function ago(t) { const m = Math.max(0, Math.round((Date.now() - t) / 6e4)); return m < 60 ? `${m}m ago` : m < 1440 ? `${Math.round(m / 60)}h ago` : `${Math.round(m / 1440)}d ago`; }
function select(id, fromPanel) {
  const it = byId[id]; if (!it) return;
  S.sel = id; const c = $('card'); c.hidden = false; c.scrollTop = 0;
  const kv = (k, v) => `<div class="k"><span class="muted">${esc(k)}</span><span>${esc(v)}</span></div>`;
  const row = (id, a, b) => `<button class="row" data-act="review" data-id="${esc(id)}"><span>${esc(a)}</span><span class="muted">${esc(b)}</span></button>`;
  const btn = (act, id, label, cls = '') => `<button class="act ${cls}" data-act="${act}" data-id="${esc(id)}">${label}</button>`;
  // Runs with the same name share one row that opens the newest; one that waits or failed keeps its own.
  const fold = (rs) => { const seen = {}, out = []; rs.forEach((r) => { const k = r.label, o = !r.pending && !r.failed && seen[k]; if (o) o.n++; else { const e = { r, n: 1 }; if (!r.pending && !r.failed) seen[k] = e; out.push(e); } }); return out; };
  const mark = (r) => r.pending ? '◷ ' : r.failed ? '✕ ' : '';
  let h = `<button class="x" aria-label="Close">✕</button>`;
  if (it.type === 'agent') {
    const a = it.agent, rs = runs.filter((r) => r.parent === a.id).sort((x, y) => y.t - x.t), rts = items.filter((r) => r.type === 'routine' && r.parent === a.id);
    h += `<div class="small" style="color:${it.color}">${esc(areaName(a.dept))} · ${{ main: 'main agent', specialist: SHARED.has(a.dept) ? 'used by any project' : 'specialist agent', helper: 'helpers' }[a.kind]}</div><h4>${esc(a.name)}</h4><div class="small muted" style="margin-bottom:8px">${esc(a.desc)}</div>`;
    if (chat && !SHARED.has(a.dept) && !DEPTS.find((d) => d.id === a.dept).cloud) h += `<div class="acts" style="margin:0 0 10px">${btn('chatnew', a.dept, 'New chat in ' + esc(areaName(a.dept)), 'p')}</div>`;
    const w = rs.filter((r) => r.pending); if (w.length) h += `<div class="sec2">Waiting for you · ${w.length}</div>` + w.map((r) => row(r.id, r.label, ago(r.t))).join('');
    h += kv('Status', STATUS[a.status]) + kv(`Runs, last ${DAYS} days`, a.runs) + kv('Tools used', a.conns.join(', ') || 'none recorded');
    if (a.usedBy?.length) h += `<div class="sec2">Used by</div>` + a.usedBy.map(([by, n]) => row(by, `${areaName(byId[by].dept)}: ${byId[by].label}`, n + (n === 1 ? ' run' : ' runs'))).join('');
    if (rts.length) h += `<div class="sec2">Routines</div>` + rts.map((r) => row(r.id, r.label, r.when)).join('');
    h += `<div class="sec2">Latest runs</div>` + (fold(rs).slice(0, 12).map(({ r, n }) => row(r.id, mark(r) + r.label + (n > 1 ? ` ×${n}` : ''), ago(r.t))).join('') || `<div class="muted small">No runs in the last ${DAYS} days.</div>`);
  } else if (it.type === 'run') {
    const r = it.run, ag = byId[it.parent], from = r.session && byId[r.session], kids = runs.filter((k) => k.run.session === it.id).sort((x, y) => y.t - x.t);
    h += `<div class="small" style="color:${it.color}">${esc(areaName(it.dept))} · ${r.kind === 'session' ? 'session' : 'subagent run'}</div><h4>${esc(it.label)}</h4>`;
    if (it.pending) h += `<div class="alert ask">${esc(r.ask || 'This session is waiting for your reply.')}</div>`;
    if (r.detail && r.detail !== it.label) h += `<div class="out">${esc(r.detail)}</div>`;
    h += kv(r.kind === 'session' ? 'Last active' : 'Started', ago(it.t)) + kv('Status', r.kind === 'session' ? RUN[r.status] : r.status === 'failed' ? 'failed to start' : 'started') + (r.mins != null ? kv('Ran for', r.mins < 1 ? 'under a minute' : r.mins + ' min') : '') + (r.turns ? kv('Turns', r.turns) : '') + (r.archived ? kv('Archived', 'yes') : '');
    if (r.routine && byId['rt-' + r.routine]) h += `<div class="sec2">Started by routine</div>` + row('rt-' + r.routine, byId['rt-' + r.routine].label, '');
    if (r.pr?.length) h += `<div class="sec2">Pull requests</div>` + r.pr.map((p) => `<a class="pr" href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.url.split('/').slice(3, 5).join('/'))}#${esc(p.n)}</a>`).join('');
    if (from) h += `<div class="sec2">Started from</div>` + row(from.id, from.label, ago(from.t));
    if (kids.length) h += `<div class="sec2">Subagents started · ${kids.length}</div>` + kids.slice(0, 15).map((k) => row(k.id, byId[k.parent].label + ': ' + k.label, ago(k.t))).join('') + (kids.length > 15 ? `<div class="muted small">and ${kids.length - 15} more</div>` : '');
    h += `<div class="acts">${chat && (r.chat || (D.demo && r.kind === 'session')) ? btn('chatopen', it.id, 'Continue in chat', 'p') : ''}${r.link ? btn('copy', it.id, 'Copy session link', chat ? '' : 'p') : ''}${btn('review', ag.id, 'Show agent')}</div>`;
  } else if (it.type === 'routine') {
    const r = it.routine, fired = runs.filter((x) => x.run.routine === r.id).sort((x, y) => y.t - x.t);
    h += `<div class="small" style="color:${it.color}">${esc(areaName(it.dept))} · routine</div><h4>${esc(it.label)}</h4>` + kv('Schedule', it.when) + kv('Next run', r.next ? new Date(r.next).toLocaleString([], { day: 'numeric', month: 'short', year: r.next - NOW > 300 * DAY ? 'numeric' : undefined, hour: '2-digit', minute: '2-digit' }) : 'paused') + kv('Last run', r.last ? ago(r.last) : 'never') + kv('Belongs to', byId[it.parent].label) + (r.conns?.length ? kv('Tools used', r.conns.join(', ')) : '');
    if (fired.length) h += `<div class="sec2">Recent sessions</div>` + fired.map((x) => row(x.id, mark(x) + (x.run.detail || x.label), ago(x.t))).join('');
  } else if (it.type === 'connector') {
    h += `<div class="small muted">Tool</div><h4>${esc(it.label)}</h4><div class="sec2">Used in the last ${DAYS} days by</div>` + links.filter(([, b]) => b === it.id).map(([a]) => row(a, byId[a].label, areaName(byId[a].dept))).join('');
  } else {
    h += `<div class="small muted">Everything on this computer</div><h4>Claude</h4>` + DEPTS.map((d) => { const n = runsOf(d.id), w = n.filter((r) => r.pending).length; return `<div class="k"><span><i class="sw" style="background:${d.color}"></i>${esc(d.name)}</span><span>${n.length} runs${w ? ` · <span class="amber">${w} waiting</span>` : ''}</span></div>`; }).join('') + `<div class="small muted" style="margin-top:10px">Covers Claude Code sessions on this computer over ${DAYS} days. Chats on claude.ai and other cloud sessions are not included.${D.left_out ? ` ${D.left_out} quieter projects are not shown.` : ''}</div>`;
  }
  c.innerHTML = h;
  if (S.view === 'timeline') { // slide the rows clear of the card, and back when it closes
    if (W > 760 && !S.cardShift) { S.cardShift = Math.max(0, 500 - project(-264, 0, 0)[0]); S.panX += S.cardShift; }
  } else if (fromPanel && S.view !== 'orbit') { const [x, y] = lastP[id] || [W / 2, H / 2]; S.panX += W / 2 - x; S.panY += H / 2 - y; }
}

// ───────────────────────── Boot ─────────────────────────
const chat = window.agentVizChat(D, { esc, title: (id) => byId[id]?.label, ask: (id) => byId[id]?.run?.ask, area: (id) => areaName(byId[id].dept) });
ACT.chatnew = (id) => chat.fresh(id); ACT.chatopen = (id) => chat.open(id);
let start = 'rings'; try { start = localStorage.getItem('agent-viz-view') || 'rings'; } catch (e) { }
items.forEach((it) => { it.T = [0, 0, 0]; });
setView(['rings', 'areas', 'orbit', 'timeline'].includes(start) ? start : 'rings');
if (!S.motion) items.forEach((it) => { [it.x, it.y, it.z] = it.T; });
if (kept) restore(kept.view);
syncToggles(); syncChips();
requestAnimationFrame(frame);

// ───────────────────────── Staying up to date ─────────────────────────
// Area ids follow how busy each project is, so they can change between loads: remember areas by name.
function view() {
  const it = byId[S.sel], { names, motion, types, q, zoom, panY, rotX, rotY } = S;
  return { names, motion, types, q, zoom, panY, rotX, rotY, panX: S.panX - (S.cardShift || 0), area: S.area && areaName(S.area), chat: chat?.current(),
    sel: it && (it.type === 'agent' ? { area: areaName(it.dept), key: it.id.slice(it.dept.length) } : { id: it.id }), open: [...document.querySelectorAll('#status > details')].map((d) => d.open) };
}
function restore(v) {
  const { area, sel, open, chat: id, ...rest } = v, find = (name) => DEPTS.find((d) => d.name === name)?.id;
  Object.assign(S, rest); S.area = find(area) || null; $('q').value = S.q;
  items.forEach((it) => { [it.x, it.y, it.z] = it.T; it.a = visible(it) ? 1 : 0; });
  const to = sel && (sel.id || find(sel.area) + sel.key); if (byId[to]) select(to);
  document.querySelectorAll('#status > details').forEach((d, i) => { d.open = open[i]; }); if (id) chat?.resume(id);
}
if (!D.demo && ['localhost', '127.0.0.1'].includes(location.hostname)) {
  const EVERY = 12e4, sign = (d) => JSON.stringify([d.areas.map((a) => a.name), d.agents.map((a) => [a.name, a.conns]), d.runs.map((r) => [r.id, r.status, r.title]).sort(), d.routines.map((r) => [r.id, r.enabled, r.last]), Math.floor(d.generated / 9e5)]);
  const mine = sign(D); let checked = Date.now(), busy = false, moved = 0, next = null;
  ['pointermove', 'pointerdown', 'keydown', 'wheel'].forEach((e) => addEventListener(e, () => { moved = Date.now(); }, { passive: true }));
  const free = () => Date.now() - moved > 5000 && !$('c-text').value && !document.querySelector('#c-log :checked') && !document.activeElement?.matches('input, textarea, select');
  setInterval(async () => {
    if (document.hidden || busy) return;
    if (Date.now() - checked > EVERY) {
      busy = true;
      try { const d = await load(); next = sign(d) === mine ? null : d; } catch (e) { /* agent-viz may be restarting: try again later */ }
      busy = false; checked = Date.now(); $('b-reload').classList.toggle('new', !!next); $('b-reload').textContent = next ? 'Show new' : 'Refresh';
    }
    if (next && free()) { try { sessionStorage.setItem('agent-viz-next', JSON.stringify({ data: next, view: view() })); } catch (e) { return; } location.reload(); }
  }, 1000);
}
window.__map = { S, items, lastP: () => lastP, setView, select };
})().catch((e) => { document.getElementById('loading').textContent = 'The map could not be loaded. Check the terminal where agent-viz is running, then reload.'; console.error(e); });
