// PrintForge web UI. Plain JS, no build step. Talks to web/server.py.
'use strict';

// ------------------------------------------------------------------ helpers
const $ = (sel, el = document) => el.querySelector(sel);
const main = () => $('#main');
const PROPS = new Set(['value', 'checked', 'disabled', 'selected', 'hidden', 'indeterminate']);

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
    else if (k === 'html') el.innerHTML = v;
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (PROPS.has(k)) el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : String(c));
  }
  return el;
}
// el.fill(a, [b, c], null) = replaceChildren with nested arrays flattened and null/false dropped
Element.prototype.fill = function (...kids) {
  this.replaceChildren(...kids.flat(Infinity).filter(k => k != null && k !== false && k !== ''));
  return this;
};
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function api(path, opts = {}) {
  const headers = { 'X-PrintForge': '1', ...(opts.body ? { 'Content-Type': 'application/json' } : {}) };
  const r = await fetch(path, { ...opts, headers });
  const j = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
const post = (path, body) => api(path, { method: 'POST', body: JSON.stringify(body || {}) });

function toast(msg, kind = 'info', ms = 4500) {
  const t = h('div', { class: `toast ${kind}` }, msg);
  $('#toasts').append(t);
  setTimeout(() => t.remove(), ms);
}
async function act(btn, fn, okMsg) {
  if (btn) btn.disabled = true;
  try { const r = await fn(); if (okMsg) toast(okMsg, 'ok'); return r; }
  catch (e) { toast(e.message, 'err', 9000); throw e; }
  finally { if (btn) btn.disabled = false; }
}

function ago(t) {
  if (!t) return '';
  const s = (Date.now() / 1000) - (typeof t === 'number' ? t : Date.parse(t) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
const fmtSize = n => n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;
const ext = p => (p.split('.').pop() || '').toLowerCase();
const IMG = ['png', 'jpg', 'jpeg', 'webp', 'gif'];
const MODEL3D = ['stl', '3mf', 'obj', 'ply', 'glb', 'gltf'];
const TEXT = ['md', 'txt', 'log', 'py', 'json', 'csv', 'scad', 'yaml', 'yml', 'sh', 'ps1', 'svg'];
const ACCEPT = '.png,.jpg,.jpeg,.webp,.stl,.3mf,.step,.stp,.obj,.glb,.ply,.pdf,.svg,.dxf,.txt,.csv';
const rawUrl = (job, rel, bust) => `/api/raw/jobs/${encodeURIComponent(job)}/${rel.split('/').map(encodeURIComponent).join('/')}${bust ? `?t=${bust}` : ''}`;
const stripAnsi = s => s.replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, '').replace(/\x1b\][^\x07]*\x07/g, '');

const STATE_LABEL = { running: 'Running', questions: 'Needs answers', review: 'Ready for review', waiting: 'Waiting',
  done: 'Done', 'done-fail': 'Done (QA fail)', failed: 'Failed', stopped: 'Stopped', new: 'New', unknown: 'Unknown' };
const PHASES = ['council', 'judge', 'build', 'review', 'finalize', 'summary', 'metrics', 'retro'];
const PHASE_LABEL = { council: 'Council', judge: 'Judge', build: 'Build + QA', review: 'Your review', finalize: 'Finalize',
  summary: 'Summary', metrics: 'Metrics', retro: 'Learn' };
function badge(state, text) { return h('span', { class: `badge ${state}` }, text || STATE_LABEL[state] || state); }

// ------------------------------------------------------------------ markdown (small, safe: escapes first)
function mdInline(s, ctx) {
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (m, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (m, alt, url) => `[${alt}](${url})`)
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, t, url) => /^https?:/i.test(url)
      ? `<a href="${url}" target="_blank" rel="noopener">${t}</a>`
      : (ctx.job ? `<a class="filelink" data-file="${jobRel(url, ctx) || url}">${t}</a>` : t))
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/(^|[^*\w])\*([^*\s][^*]*)\*(?!\w)/g, '$1<i>$2</i>')
    .replace(/(^|\s)(https?:\/\/[^\s<]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
  return s.replace(/\u0000(\d+)\u0000/g, (m, i) => {
    const c = codes[+i];
    const rel = ctx.job && jobRel(c, ctx);
    return rel ? `<a class="filelink" data-file="${rel}"><code>${c}</code></a>` : `<code>${c}</code>`;
  });
}
function jobRel(p, ctx) {
  p = p.replace(/&amp;/g, '&').trim();
  const pre = `jobs/${ctx.job}/`;
  if (p.startsWith(pre)) return p.slice(pre.length);
  if (/^(out|qa|plans|critiques|review|input|work|tasks)\/[^\s]+$/.test(p) || /^(plan\.md|plan\.json|REVIEW\.md|summary\.md|notes\.md|request\.md)$/.test(p)) return p;
  return null;
}
function md(src, ctx = {}) {
  const L = esc(src || '').replace(/\r/g, '').split('\n');
  const out = [];
  let i = 0;
  const isBlock = l => /^```|^#{1,6}\s|^\s*>|^\s*([-*+]|\d+[.)])\s+|^\s*\|/.test(l);
  while (i < L.length) {
    const l = L[i];
    if (/^```/.test(l)) {
      const buf = []; i++;
      while (i < L.length && !/^```/.test(L[i])) buf.push(L[i++]);
      i++; out.push(`<pre><code>${buf.join('\n')}</code></pre>`);
    } else if (/^#{1,6}\s/.test(l)) {
      const n = l.match(/^#+/)[0].length;
      out.push(`<h${n}>${mdInline(l.slice(n).trim(), ctx)}</h${n}>`); i++;
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { out.push('<hr>'); i++; }
    else if (/^\s*\|/.test(l) && i + 1 < L.length && /^\s*\|?\s*:?-{2,}/.test(L[i + 1])) {
      const row = r => r.trim().replace(/^\||\|$/g, '').split('|').map(c => mdInline(c.trim(), ctx));
      const head = row(l); i += 2;
      const rows = [];
      while (i < L.length && /^\s*\|/.test(L[i])) rows.push(row(L[i++]));
      out.push(`<table><tr>${head.map(c => `<th>${c}</th>`).join('')}</tr>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</table>`);
    } else if (/^\s*&gt;/.test(l)) {
      const buf = [];
      while (i < L.length && /^\s*&gt;/.test(L[i])) buf.push(L[i++].replace(/^\s*&gt;\s?/, ''));
      out.push(`<blockquote>${md(buf.join('\n').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'"), ctx)}</blockquote>`);
    } else if (/^\s*([-*+]|\d+[.)])\s+/.test(l)) {
      const ordered = /^\s*\d/.test(l);
      const items = [];
      while (i < L.length && (/^\s*([-*+]|\d+[.)])\s+/.test(L[i]) || (/^\s{2,}\S/.test(L[i]) && items.length))) {
        const m = L[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
        if (m) items.push({ ind: m[1].length, text: m[3] });
        else items[items.length - 1].text += ' ' + L[i].trim();
        i++;
      }
      out.push(`<${ordered ? 'ol' : 'ul'}>${items.map(it => {
        let t = it.text.replace(/^\[( |x|X)\]\s*/, (m, c) => c.trim() ? '☑ ' : '☐ ');
        return `<li style="margin-left:${Math.min(it.ind, 8) * 8}px">${mdInline(t, ctx)}</li>`;
      }).join('')}</${ordered ? 'ol' : 'ul'}>`);
    } else if (!l.trim()) i++;
    else {
      const buf = [];
      while (i < L.length && L[i].trim() && !(buf.length && isBlock(L[i]))) buf.push(L[i++]);
      out.push(`<p>${mdInline(buf.join(' '), ctx)}</p>`);
    }
  }
  return out.join('\n');
}
const mdEl = (src, ctx, cls = '') => h('div', { class: `md ${cls}`, html: md(src, ctx) });

// ------------------------------------------------------------------ app state + router
const S = {
  overview: null, timers: {}, drafts: {}, drops: {}, fileSel: {}, prevJobStates: null, alerts: localStorage.pfAlerts === '1',
  view: null, jobId: null, job: null, jobTab: 'overview', sigs: {}, logFile: 'conductor', agentLines: 60,
  config: null, template: null, task: null, viewers: [],
};

function every(name, ms, fn) {
  clearInterval(S.timers[name]);
  const tick = () => { if (!document.hidden) fn(); };
  fn();
  S.timers[name] = setInterval(tick, ms);
}
function stop(...names) { for (const n of names) { clearInterval(S.timers[n]); delete S.timers[n]; } }
function stopViewTimers() { for (const n of Object.keys(S.timers)) if (n !== 'overview') stop(n); }
function disposeViewers(all = false) {   // viewers inside the modal stay unless all
  S.viewers = S.viewers.filter(v => {
    if (!all && v._el && v._el.closest('#modal')) return true;
    try { v.dispose(); } catch { /* ignore */ }
    return false;
  });
}
function disposeIn(el) { el.querySelectorAll('.viewer').forEach(x => { if (x._v) { x._v.dispose(); S.viewers = S.viewers.filter(v => v !== x._v); x._v = null; } }); }

function route() { const p = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent); return p.length ? p : ['jobs']; }

function render() {
  const [view, a, b] = route();
  document.querySelectorAll('#nav a').forEach(x => x.classList.toggle('active', x.dataset.nav === view));
  if (view === 'jobs' && S.view === 'jobs' && a && a === S.jobId && S.job) { switchTab(b || 'overview'); return; }
  stopViewTimers(); disposeViewers(); S.activeDrop = null;
  S.view = view;
  if (view === 'jobs') viewJobs(a, b);
  else if (view === 'new') viewNew();
  else if (view === 'config') viewConfig(a || 'agents');
  else if (view === 'knowledge') viewKnowledge(a, b);
  else if (view === 'system') viewSystem();
  else location.hash = '#/jobs';
}
window.addEventListener('hashchange', render);

// ------------------------------------------------------------------ global polling: herdr pill, job list, alerts
async function pollOverview() {
  try {
    const o = await api('/api/overview');
    S.overview = o;
    const pill = $('#herdr-pill');
    if (o.mock) { pill.className = 'pill mock'; pill.textContent = 'MOCK herdr'; pill.title = 'Started with --mock: fake agents, no tokens'; }
    else if (o.herdr.ok) { pill.className = 'pill ok'; pill.textContent = 'herdr ok'; pill.title = o.herdr.how; }
    else { pill.className = 'pill bad'; pill.textContent = 'herdr off'; pill.title = `${o.herdr.how}\n${o.herdr.hint}`; }
    checkAlerts(o.jobs);
    if (S.view === 'jobs') { renderJobList(); if (!S.jobId) renderDashboard(); }
    if (S.view === 'system') renderTasks();
  } catch (e) {
    const pill = $('#herdr-pill'); pill.className = 'pill bad'; pill.textContent = 'server offline'; pill.title = e.message;
  }
}

function needsYou(j) { return ['questions', 'review'].includes(j.state) || j.attention || j.stale; }
function checkAlerts(jobs) {
  const now = Object.fromEntries(jobs.map(j => [j.id, `${j.state}|${j.attention}`]));
  const n = jobs.filter(needsYou).length;
  document.title = n ? `(${n}) PrintForge` : 'PrintForge';
  if (S.prevJobStates) {
    for (const j of jobs) {
      const before = S.prevJobStates[j.id];
      if (before === undefined || before === now[j.id]) continue;
      let msg = null;
      if (j.attention) msg = `${j.name}: ${j.attention}`;
      else if (j.state === 'questions') msg = `${j.name}: the judge has questions for you`;
      else if (j.state === 'review') msg = `${j.name}: ready for your review`;
      else if (j.state === 'done') msg = `${j.name}: done (QA PASS)`;
      else if (j.state === 'done-fail') msg = `${j.name}: done, but QA failed`;
      else if (j.state === 'failed') msg = `${j.name}: FAILED`;
      if (!msg) continue;
      toast(msg, j.state === 'failed' || j.state === 'done-fail' ? 'err' : 'warn', 10000);
      if (S.alerts && 'Notification' in window && Notification.permission === 'granted') {
        const nt = new Notification('PrintForge', { body: msg, tag: j.id });
        nt.onclick = () => { window.focus(); location.hash = `#/jobs/${j.id}`; };
      }
    }
  }
  S.prevJobStates = now;
}
function setupAlertsButton() {
  const b = $('#notify-btn');
  const show = () => { b.textContent = `Alerts: ${S.alerts ? 'on' : 'off'}`; };
  show();
  b.onclick = async () => {
    if (!S.alerts && 'Notification' in window && Notification.permission !== 'granted') {
      const p = await Notification.requestPermission();
      if (p !== 'granted') { toast('The browser blocked notifications; in-page alerts still work.', 'warn'); }
    }
    S.alerts = !S.alerts; localStorage.pfAlerts = S.alerts ? '1' : '0'; show();
  };
}

// ------------------------------------------------------------------ jobs view
function viewJobs(id, tab) {
  S.jobId = id || null; S.job = null; S.sigs = {}; S.jobTab = tab || 'overview';
  main().fill(h('div', { class: 'jobs-layout' }, h('aside', { class: 'joblist', id: 'joblist' }), h('section', { id: 'jobmain' })));
  renderJobList();
  if (!id) { renderDashboard(); return; }
  $('#jobmain').fill(h('div', { class: 'loading' }, 'Loading job…'));
  every('job', 3000, () => refreshJob(id));
}

function renderJobList() {
  const el = $('#joblist');
  if (!el || !S.overview) return;
  const jobs = S.overview.jobs;
  const sig = JSON.stringify([S.jobId, jobs.map(j => [j.id, j.state, j.stale, j.attention, j.phases, Math.floor(j.updated / 60)])]);
  if (el._sig === sig) return;
  el._sig = sig;
  el.fill(
    h('div', { class: 'head' }, h('b', null, `Jobs (${jobs.length})`), h('span', { class: 'spacer' }),
      h('button', { class: 'small primary', onclick: () => { S.template = null; location.hash = '#/new'; } }, '+ New')),
    jobs.length ? null : h('div', { class: 'empty' }, 'No jobs yet'),
    jobs.map(j => h('a', { class: `jobitem ${j.id === S.jobId ? 'sel' : ''}`, href: `#/jobs/${encodeURIComponent(j.id)}` },
      h('div', { class: 'name', title: j.id }, needsYou(j) ? h('span', { class: 'attn' }, '● ') : null, j.name),
      h('div', { class: 'meta' }, badge(j.stale ? 'stale' : j.state, j.stale ? 'Stalled?' : null),
        h('span', { class: 'dots', title: `phases done: ${j.phases.join(', ') || 'none'}` }, PHASES.map(p => h('i', { class: j.phases.includes(p) ? 'on' : '' }))),
        h('span', { class: 'spacer' }), h('span', null, ago(j.updated))))));
}

function renderDashboard() {
  const el = $('#jobmain');
  if (!el || !S.overview) return;
  const jobs = S.overview.jobs;
  const sig = JSON.stringify([S.overview.herdr.ok, jobs.map(j => [j.id, j.state, j.stale, j.attention, j.preview, Math.floor(j.updated / 60)])]);
  if (el._sig === sig) return;
  el._sig = sig;
  const card = j => h('a', { class: 'card', href: `#/jobs/${encodeURIComponent(j.id)}` },
    h('div', { class: 'img' }, j.preview ? h('img', { src: rawUrl(j.id, 'out/preview.png', Math.floor(j.updated)), loading: 'lazy', alt: '' }) : 'no preview yet'),
    h('div', { class: 'b' }, h('div', { class: 'name', title: j.id }, j.name),
      h('div', { class: 'row small', style: { marginTop: '4px' } }, badge(j.stale ? 'stale' : j.state, j.stale ? 'Stalled?' : null), h('span', { class: 'muted' }, ago(j.updated))),
      j.attention ? h('div', { class: 'small attn', style: { marginTop: '4px' } }, j.attention) : null));
  const need = jobs.filter(needsYou), running = jobs.filter(j => j.state === 'running' && !needsYou(j));
  const rest = jobs.filter(j => !need.includes(j) && !running.includes(j)).slice(0, 12);
  const herdr = S.overview.herdr;
  el.fill(
    h('div', { class: 'row', style: { marginBottom: '14px' } }, h('h1', null, 'Dashboard'), h('span', { class: 'spacer' }),
      h('button', { class: 'primary', onclick: () => { S.template = null; location.hash = '#/new'; } }, '+ New job')),
    !herdr.ok && !S.overview.mock ? h('div', { class: 'callout red', style: { marginBottom: '12px' } },
      h('b', null, 'herdr is not reachable. '), herdr.hint || herdr.how, ' Jobs cannot run until it is; you can still create jobs, review outputs and edit config.') : null,
    need.length ? [h('h2', null, 'Needs you'), h('div', { class: 'cards', style: { marginBottom: '18px' } }, need.map(card))] : null,
    running.length ? [h('h2', null, 'Running'), h('div', { class: 'cards', style: { marginBottom: '18px' } }, running.map(card))] : null,
    h('h2', null, 'Recent'), rest.length ? h('div', { class: 'cards' }, rest.map(card)) : h('div', { class: 'empty' }, 'Nothing else yet.'));
}

async function refreshJob(id) {
  let d;
  try { d = await api(`/api/jobs/${encodeURIComponent(id)}`); }
  catch (e) { $('#jobmain')?.fill(h('div', { class: 'callout red' }, e.message)); stop('job'); return; }
  if (S.jobId !== id) return;
  const first = !S.job;
  S.job = d;
  if (first) {
    $('#jobmain').fill(h('div', { id: 'jobhead' }), h('div', { id: 'pipeline' }), h('div', { class: 'tabs', id: 'jobtabs' }), h('div', { id: 'tabc' }));
  }
  renderJobHead(d);
  renderPipeline(d);
  renderTabs(d);
  const sigs = {
    overview: JSON.stringify([d.status, d.state, d.phases, d.qa, d.rounds, d.attention, d.stale, d.web_running, d.questions, d.review_md, d.approved, d.files.length, d.agents.length]),
    files: JSON.stringify(d.files.map(f => [f.path, f.mtime])),
    outputs: JSON.stringify(d.files.filter(f => f.path.startsWith('out/')).map(f => [f.path, f.mtime])),
  };
  if (first) { switchTab(S.jobTab, true); S.sigs = sigs; return; }
  const t = S.jobTab;
  if (t === 'overview' && sigs.overview !== S.sigs.overview) renderOverview(d);
  if (t === 'files' && sigs.files !== S.sigs.files) renderFileTree(d);
  if (t === 'outputs' && sigs.outputs !== S.sigs.outputs) renderOutputs(d);
  S.sigs = sigs;
}

function renderJobHead(d) {
  const el = $('#jobhead');
  const buttons = [];
  const has = p => d.files.some(f => f.path === p);
  if (d.web_running) buttons.push(h('button', { class: 'danger', onclick: () => stopDialog(d) }, 'Stop'));
  else if (d.external) buttons.push(h('button', { onclick: () => stopDialog(d) }, 'Mark stopped'));
  else if (!['questions', 'review', 'done', 'done-fail'].includes(d.state)) {
    buttons.push(h('button', { class: 'primary', onclick: e => runJob(d, e.target) }, d.state === 'new' ? 'Run' : 'Resume'));
  }
  buttons.push(h('button', { onclick: e => act(e.target, () => post(`/api/jobs/${d.id}/open`, { path: '.' })), title: 'Open the job folder in Explorer' }, 'Open folder'));
  if (has('out/model.3mf')) buttons.push(h('button', { onclick: e => act(e.target, () => post(`/api/jobs/${d.id}/open`, { path: 'out/model.3mf' })), title: 'Open with the default app (Bambu Studio)' }, 'Open 3MF'));
  buttons.push(h('button', { onclick: () => useAsTemplate(d.id), title: 'Start a new job with the same request and input files' }, 'Use as template'));
  el.fill(h('div', { class: 'jobhead' },
    h('div', { style: { flex: 1, minWidth: '260px' } },
      h('div', { class: 'row' }, h('h1', null, d.name), badge(d.stale ? 'stale' : d.state, d.stale ? 'Stalled?' : null),
        d.web_running ? h('span', { class: 'small muted' }, `pid ${d.proc.pid}, ${(d.proc.args || []).join(' ').slice(0, 60)}`) : null),
      h('div', { class: 'statusline' }, d.id, ' · ', d.status || 'not started')),
    h('div', { class: 'row' }, buttons)));
}

function renderPipeline(d) {
  let cur = null;
  if (d.state === 'running') cur = PHASES.find(p => !d.phases.includes(p));
  const wait = d.state === 'review' ? 'review' : d.state === 'questions' ? 'judge' : null;
  $('#pipeline').fill(h('div', { class: 'pipeline' }, PHASES.map(p =>
    h('div', { class: `ph ${d.phases.includes(p) ? 'done' : ''} ${p === cur ? 'cur' : ''} ${p === wait ? 'wait' : ''}` }, PHASE_LABEL[p]))));
}

function renderTabs(d) {
  const tabs = [['overview', 'Overview'], ['agents', 'Agents', d.agents.length], ['log', 'Log'], ['files', 'Files', d.files.length], ['outputs', 'Outputs']];
  $('#jobtabs').fill(...tabs.map(([k, label, n]) => h('a', { href: `#/jobs/${encodeURIComponent(d.id)}/${k}`, class: S.jobTab === k ? 'active' : '' },
    label, n ? h('span', { class: 'count' }, n) : null)));
}

function switchTab(tab, force) {
  if (!force && tab === S.jobTab) return;
  stop('agents', 'log'); disposeViewers(); S.activeDrop = null;
  S.jobTab = tab;
  const d = S.job;
  if (!d) return;
  renderTabs(d);
  ({ overview: renderOverview, agents: renderAgents, log: renderLog, files: renderFiles, outputs: renderOutputs }[tab] || renderOverview)(d);
}

async function runJob(d, btn, force = false) {
  try {
    await act(btn, () => post(`/api/jobs/${d.id}/run`, { force }));
    toast('Conductor started', 'ok');
    refreshJob(d.id); pollOverview();
  } catch (e) {
    if (/STATUS says/.test(e.message) && confirm(`${e.message}\n\nResume anyway?`)) runJob(d, btn, true);
  }
}

function stopDialog(d) {
  const chk = h('input', { type: 'checkbox', checked: true });
  modal(h('div', { class: 'col' },
    h('h2', null, d.web_running ? 'Stop this job?' : 'Mark this job as stopped?'),
    h('p', null, d.web_running
      ? 'The conductor started from the web UI is killed. The job keeps every finished phase; Resume continues from there.'
      : 'This job was not started from the web UI (maybe from a herdr pane), so its conductor cannot be killed from here. If it really stopped, marking it lets you resume or revise it.'),
    h('label', { class: 'check' }, chk, 'Also press Ctrl+C in this job\'s working agents'),
    h('div', { class: 'row' }, h('span', { class: 'spacer' }), h('button', { onclick: closeModal }, 'Cancel'),
      h('button', { class: 'danger', onclick: async e => {
        const r = await act(e.target, () => post(`/api/jobs/${d.id}/stop`, { agents: chk.checked }));
        closeModal(); toast(`Stopped${r.interrupted.length ? `; interrupted ${r.interrupted.join(', ')}` : ''}`, 'ok'); refreshJob(d.id); pollOverview();
      } }, d.web_running ? 'Stop' : 'Mark stopped'))), 'narrow');
}

async function useAsTemplate(id) {
  S.template = await api(`/api/jobs/${encodeURIComponent(id)}/template`);
  location.hash = '#/new';
}

// ---------------- overview tab
function draft(key, el) {
  el.value = S.drafts[key] || '';
  el.addEventListener('input', () => { S.drafts[key] = el.value; });
  return el;
}

function renderOverview(d) {
  const c = $('#tabc');
  const ctx = { job: d.id };
  const blocks = [];

  // what needs doing now
  if (d.attention) blocks.push(h('div', { class: 'callout amber' }, h('b', null, 'Waiting for you: '), d.attention, '. ',
    h('a', { href: `#/jobs/${d.id}/agents` }, 'Open the Agents tab'), ' to see the dialog and answer it.'));
  if (d.state === 'running' && d.web_running) blocks.push(h('div', { class: 'callout blue' }, h('b', null, 'Running. '),
    `Started from the web UI ${ago(d.proc.started)}. Last log line: `, h('code', null, d.last_log || '…')));
  if (d.external) blocks.push(h('div', { class: `callout ${d.stale ? 'amber' : 'blue'}` },
    h('b', null, d.stale ? 'STATUS says running, but nothing changed for a long time. ' : 'Running outside the web UI. '),
    d.stale ? 'The conductor probably stopped (closed pane, reboot). Use “Mark stopped”, then Resume.'
      : 'Probably in a herdr pane. You can watch it here; Stop is only possible where it was started.',
    h('div', { class: 'small muted', style: { marginTop: '4px' } }, 'Last log line: ', h('code', null, d.last_log || '…'))));
  if (d.state === 'failed') blocks.push(h('div', { class: 'callout red' }, h('b', null, 'Failed. '), d.status.replace(/^FAILED:\s*/, ''),
    h('div', { class: 'small', style: { marginTop: '4px' } }, 'Check the Log tab, fix the cause, then Resume: finished phases are kept.')));
  if (d.state === 'stopped') blocks.push(h('div', { class: 'callout' }, d.status));
  if (d.state === 'questions') blocks.push(questionsPanel(d, ctx));
  if (d.state === 'review') blocks.push(reviewPanel(d, ctx));
  if (d.state === 'done' || d.state === 'done-fail') blocks.push(donePanel(d, ctx));

  // what the job is
  const plan = d.plan;
  const facts = plan ? h('div', { class: 'row small', style: { marginBottom: '8px' } },
    plan.job_type ? h('span', { class: 'chip' }, `type: ${plan.job_type}`) : null,
    plan.builder ? h('span', { class: 'chip' }, `builder: ${plan.builder}`) : null,
    plan.route ? h('span', { class: 'chip' }, `route: ${String(plan.route).slice(0, 60)}`) : null,
    plan.target_bbox_mm ? h('span', { class: 'chip' }, `target: ${plan.target_bbox_mm.join(' × ')} mm`) : null,
    plan.colors ? h('span', { class: 'chip' }, `colours: ${typeof plan.colors === 'object' ? JSON.stringify(plan.colors).slice(0, 40) : plan.colors}`) : null,
    plan.material ? h('span', { class: 'chip' }, `material: ${plan.material}`) : null,
    (plan.skills || []).map(s => h('span', { class: 'chip' }, s))) : null;
  const inputs = d.files.filter(f => f.path.startsWith('input/'));
  blocks.push(h('div', { class: 'two', style: { marginTop: '12px' } },
    h('div', { class: 'panel' }, h('h3', null, 'Request'), requestBody(d.request, ctx),
      inputs.length ? h('div', { class: 'thumbs' }, inputs.map(f => fileThumb(d, f))) : null),
    h('div', { class: 'col' },
      h('div', { class: 'panel' }, h('h3', null, 'Plan'), plan ? [facts,
        d.files.some(f => f.path === 'plan.md') ? h('a', { class: 'filelink', 'data-file': 'plan.md', href: '#' }, 'Read plan.md') : null,
        ' · ', h('a', { href: `#/jobs/${d.id}/files` }, 'council plans & critiques')]
        : h('div', { class: 'muted' }, 'No plan yet: the council and the judge write it.')),
      h('div', { class: 'panel' }, h('h3', null, `QA verdicts (${d.qa.length})`), d.qa.length ? h('div', { class: 'tl' }, d.qa.map(q =>
        h('div', { class: 'it' }, badge(/PASS/i.test(q.verdict) ? 'PASS' : /FAIL/i.test(q.verdict) ? 'FAIL' : '', q.verdict || '?'),
          h('div', { class: 'grow' }, h('a', { class: 'filelink', 'data-file': q.path, href: '#' }, `iteration ${q.n}`),
            ' ', Object.entries(q.scores).map(([k, v]) => h('span', { class: 'chip' }, `${k} ${v}`)),
            q.blind ? h('div', { class: 'small muted', style: { marginTop: '2px' } }, q.blind.length > 220 ? q.blind.slice(0, 220) + '…' : q.blind) : null))))
        : h('div', { class: 'muted' }, 'No QA yet.')),
      d.rounds.length ? h('div', { class: 'panel' }, h('h3', null, `Your review rounds (${d.rounds.length})`), h('div', { class: 'tl' }, d.rounds.map(r =>
        h('div', { class: 'it' }, badge(r.done ? (/PASS/.test(r.done) ? 'PASS' : 'FAIL') : 'running', r.done ? r.done.split(' ')[0] : 'pending'),
          h('div', { class: 'grow' }, h('b', null, `#${r.n} ${r.mode}`), ' ', h('span', { class: 'small' }, r.text.length > 260 ? r.text.slice(0, 260) + '…' : r.text),
            r.images.length ? h('div', { class: 'row', style: { marginTop: '4px' } }, r.images.map(p => h('a', { class: 'filelink small', 'data-file': p, href: '#' }, p.split('/').pop()))) : null))))) : null)));
  c.fill(...blocks);
}

function requestBody(text, ctx) {
  const opts = [], rest = [];
  let head = true;
  for (const line of text.replace(/\r/g, '').split('\n')) {
    if (/^# Request/.test(line)) continue;
    const m = head && line.match(/^(size|colors|material|review):\s*(.*)$/);
    if (m) opts.push(h('span', { class: 'chip' }, `${m[1]}: ${m[2]}`));
    else { if (/^## /.test(line)) head = false; rest.push(line); }
  }
  return [opts.length ? h('div', { class: 'row', style: { marginBottom: '6px' } }, opts) : null, mdEl(rest.join('\n'), ctx)];
}

function fileThumb(d, f) {
  const e = ext(f.path), name = f.path.split('/').pop();
  return h('div', { class: 'thumb', title: f.path, onclick: () => openFileModal(d.id, f.path) },
    IMG.includes(e) ? h('img', { src: rawUrl(d.id, f.path, Math.floor(f.mtime)), loading: 'lazy', alt: name })
      : h('div', { style: { height: '64px', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 700, color: 'var(--muted)' } }, e.toUpperCase()),
    h('div', { class: 'cap' }, name));
}

function questionsPanel(d, ctx) {
  const ta = draft(`ans:${d.id}`, h('textarea', { placeholder: 'Answer each question. Be concrete: sizes in mm, what to keep, what to change.' }));
  return h('div', { class: 'panel', style: { borderColor: 'var(--amber)' } },
    h('h2', null, 'The judge has questions'), mdEl(d.questions, ctx), ta,
    h('div', { class: 'row', style: { marginTop: '8px' } }, h('span', { class: 'spacer' }),
      h('button', { class: 'primary', onclick: async e => {
        await act(e.target, () => post(`/api/jobs/${d.id}/answer`, { text: ta.value }), 'Answers sent; the judge continues');
        delete S.drafts[`ans:${d.id}`]; refreshJob(d.id);
      } }, 'Answer and continue')));
}

function previewBlock(d) {
  const outs = d.files.filter(f => f.path.startsWith('out/') && IMG.includes(ext(f.path)));
  const prev = outs.find(f => f.path === 'out/preview.png');
  return h('div', null,
    prev ? h('img', { class: 'preview-big', src: rawUrl(d.id, prev.path, Math.floor(prev.mtime)), onclick: () => openFileModal(d.id, prev.path) }) : h('div', { class: 'muted' }, 'No preview.png'),
    h('div', { class: 'thumbs', style: { marginTop: '8px' } }, outs.filter(f => f !== prev).map(f => fileThumb(d, f))));
}

function reviseForm(d, title) {
  const key = `rev:${d.id}`;
  const ta = draft(key, h('textarea', { placeholder: 'What you see, what you want instead, and what to keep. e.g. “The horn is too long: the hanger must fit in a 48 mm gap. Keep the unicorn head.”' }));
  S.drops[key] = S.drops[key] || [];
  const mode = S.drafts[`${key}:mode`] || 'revise';
  const radio = (v, label, hint) => h('label', { class: 'check', style: { alignItems: 'flex-start' } },
    h('input', { type: 'radio', name: `mode-${d.id}`, value: v, checked: mode === v, onchange: () => { S.drafts[`${key}:mode`] = v; } }),
    h('span', null, h('b', null, label), h('br'), h('span', { class: 'small muted' }, hint)));
  return h('div', { class: 'col' },
    h('h3', null, title), ta,
    dropzone(S.drops[key], { compact: true, accept: '.png,.jpg,.jpeg,.webp', label: 'Add sketches, photos or examples (drop, click or paste)' }),
    h('div', { class: 'row', style: { gap: '18px' } },
      radio('revise', 'Revise', 'Same plan; the builder changes the model.'),
      radio('replan', 'Re-plan', 'Wrong approach; the judge writes a new plan first.')),
    h('div', { class: 'row' }, h('span', { class: 'spacer' }),
      h('button', { class: 'primary', onclick: async e => {
        const btn = e.target;
        btn.disabled = true;
        try {
          const images = await uploadAll(S.drops[key]);
          await post(`/api/jobs/${d.id}/revise`, { text: ta.value, replan: (S.drafts[`${key}:mode`] || 'revise') === 'replan', images });
          toast('Sent back; the agents are working on it', 'ok');
          delete S.drafts[key]; S.drops[key] = []; refreshJob(d.id); pollOverview();
        } catch (err) { toast(err.message, 'err', 9000); } finally { btn.disabled = false; }
      } }, 'Send back')));
}

function reviewPanel(d, ctx) {
  const note = draft(`apr:${d.id}`, h('input', { type: 'text', placeholder: 'Optional note with the approval' }));
  const last = d.qa[d.qa.length - 1];
  const rep = d.report;
  return h('div', { class: 'panel', style: { borderColor: 'var(--amber)' } },
    h('div', { class: 'row' }, h('h2', null, 'Ready for your review'), last ? badge(/PASS/i.test(last.verdict) ? 'PASS' : 'FAIL', `QA ${last.verdict}`) : null,
      rep ? h('span', { class: 'small muted' }, `${(rep.bbox_mm || []).join(' × ')} mm · watertight ${rep.watertight} · fits plate ${rep.fits_bed}`) : null),
    h('div', { class: 'two', style: { marginTop: '8px' } },
      previewBlock(d),
      h('div', { class: 'col' },
        h('div', { class: 'callout green' }, h('h3', null, 'Happy with it?'),
          h('div', { class: 'row' }, note, h('button', { class: 'primary', onclick: async e => {
            await act(e.target, () => post(`/api/jobs/${d.id}/approve`, { text: note.value }), 'Approved: finishing (3MF, slice, summary, learnings)');
            delete S.drafts[`apr:${d.id}`]; refreshJob(d.id); pollOverview();
          } }, 'Approve'))),
        h('div', { class: 'callout' }, reviseForm(d, 'Or send it back')),
        d.review_md ? h('details', null, h('summary', { class: 'small muted' }, 'REVIEW.md'), mdEl(d.review_md, ctx)) : null)));
}

function donePanel(d, ctx) {
  const key = `fb:${d.id}`;
  S.drops[key] = S.drops[key] || [];
  const ta = draft(key, h('textarea', { placeholder: 'How did the print go? Warping, strength, fit, colours, supports… This becomes learnings for the next jobs.' }));
  const hasSummary = d.files.some(f => f.path === 'summary.md');
  return h('div', { class: 'panel', style: { borderColor: d.state === 'done' ? 'var(--green)' : 'var(--red)' } },
    h('h2', null, d.state === 'done' ? 'Done' : 'Done, but QA failed: check qa/ before printing'),
    h('div', { class: 'two' },
      previewBlock(d),
      h('div', { class: 'col' },
        hasSummary ? h('a', { class: 'filelink', 'data-file': 'summary.md', href: '#' }, 'Read summary.md') : null,
        h('div', { class: 'callout' }, h('h3', null, 'Print feedback'), ta,
          dropzone(S.drops[key], { compact: true, accept: '.png,.jpg,.jpeg,.webp', label: 'Photos of the print (optional)' }),
          h('div', { class: 'row', style: { marginTop: '8px' } },
            h('button', { onclick: async e => {
              const r = await act(e.target, () => post(`/api/jobs/${d.id}/learn`), 'Retrospective started');
              refreshJob(d.id); return r;
            }, title: 'pf learn: the librarian turns the feedback into knowledge' }, 'Re-run retrospective'),
            h('span', { class: 'spacer' }),
            h('button', { class: 'primary', onclick: async e => {
              const btn = e.target; btn.disabled = true;
              try {
                const photos = await uploadAll(S.drops[key]);
                const r = await post(`/api/jobs/${d.id}/feedback`, { text: ta.value, photos });
                toast(r.message || 'Feedback recorded', 'ok', 8000);
                delete S.drafts[key]; S.drops[key] = []; renderOverview(d);
              } catch (err) { toast(err.message, 'err'); } finally { btn.disabled = false; }
            } }, 'Save feedback'))),
        h('details', { class: 'callout' }, h('summary', null, h('b', null, 'Send back for changes')), reviseForm(d, '')))));
}

// ---------------- agents tab
function renderAgents(d) {
  const c = $('#tabc');
  const sel = h('select', { style: { width: 'auto' }, onchange: e => { S.agentLines = +e.target.value; pollAgents(); } },
    [40, 60, 120, 250].map(n => h('option', { value: n, selected: n === S.agentLines }, `${n} lines`)));
  c.fill(
    h('div', { class: 'row', style: { marginBottom: '10px' } },
      h('span', { class: 'muted' }, 'Live mirror of each agent\'s herdr pane (refreshed every 2.5 s). For anything beyond answering a dialog, use the herdr window.'),
      h('span', { class: 'spacer' }), sel),
    h('div', { id: 'agent-err' }),
    d.agents.length ? h('div', { class: 'agents', id: 'agents' }) : h('div', { class: 'empty' }, 'No agents started yet.'));
  if (d.agents.length) every('agents', 2500, pollAgents);
}

async function pollAgents() {
  const d = S.job, grid = $('#agents');
  if (!d || !grid) return;
  let r;
  try { r = await api(`/api/jobs/${encodeURIComponent(d.id)}/agents?lines=${S.agentLines}`); }
  catch (e) { $('#agent-err').fill(h('div', { class: 'callout red' }, e.message)); return; }
  $('#agent-err').fill(r.error ? h('div', { class: 'callout red', style: { marginBottom: '10px' } }, r.error) : '');
  for (const a of r.agents) {
    let card = grid.querySelector(`[data-agent="${CSS.escape(a.name)}"]`);
    if (!card) {
      const key = (k, label = k) => h('button', { class: 'small', onclick: e => sendKeys(a.name, [k], e.target) }, label);
      card = h('div', { class: 'agent', 'data-agent': a.name },
        h('div', { class: 'ah' }, h('b', null, a.name), h('span', { class: 'small muted' }, `${a.kind} · ${a.pane}`), h('span', { class: 'spacer' }), h('span', { class: 'st' })),
        h('pre', { class: 'screen' }),
        h('div', { class: 'af' }, h('span', { class: 'small muted' }, 'Keys:'), key('1'), key('2'), key('3'), key('enter', 'Enter'), key('escape', 'Esc'),
          key('y'), key('n'), key('up', '↑'), key('down', '↓'), h('span', { class: 'spacer' }),
          h('button', { class: 'small danger', onclick: e => { if (confirm(`Press Ctrl+C in ${a.name}? This interrupts its current turn.`)) sendKeys(a.name, ['ctrl+c'], e.target); } }, 'Ctrl+C'),
          a.blocked_file ? h('a', { class: 'filelink small', 'data-file': `work/${a.name}.blocked.txt`, href: '#' }, 'last dialog') : null));
      grid.append(card);
    }
    card.classList.toggle('blocked', a.state === 'blocked');
    card.querySelector('.st').fill(badge(a.state, a.state === 'blocked' ? 'waiting for you' : a.state));
    const pre = card.querySelector('.screen');
    const text = stripAnsi(a.screen || (a.state === 'missing' ? '(this agent is gone: its herdr workspace was closed)' : ''));
    if (pre.textContent !== text) {
      const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 40;
      pre.textContent = text;
      if (atBottom) pre.scrollTop = pre.scrollHeight;
    }
  }
}
async function sendKeys(name, keys, btn) {
  await act(btn, () => post(`/api/jobs/${encodeURIComponent(S.job.id)}/agents/${encodeURIComponent(name)}/keys`, { keys }), `Sent ${keys.join(' ')} to ${name}`);
  setTimeout(pollAgents, 600);
}

// ---------------- log tab
function renderLog(d) {
  const c = $('#tabc');
  const pre = h('div', { class: 'log', id: 'logpre' });
  const tab = (k, label) => h('a', { href: '#', class: S.logFile === k ? 'active' : '', onclick: e => { e.preventDefault(); S.logFile = k; renderLog(d); } }, label);
  c.fill(h('div', { class: 'row', style: { marginBottom: '8px' } },
    h('div', { class: 'subnav', style: { margin: 0 } }, tab('conductor', 'Conductor log'), tab('console', 'Console (runs from the web UI)')),
    h('span', { class: 'spacer' }), h('span', { class: 'small muted' }, 'Live; scroll up to pause auto-scroll')), pre);
  S.logPos = -1;
  every('log', 1500, pollLog);
}
async function pollLog() {
  const pre = $('#logpre');
  if (!pre || !S.job) return;
  const r = await api(`/api/jobs/${encodeURIComponent(S.job.id)}/log?file=${S.logFile}&pos=${S.logPos}`).catch(() => null);
  if (!r || $('#logpre') !== pre) return;
  if (r.reset) pre.fill();
  if (r.reset && !r.text) pre.append(h('span', { class: 'muted' }, S.logFile === 'console' ? 'Nothing run from the web UI yet.' : 'No log yet.'));
  S.logPos = r.pos;
  if (!r.text) return;
  const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 60;
  const frag = document.createDocumentFragment();
  for (const line of stripAnsi(r.text).split(/(?<=\n)/)) {
    const cls = /STATUS:/.test(line) ? 'status' : /NOTIFY:/.test(line) ? 'notify' : /phase done/.test(line) ? 'phase'
      : /^===/.test(line) ? 'sep' : /FAILED|Traceback|Error|WARNING|failed|refused/.test(line) ? 'err' : '';
    frag.append(cls ? h('span', { class: cls }, line) : line);
  }
  pre.append(frag);
  if (atBottom || r.reset) pre.scrollTop = pre.scrollHeight;
}

// ---------------- files tab
function renderFiles(d) {
  $('#tabc').fill(h('div', { class: 'files' }, h('div', { class: 'filetree', id: 'filetree' }), h('div', { class: 'fileview panel', id: 'fileview' })));
  renderFileTree(d);
  const sel = S.fileSel[d.id];
  if (sel && d.files.some(f => f.path === sel)) showFile(d.id, sel, $('#fileview'));
  else $('#fileview').fill(h('div', { class: 'empty' }, 'Pick a file on the left.'));
}
const DIR_ORDER = ['', 'input', 'plans', 'critiques', 'qa', 'review', 'out', 'tasks', 'work', 'feedback'];
function renderFileTree(d) {
  const tree = $('#filetree');
  if (!tree) return;
  const groups = {};
  for (const f of d.files) { const i = f.path.indexOf('/'); const dir = i < 0 ? '' : f.path.slice(0, i); (groups[dir] = groups[dir] || []).push(f); }
  const dirs = Object.keys(groups).sort((a, b) => ((DIR_ORDER.indexOf(a) + 1) || 99) - ((DIR_ORDER.indexOf(b) + 1) || 99) || a.localeCompare(b));
  tree.fill(...dirs.map(dir => [h('div', { class: 'dir' }, dir || 'job'),
    groups[dir].map(f => h('a', { href: '#', class: S.fileSel[d.id] === f.path ? 'sel' : '', title: `${f.path} · ${new Date(f.mtime * 1000).toLocaleString()}`,
      onclick: e => { e.preventDefault(); S.fileSel[d.id] = f.path; tree.querySelectorAll('a.sel').forEach(x => x.classList.remove('sel')); e.currentTarget.classList.add('sel'); showFile(d.id, f.path, $('#fileview')); } },
      h('span', null, dir ? f.path.slice(dir.length + 1) : f.path), h('span', { class: 'sz' }, fmtSize(f.size))))]).flat());
}

async function showFile(job, rel, el) {
  disposeIn(el);
  const e = ext(rel), url = rawUrl(job, rel, Date.now());
  const head = h('div', { class: 'row', style: { marginBottom: '8px' } }, h('b', { class: 'mono' }, rel), h('span', { class: 'spacer' }),
    h('a', { class: 'btn small', href: rawUrl(job, rel) + '?download=1' }, 'Download'),
    h('button', { class: 'small', onclick: ev => act(ev.target, () => post(`/api/jobs/${job}/open`, { path: rel })), title: 'Open with the default app on this PC' }, 'Open'));
  el.fill(head, h('div', { class: 'loading' }, 'Loading…'));
  let body;
  if (IMG.includes(e)) body = h('img', { class: 'full', src: url });
  else if (MODEL3D.includes(e)) { body = h('div', { class: 'viewer' }); mount3d(body, url, e); }
  else if (TEXT.includes(e)) {
    let t = await (await fetch(url)).text();
    const big = t.length > 600000; if (big) t = t.slice(0, 600000);
    if (e === 'md') body = mdEl(t, { job });
    else if (e === 'json') { try { t = JSON.stringify(JSON.parse(t), null, 2); } catch { /* keep raw */ } body = h('pre', { class: 'text' }, t); }
    else if (e === 'csv') body = csvTable(t);
    else body = h('pre', { class: 'text' }, t);
    if (big) body = h('div', null, h('div', { class: 'callout amber' }, 'Large file: showing the first 600 KB.'), body);
  } else body = h('div', { class: 'empty' }, `No preview for .${e} files. Use Download or Open.`);
  el.fill(head, body);
}

function csvTable(t) {
  const rows = t.trim().split(/\r?\n/).map(l => l.split(','));
  return h('table', { class: 't' }, h('tr', null, rows[0].map(c => h('th', null, c))), rows.slice(1).map(r => h('tr', null, r.map(c => h('td', null, c)))));
}

// ---------------- outputs tab
function renderOutputs(d) {
  disposeViewers();
  const c = $('#tabc');
  const outs = d.files.filter(f => f.path.startsWith('out/'));
  if (!outs.length) { c.fill(h('div', { class: 'empty' }, 'No outputs yet: the builder writes them to out/.')); return; }
  const models = outs.filter(f => MODEL3D.includes(ext(f.path)));
  const pick = ['out/model_colored.obj', 'out/model.stl', 'out/model.3mf'].find(p => models.some(f => f.path === p)) || models[0]?.path;
  const viewer = h('div', { class: 'viewer' });
  const msel = h('select', { style: { width: 'auto' }, onchange: e => { mount3d(viewer, rawUrl(d.id, e.target.value, Date.now()), ext(e.target.value)); } },
    models.map(f => h('option', { value: f.path, selected: f.path === pick }, f.path.slice(4))));
  const rep = d.report;
  const params = outs.find(f => f.path === 'out/params.md');
  const repRows = rep ? [['Size (mm)', (rep.bbox_mm || []).join(' × ')], ['Watertight', rep.watertight], ['Fits the plate', rep.fits_bed],
    ['Volume', rep.volume_cm3 != null ? `${rep.volume_cm3} cm³` : ''], ['Triangles', rep.faces], ['Overhang ratio', rep.overhang_ratio],
    ['Bed contact', rep.bed_contact_mm2 != null ? `${rep.bed_contact_mm2} mm²` : ''], ['Has colour', rep.has_colour]] : [];
  c.fill(
    h('div', { class: 'two' },
      h('div', { class: 'panel' }, h('div', { class: 'row', style: { marginBottom: '8px' } }, h('h3', { style: { margin: 0 } }, '3D model'), h('span', { class: 'spacer' }), models.length ? msel : null),
        models.length ? viewer : h('div', { class: 'muted' }, 'No 3D file in out/ yet.')),
      h('div', { class: 'panel' }, h('h3', null, 'Preview'), previewBlock(d))),
    h('div', { class: 'two', style: { marginTop: '12px' } },
      h('div', { class: 'panel' }, h('h3', null, 'Mesh check (report.json)'), rep ? h('table', { class: 't' }, repRows.map(([k, v]) =>
        h('tr', null, h('th', null, k), h('td', null, v === true ? '✔ yes' : v === false ? '✘ no' : String(v ?? ''))))) : h('div', { class: 'muted' }, 'No report.json yet.')),
      h('div', { class: 'panel', id: 'params' }, h('h3', null, 'Print parameters'), params ? h('div', { class: 'loading' }, 'Loading…') : h('div', { class: 'muted' }, 'No params.md yet.'))),
    h('div', { class: 'panel', style: { marginTop: '12px' } }, h('h3', null, 'All outputs'), h('table', { class: 't' },
      outs.map(f => h('tr', null, h('td', null, h('a', { class: 'filelink', 'data-file': f.path, href: '#' }, f.path.slice(4))), h('td', null, fmtSize(f.size)),
        h('td', null, h('a', { href: rawUrl(d.id, f.path) + '?download=1' }, 'download')))))));
  if (pick) mount3d(viewer, rawUrl(d.id, pick, Date.now()), ext(pick));
  if (params) fetch(rawUrl(d.id, params.path, Date.now())).then(r => r.text()).then(t => {
    const el = $('#params'); if (el) el.fill(h('h3', null, 'Print parameters'), mdEl(t, { job: d.id }));
  });
}

// ------------------------------------------------------------------ 3D, modal, files
async function mount3d(el, source, e) {
  el.classList.add('viewer');
  if (el._v) { el._v.dispose(); S.viewers = S.viewers.filter(v => v !== el._v); el._v = null; }
  if (e === 'step' || e === 'stp') { el.fill(h('div', { class: 'msg' }, 'STEP files cannot be previewed in the browser.')); return; }
  try {
    const v = await import('./viewer3d.js');
    const bed = S.config?.printer?.data?.printer?.build_volume_mm?.[0];
    const viewer = await v.mount(el, source, e, { bed: bed || 256 });
    viewer._el = el; el._v = viewer; S.viewers.push(viewer);
  } catch (err) {
    el.fill(h('div', { class: 'msg' }, `The 3D viewer needs internet access once (three.js from cdn.jsdelivr.net). ${err.message || err}`));
  }
}

function modal(content, cls = '') {
  const m = $('#modal');
  m.fill(h('div', { class: `box ${cls}` }, content));
  m.hidden = false;
  m.onclick = e => { if (e.target === m) closeModal(); };
}
function closeModal() { const m = $('#modal'); disposeIn(m); m.hidden = true; m.fill(); }
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#modal').hidden) closeModal(); });

function openFileModal(job, rel) {
  const box = h('div', { class: 'fileview' });
  modal(h('div', null, h('div', { class: 'row', style: { justifyContent: 'flex-end' } }, h('button', { class: 'small', onclick: closeModal }, 'Close')), box));
  showFile(job, rel, box);
}

// links to job files anywhere (markdown, lists): open in a modal
document.addEventListener('click', e => {
  const a = e.target.closest('a.filelink');
  if (!a || !S.job || S.view !== 'jobs') return;
  e.preventDefault();
  const rel = a.dataset.file;
  if (S.job.files.some(f => f.path === rel)) openFileModal(S.job.id, rel);
  else toast(`${rel} does not exist (yet)`, 'warn');
});

// ------------------------------------------------------------------ uploads + dropzone
function upload(file, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open('POST', `/api/upload?name=${encodeURIComponent(file.name)}`);
    x.setRequestHeader('X-PrintForge', '1');
    x.upload.onprogress = e => onProgress && e.lengthComputable && onProgress(e.loaded / e.total);
    x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch { /* */ } x.status < 300 ? resolve(j) : reject(new Error(j.error || x.statusText)); };
    x.onerror = () => reject(new Error('upload failed'));
    x.send(file);
  });
}
async function uploadAll(list, bar) {
  const out = [];
  const total = list.reduce((s, it) => s + (it.file && !it.token ? it.file.size : 0), 0) || 1;
  let done = 0;
  for (const it of list) {
    if (it.existing) { out.push({ job: it.existing.job, path: it.existing.path, note: it.note || '' }); continue; }
    if (!it.token) {
      const r = await upload(it.file, p => { if (bar) bar.style.width = `${((done + p * it.file.size) / total) * 100}%`; });
      it.token = r.token; done += it.file.size;
    }
    out.push({ upload: it.token, note: it.note || '' });
  }
  if (bar) bar.style.width = '100%';
  return out;
}

function dropzone(list, { accept = ACCEPT, compact = false, notes = false, label } = {}) {
  const wrap = h('div');
  const input = h('input', { type: 'file', multiple: true, accept, hidden: true, onchange: () => { add([...input.files]); input.value = ''; } });
  const zone = h('div', { class: `drop ${compact ? 'compact' : ''}`, tabindex: 0, onclick: () => input.click() },
    label || 'Drop images, 3D files (STL, 3MF, STEP, OBJ, GLB, PLY) or references (PDF, SVG, DXF) here, click to choose, or paste a screenshot');
  const cards = h('div', { class: 'fcards' });
  const okExt = accept.split(',').map(s => s.replace('.', '').trim());
  function add(files) {
    for (const f of files) {
      if (!okExt.includes(ext(f.name))) { toast(`${f.name}: file type not accepted here`, 'warn'); continue; }
      list.push({ file: f, note: '', url: IMG.includes(ext(f.name)) ? URL.createObjectURL(f) : null });
    }
    draw();
  }
  function draw() {
    cards.fill(...list.map((it, i) => {
      const name = it.file ? it.file.name : it.existing.name, e = ext(name);
      const icon = it.url ? h('img', { src: it.url, alt: '' })
        : it.existing && IMG.includes(e) ? h('img', { src: rawUrl(it.existing.job, it.existing.path), alt: '' }) : e.toUpperCase();
      return h('div', { class: 'fcard' }, h('div', { class: 'ic' }, icon),
        h('div', { class: 'col', style: { gap: '4px', minWidth: 0 } },
          h('div', { class: 'nm', title: name }, name, h('span', { class: 'small muted' }, ` ${it.file ? fmtSize(it.file.size) : `from ${it.existing.job.slice(16)}`}`)),
          notes ? h('input', { type: 'text', value: it.note || '', placeholder: 'What is this file? e.g. “the real rail: measure it”, “copy this style”, “the part to remix”', oninput: ev => { it.note = ev.target.value; } }) : null),
        h('div', { class: 'row' },
          MODEL3D.includes(e) ? h('button', { class: 'small', type: 'button', onclick: () => preview3d(it) }, '3D') : null,
          h('button', { class: 'small ghost', type: 'button', title: 'Remove', onclick: () => { list.splice(i, 1); draw(); } }, '✕')));
    }));
  }
  zone.addEventListener('dragover', e => { e.preventDefault(); zone.classList.add('over'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('over'));
  zone.addEventListener('drop', e => { e.preventDefault(); zone.classList.remove('over'); add([...e.dataTransfer.files]); });
  zone.addEventListener('focus', () => { S.activeDrop = add; });
  S.activeDrop = add;
  wrap.append(input, zone, cards);
  draw();
  return wrap;
}
window.addEventListener('paste', e => {
  const files = [...(e.clipboardData?.files || [])];
  if (!files.length || !S.activeDrop) return;
  e.preventDefault();
  S.activeDrop(files.map((f, i) => f.name && f.name !== 'image.png' ? f : new File([f], `pasted-${new Date().toISOString().slice(11, 19).replace(/:/g, '')}${i ? '-' + i : ''}.${(f.type.split('/')[1] || 'png').replace('jpeg', 'jpg')}`, { type: f.type })));
});
function preview3d(it) {
  const box = h('div', { class: 'viewer', style: { height: '70vh' } });
  modal(h('div', null, h('div', { class: 'row', style: { marginBottom: '8px' } }, h('b', null, it.file ? it.file.name : it.existing.name), h('span', { class: 'spacer' }), h('button', { class: 'small', onclick: closeModal }, 'Close')), box));
  const name = it.file ? it.file.name : it.existing.name;
  mount3d(box, it.file || rawUrl(it.existing.job, it.existing.path), ext(name));
}

// ------------------------------------------------------------------ new job
async function viewNew() {
  if (!S.config) S.config = await api('/api/config').catch(() => null);
  const t = S.template || {};
  const files = (t.files || []).map(f => ({ existing: f, note: f.note }));
  S.newFiles = files;
  const printer = S.config?.printer?.data || {};
  const fil = S.config?.filaments?.data || {};
  const models = S.config?.models?.data || {};
  const mats = Object.keys(printer.materials || {});
  const desc = h('textarea', { style: { minHeight: '140px' }, value: t.desc || '',
    placeholder: 'What should be printed? e.g. “A wall hook for a 20 mm towel rail that holds 2 kg” or “Like the photo, but with a unicorn on top and the name Alba”.' });
  const size = h('input', { type: 'text', value: t.size || '', placeholder: 'e.g. 120 mm tall · fits a 48 mm gap · 28 cm wide' });
  const colors = h('select', null,
    h('option', { value: '' }, `Default (${printer.multicolor?.default_mode || 'ask'})`),
    [['ask', 'Ask: the council proposes, you confirm'], ['off', 'Off: single colour'], ['palette', 'Palette: the loaded filaments'], ['kmeans', 'K-means: best colours (may suggest swaps)']]
      .map(([v, l]) => h('option', { value: v, selected: t.colors === v }, l)));
  const material = h('select', null, h('option', { value: '' }, `Default (${printer.defaults?.material || 'PLA'})`), mats.map(m => h('option', { value: m, selected: t.material === m }, m)));
  const humanDefault = models.roles?.human_review !== false;
  const review = h('select', null, h('option', { value: '' }, `Default (${humanDefault ? 'on' : 'off'})`),
    h('option', { value: 'on', selected: t.review === 'on' }, 'On: pause for my review'), h('option', { value: 'off', selected: t.review === 'off' }, 'Off: finish without asking'));
  const name = h('input', { type: 'text', placeholder: 'optional short name (job folder)' });
  const swatches = h('div', { class: 'row small' }, (fil.slots || []).map(s => h('span', { class: 'row', style: { gap: '4px' }, title: `${s.where}: ${s.name}` }, h('span', { class: 'swatch', style: { background: s.hex } }), `${s.slot}`)));
  const bar = h('i');
  const progress = h('div', { class: 'progress', hidden: true }, bar);
  const herdr = S.overview?.herdr;
  const canRun = S.overview?.mock || herdr?.ok;
  async function submit(run, btn) {
    if (!desc.value.trim() && !files.length) { toast('Write a description or add a file', 'warn'); return; }
    btn.disabled = true; progress.hidden = false; bar.style.width = '0';
    try {
      const fl = await uploadAll(files, bar);
      const r = await post('/api/jobs', { desc: desc.value, size: size.value, colors: colors.value, material: material.value, review: review.value, name: name.value, files: fl, run });
      toast(run ? 'Job created and started' : 'Job created', 'ok');
      S.template = null;
      location.hash = `#/jobs/${encodeURIComponent(r.id)}`;
      pollOverview();
    } catch (e) { toast(e.message, 'err', 9000); }
    finally { btn.disabled = false; progress.hidden = true; }
  }
  main().fill(h('div', { style: { maxWidth: '980px', margin: '0 auto' } },
    h('div', { class: 'row', style: { marginBottom: '12px' } }, h('h1', null, 'New job'),
      t.files || t.desc ? h('span', { class: 'chip' }, 'from template') : null, h('span', { class: 'spacer' }),
      t.desc || t.files ? h('button', { class: 'small', onclick: () => { S.template = null; viewNew(); } }, 'Clear template') : null),
    !canRun ? h('div', { class: 'callout amber', style: { marginBottom: '12px' } }, 'herdr is not reachable, so the job can be created but not run yet. ', herdr?.hint || '') : null,
    h('div', { class: 'panel' },
      h('label', { class: 'field' }, 'Describe what you want', h('span', { class: 'hint' }, 'What it is, what it is for, sizes that matter, what to keep from the references, what to change.'), desc)),
    h('div', { class: 'panel' }, h('h3', null, 'Images and files'),
      h('p', { class: 'small muted', style: { marginTop: 0 } }, 'Photos, sketches, screenshots, an STL/3MF/STEP to remix, drawings. Say what each one is for: it changes how the agents use it.'),
      dropzone(files, { notes: true })),
    h('div', { class: 'panel' }, h('h3', null, 'Options'),
      h('div', { class: 'form-grid' },
        h('label', { class: 'field' }, 'Size', size),
        h('label', { class: 'field' }, 'Colours', colors, swatches),
        h('label', { class: 'field' }, 'Material', material),
        h('label', { class: 'field' }, 'Human review', review),
        h('label', { class: 'field' }, 'Name', name))),
    h('div', { class: 'panel' }, progress,
      h('div', { class: 'row', style: { marginTop: '6px' } }, h('span', { class: 'muted small' }, 'Runs the council → judge → build + QA → your review → finalize pipeline.'), h('span', { class: 'spacer' }),
        h('button', { onclick: e => submit(false, e.target) }, 'Create only'),
        h('button', { class: 'primary', disabled: !canRun, onclick: e => submit(true, e.target) }, 'Create and run')))));
  desc.focus();
}

// ------------------------------------------------------------------ config
const CFG_TABS = [['agents', 'Agents & roles'], ['printer', 'Printer'], ['filaments', 'Filaments'], ['gen3d', '3D generation'], ['run', 'Run settings'], ['raw', 'Raw YAML']];
async function viewConfig(sub) {
  main().fill(h('div', { style: { maxWidth: '1100px', margin: '0 auto' } },
    h('div', { class: 'row', style: { marginBottom: '8px' } }, h('h1', null, 'Configuration'), h('span', { class: 'spacer' }),
      h('span', { class: 'small muted' }, 'Edits the YAML blocks in config/*.md and keeps their comments. Every save is validated and backed up to results/web/config-backups/. Running jobs keep the config they started with.')),
    h('div', { class: 'subnav' }, CFG_TABS.map(([k, l]) => h('a', { href: `#/config/${k}`, class: k === sub ? 'active' : '' }, l))),
    h('div', { id: 'cfg' }, h('div', { class: 'loading' }, 'Loading…'))));
  try { S.config = await api('/api/config'); } catch (e) { $('#cfg').fill(h('div', { class: 'callout red' }, e.message)); return; }
  renderConfig(sub);
}
async function reloadConfig(sub) { S.config = await api('/api/config'); renderConfig(sub); }
function renderConfig(sub) {
  const el = $('#cfg');
  if (!el) return;
  const errs = ['models', 'printer', 'filaments'].filter(n => S.config[n].error).map(n => h('div', { class: 'callout red' }, `config/${n}.md: ${S.config[n].error}`));
  const fn = { agents: cfgAgents, printer: cfgPrinter, filaments: cfgFilaments, gen3d: cfgGen3d, run: cfgRun, raw: cfgRaw }[sub] || cfgAgents;
  el.fill(...errs, fn(sub));
}

async function saveField(file, path, value, sub) {
  try {
    await post(`/api/config/${file}/set`, { path, value });
    toast(`Saved ${path.join('.')}`, 'ok', 2500);
  } catch (e) { toast(e.message, 'err', 9000); }
  await reloadConfig(sub);
}

function cfgInput(file, f, sub) {
  const v = f.value;
  const save = val => saveField(file, f.path, val, sub);
  if (!f.editable) return h('div', null, h('code', null, JSON.stringify(v)), h('div', { class: 'hint' }, 'Nested value: edit it in Raw YAML.'));
  if (typeof v === 'boolean') return h('label', { class: 'switch' }, h('input', { type: 'checkbox', checked: v, onchange: e => save(e.target.checked) }), h('span'));
  if (typeof v === 'number') return h('input', { type: 'number', value: v, step: Number.isInteger(v) ? 1 : 'any', style: { maxWidth: '180px' },
    onchange: e => { const n = Number(e.target.value); if (e.target.value === '' || Number.isNaN(n)) { toast('Enter a number', 'warn'); return; } save(n); } });
  if (Array.isArray(v)) {
    const nums = v.length && v.every(x => typeof x === 'number');
    return h('input', { type: 'text', value: v.join(', '), placeholder: 'comma separated',
      onchange: e => save(e.target.value.split(',').map(s => s.trim()).filter(Boolean).map(s => nums ? Number(s) : s)) });
  }
  // a comment like "ask | auto | off   (...)" lists the allowed values: offer a dropdown
  const en = (f.comment || '').match(/^([\w.()-]+(?:\s*\|\s*[\w.()-]+)+)/);
  if (en) {
    const opts = en[1].split('|').map(x => x.trim());
    if (!opts.includes(v)) opts.unshift(v);
    return h('select', { style: { maxWidth: '260px' }, onchange: e => save(e.target.value) }, opts.map(o => h('option', { value: o, selected: o === v }, o)));
  }
  return h('input', { type: 'text', value: v ?? '', onchange: e => save(e.target.value) });
}
function cfgFields(file, prefix, sub, skip = []) {
  const fields = S.config[file].fields.filter(f => prefix.every((k, i) => f.path[i] === k) && !skip.some(s => f.path.join('.').startsWith(s)));
  return fields.map(f => h('div', { class: 'cfield' },
    h('div', { class: 'k', title: f.path.join('.') }, f.path.slice(prefix.length).join('.')),
    h('div', null, cfgInput(file, f, sub),
      f.comment ? h('div', { class: 'hint' }, f.comment) : null,
      f.doc?.length ? h('div', { class: 'hint', title: f.doc.join('\n') }, f.doc.join(' ').length > 240 ? f.doc.join(' ').slice(0, 240) + '…' : f.doc.join(' ')) : null)));
}

function cfgAgents(sub) {
  const data = S.config.models.data, checks = S.config.checks;
  const agents = data.agents || {}, roles = data.roles || {};
  const enabled = Object.keys(agents).filter(k => agents[k]?.enabled !== false);
  const field = path => S.config.models.fields.find(f => f.path.join('.') === path);
  const save = (path, v) => saveField('models', path.split('.'), v, sub);
  const agentSel = (role) => h('select', { style: { maxWidth: '220px' }, onchange: e => save(`roles.${role}`, e.target.value) },
    Object.keys(agents).map(k => h('option', { value: k, selected: roles[role] === k }, k + (enabled.includes(k) ? '' : ' (off)'))));
  const warnings = [];
  for (const role of ['judge', 'qa', 'librarian']) if (roles[role] && !enabled.includes(roles[role])) warnings.push(`${role} “${roles[role]}” is off: the conductor will use another enabled agent.`);
  if (enabled.length < 2) warnings.push('With fewer than 2 enabled models there is no debate and QA checks its own work.');
  if (roles.qa && roles.qa === roles.judge) warnings.push('QA is the same model as the judge; when it also builds, the conductor swaps to qa_fallback.');
  const roleRow = (label, ctl, hint) => h('div', { class: 'cfield' }, h('div', { class: 'k' }, label), h('div', null, ctl, hint ? h('div', { class: 'hint' }, hint) : null));
  return h('div', null,
    h('div', { class: 'panel' }, h('h2', null, 'Agents'),
      h('p', { class: 'small muted', style: { marginTop: 0 } }, 'The CLIs herdr starts for each role. Agents need a mode that runs shell commands without asking (auto); acceptEdits is not enough. Add or remove agents in Raw YAML.'),
      h('div', { class: 'grid2' }, Object.entries(agents).map(([k, a]) => {
        const ck = checks.agents[k] || {};
        const argsF = field(`agents.${k}.args`), kindF = field(`agents.${k}.kind`);
        return h('div', { class: 'callout', style: { background: 'var(--panel)' } },
          h('div', { class: 'row' }, h('b', { style: { fontSize: '15px' } }, k), h('span', { class: 'spacer' }),
            h('label', { class: 'switch', title: 'enabled' }, h('input', { type: 'checkbox', checked: a?.enabled !== false, onchange: e => save(`agents.${k}.enabled`, e.target.checked) }), h('span'))),
          h('div', { class: `small ${ck.found ? 'ok-dot' : 'bad-dot'}`, style: { margin: '4px 0 8px' } }, `${ck.command}: ${ck.found ? 'found on PATH' : 'not found on PATH'}`),
          h('label', { class: 'field small' }, 'herdr kind', kindF ? h('input', { type: 'text', value: a.kind, onchange: e => save(`agents.${k}.kind`, e.target.value) }) : h('code', null, a?.kind)),
          h('label', { class: 'field small', style: { marginTop: '6px' } }, 'args (passed after --)',
            argsF ? h('input', { type: 'text', class: 'mono', value: JSON.stringify(a.args || []), onchange: e => {
              let v; try { v = JSON.parse(e.target.value); } catch { toast('args must be a JSON list, e.g. ["--mode", "auto"]', 'warn'); return; }
              if (!Array.isArray(v)) { toast('args must be a list', 'warn'); return; }
              save(`agents.${k}.args`, v.map(String));
            } }) : h('code', null, JSON.stringify(a?.args || []))),
          a?.strengths ? h('div', { style: { marginTop: '6px' } }, a.strengths.map(s => h('span', { class: 'chip' }, s))) : null);
      }))),
    h('div', { class: 'panel' }, h('h2', null, 'Roles'),
      warnings.map(w => h('div', { class: 'callout amber', style: { marginBottom: '8px' } }, w)),
      roleRow('council', h('div', { class: 'row' }, Object.keys(agents).map(k => h('label', { class: 'check' },
        h('input', { type: 'checkbox', checked: (roles.council || []).includes(k), onchange: e => {
          const cur = new Set(roles.council || []); e.target.checked ? cur.add(k) : cur.delete(k);
          save('roles.council', Object.keys(agents).filter(x => cur.has(x)));
        } }), k + (enabled.includes(k) ? '' : ' (off)')))), 'Everyone here proposes a plan, then critiques the others (disabled agents are skipped).'),
      roleRow('council_rounds', h('select', { style: { maxWidth: '220px' }, onchange: e => save('roles.council_rounds', +e.target.value) },
        h('option', { value: 1, selected: roles.council_rounds === 1 }, '1: propose only'), h('option', { value: 2, selected: roles.council_rounds !== 1 }, '2: propose + critique'))),
      roleRow('judge', agentSel('judge'), 'Writes the final plan and picks the builder.'),
      roleRow('qa', agentSel('qa'), 'Reviews each build; must differ from the builder.'),
      roleRow('qa_fallback', agentSel('qa_fallback'), 'Used when the QA model is also the builder.'),
      roleRow('librarian', agentSel('librarian'), 'Turns each job into knowledge/*.md learnings.'),
      roleRow('max_build_iterations', h('input', { type: 'number', min: 1, max: 10, value: roles.max_build_iterations ?? 3, style: { maxWidth: '120px' }, onchange: e => save('roles.max_build_iterations', +e.target.value) }), 'QA verdicts per build (and per review round).'),
      roleRow('human_review', h('label', { class: 'switch' }, h('input', { type: 'checkbox', checked: roles.human_review !== false, onchange: e => save('roles.human_review', e.target.checked) }), h('span')), 'Pause after QA so you approve or send the design back. A request can override it.'),
      roleRow('prompt timeout', h('div', { class: 'row' }, h('input', { type: 'number', min: 1, value: Math.round((roles.prompt_timeout_ms ?? 1800000) / 60000), style: { maxWidth: '120px' },
        onchange: e => save('roles.prompt_timeout_ms', Math.round(+e.target.value * 60000)) }), 'minutes'), 'Longest an agent may work on one task.')),
    (() => { const rest = cfgFields('models', [], sub, ['agents', 'roles', 'gen3d']); return rest.length ? h('div', { class: 'panel' }, h('h2', null, 'Other model settings'), rest) : null; })());
}

function cfgPrinter(sub) {
  const ck = S.config.checks.slicer;
  const mats = S.config.printer.data.materials || {};
  return h('div', null,
    h('div', { class: 'panel' }, h('h2', null, 'Printer'),
      h('div', { class: `small ${ck.found ? 'ok-dot' : 'bad-dot'}`, style: { marginBottom: '6px' } }, `Bambu Studio: ${ck.found ? 'found' : 'not found'} at ${ck.path || '(not set)'}`),
      cfgFields('printer', ['printer'], sub)),
    h('div', { class: 'panel' }, h('h2', null, 'Multicolour'), cfgFields('printer', ['multicolor'], sub)),
    h('div', { class: 'panel' }, h('h2', null, 'Defaults'), cfgFields('printer', ['defaults'], sub)),
    h('div', { class: 'panel' }, h('h2', null, 'Materials'), h('p', { class: 'small muted', style: { marginTop: 0 } }, 'Edit or add materials in Raw YAML (printer).'),
      h('table', { class: 't' }, h('tr', null, h('th', null, 'Material'), h('th', null, 'Nozzle °C'), h('th', null, 'Bed °C'), h('th', null, 'Chamber'), h('th', null, 'Fan %'), h('th', null, 'Note')),
        Object.entries(mats).map(([k, m]) => h('tr', null, h('td', null, h('b', null, k)), h('td', null, m.nozzle_c), h('td', null, m.bed_c), h('td', null, m.chamber), h('td', null, m.fan), h('td', null, m.note || ''))))));
}

function cfgFilaments(sub) {
  const data = S.config.filaments.data;
  const slots = structuredClone(data.slots || []), shelf = structuredClone(data.shelf || []);
  const max = S.config.printer.data.multicolor?.max_colors;
  const mats = Object.keys(S.config.printer.data.materials || {});
  const dl = h('datalist', { id: 'matlist' }, mats.map(m => h('option', { value: m })));
  const colorCell = s => {
    const txt = h('input', { type: 'text', value: s.hex, class: 'mono', style: { width: '100px' }, oninput: e => { s.hex = e.target.value; if (/^#[0-9a-f]{6}$/i.test(s.hex)) pick.value = s.hex; } });
    const pick = h('input', { type: 'color', value: /^#[0-9a-f]{6}$/i.test(s.hex) ? s.hex : '#ffffff', oninput: e => { s.hex = e.target.value.toUpperCase(); txt.value = s.hex; } });
    return h('td', null, h('div', { class: 'row', style: { flexWrap: 'nowrap' } }, pick, txt));
  };
  const inp = (s, k, w) => h('td', null, h('input', { type: 'text', value: s[k] ?? '', list: k === 'material' ? 'matlist' : null, style: { width: w }, oninput: e => { s[k] = e.target.value; } }));
  const slotTable = h('div');
  const shelfTable = h('div');
  function draw() {
    slotTable.fill(h('table', { class: 't slots' }, h('tr', null, ['Slot', 'Where', 'Material', 'Name', 'Colour', ''].map(t => h('th', null, t))),
      slots.map((s, i) => h('tr', null,
        h('td', null, h('input', { type: 'number', value: s.slot ?? i + 1, style: { width: '60px' }, oninput: e => { s.slot = +e.target.value; } })),
        inp(s, 'where', '110px'), inp(s, 'material', '90px'), inp(s, 'name', '230px'), colorCell(s),
        h('td', null, h('button', { class: 'small ghost', onclick: () => { slots.splice(i, 1); draw(); } }, '✕'))))));
    shelfTable.fill(h('table', { class: 't slots' }, h('tr', null, ['Material', 'Name', 'Colour', ''].map(t => h('th', null, t))),
      shelf.map((s, i) => h('tr', null, inp(s, 'material', '90px'), inp(s, 'name', '260px'), colorCell(s),
        h('td', null, h('button', { class: 'small ghost', onclick: () => { shelf.splice(i, 1); draw(); } }, '✕'))))));
  }
  draw();
  return h('div', null, dl,
    h('div', { class: 'panel' }, h('h2', null, 'Loaded now'),
      h('p', { class: 'small muted', style: { marginTop: 0 } }, `What is physically in the AMS / external spool. Palette mode snaps model colours to these. The printer can switch between ${max ?? '?'} colours (printer → multicolor.max_colors).`),
      slotTable, h('button', { class: 'small', style: { marginTop: '8px' }, onclick: () => { slots.push({ slot: slots.length + 1, where: '', material: 'PLA', name: '', hex: '#FFFFFF' }); draw(); } }, '+ Add slot')),
    h('div', { class: 'panel' }, h('h2', null, 'On the shelf'), h('p', { class: 'small muted', style: { marginTop: 0 } }, 'Colours you own but have not loaded; k-means mode may suggest swapping one in.'),
      shelfTable, h('button', { class: 'small', style: { marginTop: '8px' }, onclick: () => { shelf.push({ material: 'PLA', name: '', hex: '#FFFFFF' }); draw(); } }, '+ Add colour')),
    h('div', { class: 'row', style: { marginTop: '12px' } }, h('span', { class: 'spacer' }),
      h('button', { onclick: () => reloadConfig(sub) }, 'Discard changes'),
      h('button', { class: 'primary', onclick: async e => {
        if (max && slots.length > max) toast(`${slots.length} slots but max_colors is ${max}`, 'warn');
        await act(e.target, () => post('/api/config/filaments/slots', { slots, shelf }), 'Filaments saved');
        reloadConfig(sub);
      } }, 'Save filaments')));
}

function cfgGen3d(sub) {
  const env = S.config.checks.env;
  return h('div', null,
    h('div', { class: 'panel' }, h('h2', null, 'API keys'), h('p', { class: 'small muted', style: { marginTop: 0 } }, 'Keys are read from environment variables and never shown here. Set one with setx NAME value, then restart herdr and this web UI.'),
      Object.entries(env).map(([k, v]) => h('div', { class: v ? 'ok-dot' : 'bad-dot' }, h('code', null, k), v ? ' is set' : ' is not set'))),
    h('div', { class: 'panel' }, h('h2', null, '3D generation backends'), cfgFields('models', ['gen3d'], sub)));
}

async function cfgRunLoad(el) {
  const s = await api('/api/settings');
  const url = h('input', { type: 'url', value: s.notify_url, placeholder: 'https://ntfy.sh/<private-topic>' });
  const slice = h('input', { type: 'checkbox', checked: s.slice });
  const shell = h('select', { style: { maxWidth: '220px' } }, [['', 'Automatic'], ['powershell', 'PowerShell'], ['cmd', 'cmd'], ['posix', 'POSIX sh']].map(([v, l]) => h('option', { value: v, selected: s.pane_shell === v }, l)));
  el.fill(h('div', { class: 'panel' }, h('h2', null, 'Run settings'),
    h('p', { class: 'small muted', style: { marginTop: 0 } }, 'Environment for jobs started from this web UI (stored in results/web/settings.json, not in git).'),
    h('div', { class: 'cfield' }, h('div', { class: 'k' }, 'PF_NOTIFY_URL'), h('div', null, url, h('div', { class: 'hint' }, 'Job events (questions, review, done, blocked agents) are POSTed here, e.g. an ntfy.sh topic for phone alerts.'))),
    h('div', { class: 'cfield' }, h('div', { class: 'k' }, 'PF_SLICE'), h('div', null, h('label', { class: 'switch' }, slice, h('span')), h('div', { class: 'hint' }, 'Slice with the Bambu Studio CLI in the finalize phase.'))),
    h('div', { class: 'cfield' }, h('div', { class: 'k' }, 'PF_PANE_SHELL'), h('div', null, shell, h('div', { class: 'hint' }, 'Shell inside new herdr panes (default: PowerShell on Windows).'))),
    h('div', { class: 'row', style: { marginTop: '10px' } }, h('span', { class: 'spacer' }),
      h('button', { class: 'primary', onclick: e => act(e.target, () => post('/api/settings', { notify_url: url.value, slice: slice.checked, pane_shell: shell.value }), 'Run settings saved') }, 'Save'))));
}
function cfgRun() { const el = h('div', null, h('div', { class: 'loading' }, 'Loading…')); cfgRunLoad(el); return el; }

function cfgRaw(sub) {
  const file = S.rawFile || 'models';
  const ta = h('textarea', { class: 'code', spellcheck: false, value: S.config[file].yaml });
  ta.addEventListener('keydown', e => { if (e.key === 'Tab') { e.preventDefault(); const p = ta.selectionStart; ta.setRangeText('  ', p, ta.selectionEnd, 'end'); } });
  return h('div', { class: 'panel' },
    h('div', { class: 'row', style: { marginBottom: '8px' } },
      h('div', { class: 'subnav', style: { margin: 0 } }, ['models', 'printer', 'filaments'].map(n => h('a', { href: '#', class: n === file ? 'active' : '', onclick: e => { e.preventDefault(); S.rawFile = n; renderConfig(sub); } }, `${n}.md`))),
      h('span', { class: 'spacer' }), h('span', { class: 'small muted' }, `Only the \`\`\`yaml block of ${S.config[file].file}; the prose around it is kept.`)),
    S.config[file].blocks > 1 ? h('div', { class: 'callout amber' }, 'This file has more than one yaml block; only the first is edited here.') : null,
    ta,
    h('div', { class: 'row', style: { marginTop: '8px' } }, h('span', { class: 'spacer' }),
      h('button', { onclick: () => { ta.value = S.config[file].yaml; } }, 'Revert'),
      h('button', { class: 'primary', onclick: async e => { await act(e.target, () => post(`/api/config/${file}/yaml`, { yaml: ta.value }), `${file}.md saved`); reloadConfig(sub); } }, 'Validate and save')));
}

// ------------------------------------------------------------------ knowledge
async function viewKnowledge(area, ...rest) {
  const r = await api('/api/knowledge');
  const sel = area ? `${area}/${location.hash.split('/').slice(3).map(decodeURIComponent).join('/')}` : 'knowledge/LEARNINGS.md';
  const view = h('div', { class: 'panel' }, h('div', { class: 'loading' }, 'Loading…'));
  const groups = { knowledge: 'Knowledge (librarian)', skills: 'Skills', config: 'Config (full files)' };
  main().fill(h('div', { class: 'kn' },
    h('div', { class: 'panel list' }, Object.entries(groups).map(([g, label]) => [h('div', { class: 'small muted', style: { margin: '6px 0 2px', fontWeight: 600 } }, label),
      r.files.filter(f => f.area === g).map(f => h('a', { href: `#/knowledge/${f.area}/${f.path}`, class: `${f.area}/${f.path}` === sel ? 'sel' : '' }, f.path.replace('/SKILL.md', '')))])),
    view));
  const [a, ...p] = sel.split('/');
  const rel = p.join('/');
  const t = await (await fetch(`/api/raw/${a}/${rel.split('/').map(encodeURIComponent).join('/')}`)).text();
  view.fill(h('div', { class: 'row', style: { marginBottom: '8px' } }, h('b', { class: 'mono' }, sel), h('span', { class: 'spacer' }),
    a === 'knowledge' ? h('span', { class: 'small muted' }, 'Written by the librarian after each job; read-only here.') : null),
    rel.endsWith('.csv') ? csvTable(t) : mdEl(t, {}));
}

// ------------------------------------------------------------------ system
const TASK_INFO = [
  ['selftest-tools', 'Self-test (tools)', 'Python pipeline only: meshes, colours, 3MF, preview, params. No AI, no herdr.'],
  ['dryrun', 'Dry run', 'A whole job with a fake herdr: council → QA → review rounds → approve. No tokens. Must end with QA PASS.'],
  ['selftest', 'Self-test (herdr + agents)', 'Real herdr: every enabled agent must write a file and run a python command. Uses a few tokens.'],
  ['setup', 'Setup', 'Link or copy skills for Claude Code and create the folders. Run once.'],
  ['agents', 'List agents', 'Which models are on, and who does what.'],
  ['watch', 'Inbox watcher', 'Keeps running: turns folders dropped into inbox/ into jobs. Stop it from the list below.'],
];
async function viewSystem() {
  if (!S.config) S.config = await api('/api/config').catch(() => null);
  const herdrBox = h('div');
  const ck = S.config?.checks;
  main().fill(h('div', { style: { maxWidth: '1200px', margin: '0 auto' } },
    h('h1', null, 'System'),
    h('div', { class: 'two' },
      h('div', { class: 'panel' }, h('div', { class: 'row' }, h('h2', { style: { margin: 0 } }, 'herdr'), h('span', { class: 'spacer' }),
        h('button', { class: 'small', onclick: async e => { await act(e.target, async () => drawHerdr(await api('/api/herdr?refresh=1'))); pollOverview(); } }, 'Check again')), herdrBox),
      h('div', { class: 'panel' }, h('h2', null, 'Tools found'), ck ? h('div', { class: 'col', style: { gap: '4px' } },
        h('div', { class: ck.herdr ? 'ok-dot' : 'bad-dot' }, 'herdr CLI'),
        Object.entries(ck.agents).map(([k, a]) => h('div', { class: a.found ? 'ok-dot' : 'bad-dot' }, `${k}: ${a.command}`)),
        h('div', { class: ck.slicer.found ? 'ok-dot' : 'bad-dot' }, 'Bambu Studio'),
        Object.entries(ck.env).map(([k, v]) => h('div', { class: v ? 'ok-dot' : 'bad-dot' }, `${k} ${v ? 'set' : 'not set'}`))) : null)),
    h('div', { class: 'panel' }, h('h2', null, 'Commands'), h('div', { class: 'grid2' }, TASK_INFO.map(([k, label, hint]) => h('div', { class: 'callout', style: { background: 'var(--panel)' } },
      h('div', { class: 'row' }, h('b', null, label), h('span', { class: 'spacer' }),
        h('button', { class: 'small primary', onclick: async e => { const r = await act(e.target, () => post('/api/tasks', { cmd: k })); S.task = r.id; pollOverview(); } }, 'Run')),
      h('div', { class: 'small muted', style: { marginTop: '4px' } }, hint))))),
    h('div', { class: 'panel' }, h('h2', null, 'Command runs'), h('div', { class: 'two' }, h('div', { id: 'tasks' }), h('div', null, h('div', { id: 'taskhead', class: 'row', style: { marginBottom: '6px' } }), h('div', { class: 'log', id: 'tasklog', style: { height: '420px' } }))))));
  function drawHerdr(st) {
    herdrBox.fill(
      st.mock ? h('div', { class: 'callout amber' }, 'MOCK mode (pf web --mock): jobs use tests/mock_herdr.py. Fake agents, no tokens, demo outputs.') : null,
      h('div', { class: st.ok ? 'ok-dot' : 'bad-dot', style: { marginTop: '8px' } }, st.ok ? 'reachable' : 'not reachable'),
      h('div', { class: 'small muted', style: { marginTop: '4px' } }, st.how), st.hint ? h('div', { class: 'callout red', style: { marginTop: '8px' } }, st.hint) : null);
  }
  drawHerdr(S.overview?.herdr || await api('/api/herdr'));
  S.taskPos = 0; S.shownTask = null;
  renderTasks();
  every('tasklog', 1500, pollTaskLog);
}
function renderTasks() {
  const el = $('#tasks');
  if (!el || !S.overview) return;
  const tasks = S.overview.tasks;
  if (!S.task && tasks.length) S.task = tasks[0].id;
  el.fill(tasks.length ? h('div', { class: 'tl' }, tasks.map(t => h('div', { class: 'it', style: { cursor: 'pointer', outline: t.id === S.task ? '2px solid var(--accent)' : '' }, onclick: () => { S.task = t.id; renderTasks(); pollTaskLog(); } },
    badge(t.alive ? 'running' : t.exit === 0 ? 'done' : t.exit == null ? '' : 'failed', t.alive ? 'running' : t.exit == null ? 'log' : `exit ${t.exit}`),
    h('div', { class: 'grow' }, t.label, h('div', { class: 'small muted' }, `${new Date(t.started * 1000).toLocaleString()}`)),
    t.alive ? h('button', { class: 'small danger', onclick: async e => { e.stopPropagation(); await act(e.target, () => post(`/api/tasks/${t.id}/stop`), 'Stopped'); pollOverview(); } }, 'Stop') : null)))
    : h('div', { class: 'empty' }, 'Nothing run yet.'));
}
async function pollTaskLog() {
  const pre = $('#tasklog');
  if (!pre || !S.task) return;
  if (S.shownTask !== S.task) { S.shownTask = S.task; S.taskPos = 0; pre.fill(); $('#taskhead').fill(h('b', { class: 'mono' }, S.task)); }
  const r = await api(`/api/tasks/${S.task}/log?pos=${S.taskPos}`).catch(() => null);
  if (!r || S.shownTask !== S.task) return;
  S.taskPos = r.pos;
  if (r.text) {
    const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 60;
    pre.append(stripAnsi(r.text));
    if (atBottom) pre.scrollTop = pre.scrollHeight;
  }
}

// ------------------------------------------------------------------ start
setupAlertsButton();
every('overview', 3000, pollOverview);
pollOverview().then(render);
