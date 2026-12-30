// PostKaro page: Post (videos and the clip editor), Queue, Posted, Accounts. Plain JavaScript, no build step.
// icon(name, size, cls) comes from icons.js.
'use strict';

const KEY = document.querySelector('meta[name=pk-key]').content;
const PLATS = ['youtube', 'instagram', 'facebook'];
const NAMES = {youtube: 'YouTube', instagram: 'Instagram', facebook: 'Facebook'};
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
let S = null;            // /api/state
let timer = null;        // the current page's refresh timer

// ---------------------------------------------------------------- helpers

function esc(t) {
  return String(t ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}
async function api(path, method = 'GET', body) {
  const r = await fetch('/api' + path, {method, headers: {'X-PostKaro': KEY, 'Content-Type': 'application/json'},
                                        body: body === undefined ? undefined : JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `${r.status} ${r.statusText}`);
  return j;
}
function debounce(fn, ms) {
  let h;
  return (...a) => { clearTimeout(h); h = setTimeout(() => fn(...a), ms); };
}
function acc(platform) {
  return (S?.accounts || []).find(a => a.platform === platform && a.active);
}
function accountsOf(platform) {
  return (S?.accounts || []).filter(a => a.platform === platform);
}
function accName(platform, id) {           // an account's name, or a plain note when it is gone
  return accountsOf(platform).find(a => a.account_id === id)?.name || 'an account no longer connected';
}
function postAcc(p) {                       // the account a post goes to: its own pick, else the default
  return p.account ? accountsOf(p.platform).find(a => a.account_id === p.account) : acc(p.platform);
}
function accountLine(p, draft) {
  const list = accountsOf(p.platform), a = postAcc(p);
  if (!list.length) return `Not connected. <a class="link" href="#/accounts">Connect</a>`;
  if (p.account && !a) return `<span class="to-gone">The account picked for it is no longer connected.</span>`;
  if (list.length < 2 || !draft) return `<b>${esc(a ? a.name : '')}</b>`;
  const pick = a ? a.account_id : '';
  return `<label class="to-pick">
    <select class="select select-sm" data-f="account" aria-label="${NAMES[p.platform]} account for this post">
      ${list.map(x => `<option value="${esc(x.account_id)}" ${x.account_id === pick ? 'selected' : ''}>${esc(x.name)}${
        x.status === 'broken' ? ' (login failed)' : ''}</option>`).join('')}
    </select></label>`;
}
function pf(platform, size = 15) {
  return `<span class="pf ${platform}">${icon(platform, size)}${NAMES[platform]}</span>`;
}
function fmtDur(s) {
  s = Math.round(s || 0);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
function addDays(day, n) {
  const x = new Date(day + 'T12:00:00Z');
  x.setUTCDate(x.getUTCDate() + n);
  return x.toISOString().slice(0, 10);
}
function dayLabel(local) {                // 'YYYY-MM-DDTHH:MM' (user's time zone) -> Today / Tomorrow / Wed 12 Nov
  const d = local.slice(0, 10), today = (S?.now || '').slice(0, 10);
  if (d === today) return 'Today';
  if (d === addDays(today, 1)) return 'Tomorrow';
  if (d === addDays(today, -1)) return 'Yesterday';
  return new Date(d + 'T12:00:00').toLocaleDateString(undefined, {weekday: 'short', day: 'numeric', month: 'short'});
}
function whenText(local) {
  return local ? `${dayLabel(local)} ${local.slice(11, 16)}` : 'Now';
}
function fromNow(local) {                 // a rough "goes live in …", on this time zone's clock (S.now)
  const mins = (Date.parse(local.slice(0, 16) + ':00Z') - Date.parse((S?.now || '').slice(0, 16) + ':00Z')) / 60000;
  if (!isFinite(mins)) return {text: '', late: false};
  if (mins < 0) return {text: 'This time has passed. Pick a later one, or clear it to post at once.', late: true};
  if (mins < 60) return {text: 'Goes live in under 1 hour', late: false};
  const h = Math.round(mins / 60);
  if (h < 48) return {text: `Goes live in about ${h} hour${h === 1 ? '' : 's'}`, late: false};
  return {text: `Goes live in about ${Math.round(mins / 1440)} days`, late: false};
}
function whenHint(state, when) {
  if (['live', 'cancelled', 'failed'].includes(state)) return {text: '', late: false};
  if (!when) return {text: state === 'draft' ? 'No time: goes live as soon as you press Schedule' : '', late: false};
  const h = fromNow(when);
  return {...h, off: !h.late && offHours(when)};
}
// a hint's inside: the text, then the posting-hours warning when the time is outside them (0.19.1)
const hintInner = h => esc(h.text) + (h.off ? offHoursHTML() : '');
function dayLabelUtc(iso) {               // a UTC timestamp -> Today / Wed 12 Nov (this computer's clock)
  const d = new Date(iso);
  return dayLabel(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T00:00`);
}
function ago(iso) {
  if (!iso) return 'never';
  const m = Math.round((Date.now() - Date.parse(iso)) / 60000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m} min ago`;
  if (m < 60 * 24) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} days ago`;
}
function initials(name) {
  const w = String(name || '?').replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/);
  return ((w[0] || '?')[0] + (w.length > 1 ? w[1][0] : '')).toUpperCase();
}
function thumb(src) {
  // no still frame (the clip's file is gone): the same empty box as a video without clips, not a hole
  return `<img class="thumb" src="${esc(src)}" alt="" loading="lazy" onerror="this.replaceWith(Object.assign(document.createElement('span'), {className: 'thumb'}))">`;
}
function tagCount(text) {
  return (String(text || '').match(/(^|[^\w#])#[^\s#.,!?;:()\[\]{}"'।]+/g) || []).length;
}

// toasts
function toast(text, kind = 'info', ms) {
  const box = $('#toasts');
  const t = document.createElement('div');
  t.className = `toast ${kind}`;
  t.innerHTML = `${icon({ok: 'circle-check', bad: 'circle-alert'}[kind] || 'info', 16)}<div class="grow"></div>
                 <button aria-label="Dismiss">${icon('x', 14)}</button>`;
  $('.grow', t).textContent = text;
  $('button', t).onclick = () => t.remove();
  box.append(t);
  while (box.children.length > 3) box.firstElementChild.remove();
  setTimeout(() => t.remove(), ms || (kind === 'bad' ? 9000 : 4500));
}

// a button shows a spinner while its work runs
async function busy(btn, fn) {
  if (!btn) return fn();
  const html = btn.innerHTML;
  btn.classList.add('is-loading');
  btn.disabled = true;
  btn.innerHTML = icon('loader-circle', 15) + `<span>${esc(btn.textContent.trim())}</span>`;
  try { return await fn(); } finally {
    if (btn.isConnected) { btn.innerHTML = html; btn.disabled = false; btn.classList.remove('is-loading'); }
  }
}

// ---------------------------------------------------------------- pages (0.16)
// A long list shows one page at a time: 20, 50 or 100 rows, picked per list (Posted, Queue, the videos, one video's
// clips, Studio) and kept in this browser. The page bar shows only when a list is longer than the smallest page.
const PAGE_SIZES = [20, 50, 100];
const fmtCount = v => v.toLocaleString('en-IN');
const pageAt = {};                                   // list -> the page it is on (while PostKaro is open)
const pagerDraw = {};                                // list -> {draw, top: holds its first row, scroll: shown first}
function pageSize(kind) {
  let n = 0;
  try { n = Number(localStorage.getItem('pk-page-size-' + kind)); } catch { /* storage off: the default */ }
  return PAGE_SIZES.includes(n) ? n : PAGE_SIZES[0];
}
function pageNow(list, kind, total) {               // -> {page, pages, size, from, to}; a page past the end moves back
  const size = pageSize(kind), pages = Math.max(1, Math.ceil(total / size));
  const page = pageAt[list] = Math.min(Math.max(1, pageAt[list] || 1), pages);
  return {page, pages, size, from: (page - 1) * size, to: Math.min(total, page * size)};
}
function pageItems(list, kind, items) {
  const g = pageNow(list, kind, items.length);
  return items.slice(g.from, g.to);
}
function pagerHTML(list, kind, total, what, range) {
  if (total <= PAGE_SIZES[0]) return '';
  const g = pageNow(list, kind, total);
  return `<nav class="pager" data-pager="${esc(list)}" data-kind="${esc(kind)}" aria-label="Pages of ${esc(what.toLowerCase())}">
    <p class="pager-count">${esc(what)} <b class="num">${range ? range(g) : `${g.from + 1}–${g.to}`}</b> of <b class="num">${fmtCount(total)}</b></p>
    <label class="pager-size"><span>Per page</span><select class="select select-sm" data-pg="size">${PAGE_SIZES.map(n =>
      `<option value="${n}" ${n === g.size ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
    <div class="pager-nav">
      <button type="button" class="btn btn-sm" data-pg="prev" ${g.page === 1 ? 'disabled' : ''}>${icon('chevron-left', 15)}Previous</button>
      <label class="pager-at"><span>Page</span><select class="select select-sm num" data-pg="page">${Array.from({length: g.pages}, (_, i) =>
        `<option value="${i + 1}" ${i + 1 === g.page ? 'selected' : ''}>${i + 1}</option>`).join('')}</select><span>of <span class="num">${g.pages}</span></span></label>
      <button type="button" class="btn btn-sm" data-pg="next" ${g.page === g.pages ? 'disabled' : ''}>Next${icon('chevron-right', 15)}</button>
    </div></nav>`;
}
async function turnPage(ctrl) {
  const nav = ctrl.closest('.pager'), list = nav.dataset.pager, kind = nav.dataset.kind, how = ctrl.dataset.pg;
  const keys = ctrl.matches(':focus-visible');           // used from the keyboard: focus follows to the new page
  const now = pageAt[list] || 1;
  if (how === 'size') {                                  // the first row on view stays on view
    const from = (now - 1) * pageSize(kind), size = Number(ctrl.value);
    try { localStorage.setItem('pk-page-size-' + kind, size); } catch { /* kept until the page is closed */ }
    pageAt[list] = Math.floor(from / size) + 1;
  } else pageAt[list] = how === 'page' ? Number(ctrl.value) : now + (how === 'next' ? 1 : -1);
  const d = pagerDraw[list];
  if (!d) return;
  await d.draw();
  const top = $(d.top), at = $(d.scroll || d.top);
  if (!top || !at) return;
  const head = $('.sticky-head'), stuck = head && getComputedStyle(head).position === 'sticky';
  const y = at.getBoundingClientRect().top + scrollY - $('.topbar').offsetHeight - (stuck ? head.offsetHeight : 0) - (d.scroll ? 0 : 16);
  if (y < scrollY) scrollTo(0, Math.max(0, y));          // the new page from its first row
  if (keys) $('a[href], button:not([disabled]), input:not([disabled]), select, textarea, video[controls]', top)?.focus({preventScroll: true});
}
$('#main').addEventListener('click', e => { const b = e.target.closest('.pager button[data-pg]'); if (b) turnPage(b); });
$('#main').addEventListener('change', e => { const s = e.target.closest('.pager select[data-pg]'); if (s) turnPage(s); });

// dialogs (native <dialog>: focus stays inside, Esc closes)
function dialog(html, onOk) {
  return new Promise(resolve => {
    const d = $('#modal');
    d.innerHTML = `<form>${html}</form>`;
    const form = $('form', d);
    let result = null;
    form.onsubmit = e => { e.preventDefault(); result = onOk(form); d.close(); };
    $$('[data-cancel]', d).forEach(b => b.onclick = () => d.close());
    d.onclose = () => resolve(result);
    d.showModal();
    fitSched(d);
    ($('[autofocus]', d) || $('[data-cancel]', d))?.focus();
  });
}
// 0.14: Schedule's window has one scroll bar at most: the list of posts scrolls on its own while the rest fits the
// screen; when it doesn't (a short screen, many warnings), the whole window scrolls instead and the list doesn't
function fitSched(d) {
  const b = $('.sched-confirm', d);
  if (!b) return;
  b.classList.remove('sched-tall');
  if (b.scrollHeight > b.clientHeight + 1) b.classList.add('sched-tall');
}
addEventListener('resize', () => { const d = $('#modal'); if (d?.open) fitSched(d); });
function confirmDialog({title, body, ok = 'Confirm', danger = false}) {
  return dialog(`<div class="modal-body"><h2 id="modal-title">${esc(title)}</h2>${body ? `<p>${esc(body)}</p>` : ''}</div>
    <div class="modal-foot"><button type="button" class="btn" data-cancel>Cancel</button>
    <button type="submit" class="btn ${danger ? 'btn-dangerous' : 'btn-primary'}">${esc(ok)}</button></div>`, () => true)
    .then(r => r === true);
}
function timeDialog({title, body, value}) {
  const done = dialog(`<div class="modal-body"><h2 id="modal-title">${esc(title)}</h2>${body ? `<p>${esc(body)}</p>` : ''}
      <label class="field"><span class="field-label">Date and time (${esc(S.settings.timezone)})</span>
      <input class="input num" type="datetime-local" name="when" required value="${esc(value || '')}" autofocus
        aria-describedby="when-off"></label><p class="time-off" id="when-off" aria-live="polite"></p></div>
    <div class="modal-foot"><button type="button" class="btn" data-cancel>Cancel</button>
    <button type="submit" class="btn btn-primary">Schedule</button></div>`, form => form.when.value);
  const box = $('#modal input[name="when"]'), line = $('#when-off');      // 0.19.1: outside the posting hours?
  const show = () => { line.innerHTML = offHours(box.value) ? offHoursHTML() : ''; };
  box.addEventListener('input', show);
  show();
  return done;
}

// 0.18: a post kept back by its account's limit (YouTube's daily uploads, Meta's guard): it waits, it hasn't failed
const WAIT_TAG = 'Waiting: ';
const isWaiting = p => (p.error || '').startsWith(WAIT_TAG);

// a post's state as a badge
function stateBadge(p) {
  const t = p.when ? whenText(p.when) : 'now';
  const time = p.when ? p.when.slice(11, 16) : '';
  if (isWaiting(p) && ['scheduled', 'waiting'].includes(p.state)) {
    return `<span class="badge warn" title="It goes by itself once the limit lifts">${icon('clock', 14)}Waiting for a limit</span>`;
  }
  switch (p.state) {
    case 'draft': return '';
    case 'scheduled': return `<span class="badge info" title="${p.platform === 'instagram' && p.when ? 'Uploads up to a day before its time: ' : 'Goes out '}${esc(t)}">${icon('clock', 14)}Scheduled</span>`;
    case 'uploading': return `<span class="badge info">${icon('loader-circle', 14, 'spin')}Uploading${p.progress != null ? ' ' + Math.round(p.progress * 100) + '%' : ''}</span>`;
    case 'processing': return `<span class="badge info">${icon('loader-circle', 14, 'spin')}Processing</span>`;
    case 'waiting': return p.platform === 'instagram'
      ? `<span class="badge info" title="PostKaro publishes it at its time. Keep this computer on.">${icon('clock', 14)}Ready, publishes ${esc(time || 'now')}</span>`
      : `<span class="badge info" title="${NAMES[p.platform]} makes it live by itself">${icon('check', 14)}Uploaded, live ${esc(time ? 'at ' + time : 'soon')}</span>`;
    case 'publishing': return `<span class="badge info">${icon('loader-circle', 14, 'spin')}Publishing</span>`;
    case 'live': return `<span class="badge ok">${icon('circle-check', 14)}Live</span>`;
    case 'failed': return `<span class="badge bad">${icon('circle-x', 14)}Failed</span>`;
    case 'missed': return `<span class="badge warn" title="This computer was off at its time">${icon('triangle-alert', 14)}Missed</span>`;
    case 'cancelled': return `<span class="badge">Cancelled</span>`;
    case 'held': return `<span class="badge warn" title="Goes nowhere until you resume it, also with this computer off">${icon('pause', 14)}On hold</span>`;
    default: return `<span class="badge">${esc(p.state)}</span>`;
  }
}
const ACTIONS = {
  scheduled: ['cancel'], processing: ['cancel'], waiting: ['cancel'], failed: ['retry', 'draft'],
  missed: ['now', 'newtime', 'skip'], cancelled: ['draft'], held: ['cancel'],
};
const ACT_LABEL = {cancel: 'Cancel', retry: 'Retry', draft: 'Back to drafts', now: 'Post now', newtime: 'New time', skip: 'Skip'};
const ACT_ICON = {cancel: 'x', retry: 'rotate-ccw', draft: 'undo-2', now: 'send', newtime: 'calendar-clock', skip: 'chevron-right'};
function actionButtons(p) {
  const btns = (ACTIONS[p.state] || []).map(a =>
    `<button class="btn btn-sm ${a === 'cancel' ? 'btn-ghost' : ''}" data-act="${a}" data-id="${p.id}">${icon(ACT_ICON[a], 14)}${ACT_LABEL[a]}</button>`);
  if (p.state === 'live' && p.url) {
    btns.push(`<a class="btn btn-sm" href="${esc(p.url)}" target="_blank" rel="noopener">${icon('external-link', 14)}Open</a>`);
  }
  return btns.join('');
}
// ---- hold (0.15): stop scheduled posts from going out, and send them on later (hold.py)
const HOLDABLE = ['scheduled', 'processing', 'waiting', 'missed', 'uploading', 'publishing'];
const addMin = (local, m) => new Date(Date.parse(local + ':00Z') + m * 60000).toISOString().slice(0, 16);
const minutesBetween = (a, b) => (Date.parse(b + ':00Z') - Date.parse(a + ':00Z')) / 60000;

// Posting hours (0.19): the hours of the day PostKaro may put posts in (Accounts). The clock stops outside them,
// worked out on the page's local times ('YYYY-MM-DDTHH:MM' in the settings' time zone) with the server's rule
// (planner.advance): the start is inside, the end is not. null: off, every hour counts
function postingHours() {
  const h = S?.settings?.posting_hours;
  if (!h?.on) return null;
  const min = x => { const [a, b] = String(x || '').split(':').map(Number); return a * 60 + b; };
  const start = min(h.from), len = ((min(h.to) - start) % 1440 + 1440) % 1440;
  return Number.isFinite(len) && len ? {start, len, from: h.from, to: h.to} : null;
}
const unitMin = u => Number(u) === 1440 && postingHours() ? postingHours().len : Number(u);   // a day = one stretch
const localMin = local => Date.parse(local.slice(0, 16) + ':00Z') / 60000;
const minLocal = m => new Date(Math.floor(m + 1e-6) * 60000).toISOString().slice(0, 16);
function advMin(t, gap, h) {                           // minutes on the local clock, moved on by gap of posting time
  if (!h) return t + gap;
  for (let day = Math.floor(t / 1440) * 1440 - 1440; ; day += 1440) {
    const opens = day + h.start, closes = opens + h.len;
    if (closes <= t) continue;
    const at = Math.max(opens, t);
    if (gap < closes - at) return at + gap;
    gap -= closes - at;
  }
}
const advanceLocal = (local, gap, h = postingHours()) => minLocal(advMin(localMin(local), gap, h));
function betweenLocal(a, b, h = postingHours()) {      // minutes of posting time from a to b
  const ta = localMin(a), tb = localMin(b);
  if (!h) return tb - ta;
  let total = 0;
  for (let day = Math.floor(ta / 1440) * 1440 - 1440; tb > ta; day += 1440) {
    const opens = day + h.start, closes = opens + h.len;
    if (opens >= tb) break;
    if (closes > ta) total += Math.min(closes, tb) - Math.max(opens, ta);
  }
  return total;
}
// 0.19.1: a time picked by hand outside the posting hours keeps its time (the person chose it); the page only warns
function offHours(local, h = postingHours()) {
  if (!h || !local) return false;
  return ((localMin(local) % 1440 - h.start) % 1440 + 1440) % 1440 >= h.len;
}
const offHoursText = (h = postingHours()) => `Outside your posting hours (${h.from} to ${h.to}), but it goes at this time.`;
const offHoursHTML = (h = postingHours()) => `<span class="off-hours">${icon('triangle-alert', 14)}<span>${esc(offHoursText(h))}</span></span>`;
function heldBanner(held, all = false) {
  const n = held.length;
  return `<div class="notice warn held-banner" role="status">${icon('pause')}<span><b>${n} post${n === 1 ? '' : 's'} on hold</b>${
    all ? '' : ' from this video'}: nothing goes out until you resume ${n === 1 ? 'it' : 'them'}, also with this computer off.</span>
    <button type="button" class="btn btn-resume" id="resume">${icon('play', 15)}Resume…</button></div>`;
}
async function holdPosts(target, posts, btn, redraw) {
  const n = posts.length, s = n === 1 ? '' : 's', of = p => posts.filter(x => x.platform === p).length;
  const many = k => `${k} post${k === 1 ? '' : 's'}.`;
  const lines = [
    of('youtube') && ['youtube', `${many(of('youtube'))} If already uploaded, the video stays on YouTube as private, with its time taken off.`],
    of('facebook') && ['facebook', `${many(of('facebook'))} If already uploaded, the reel is taken off Facebook and uploaded again when you resume.`],
    of('instagram') && ['instagram', `${many(of('instagram'))} Nothing to undo: PostKaro just doesn't publish ${of('instagram') === 1 ? 'it' : 'them'}.`],
  ].filter(Boolean);
  const ok = await dialog(`<div class="modal-body hold-confirm"><h2 id="modal-title">Hold ${n} post${s}?</h2>
      <p>${n === 1 ? 'It stops' : 'They stop'} where ${n === 1 ? 'it is' : 'they are'} and ${n === 1 ? 'goes' : 'go'} nowhere until you resume ${
        n === 1 ? 'it' : 'them'}, even with this computer off. Posts already live stay live.</p>
      <ul class="hold-plats">${lines.map(([p, t]) => `<li>${pf(p)}<span>${esc(t)}</span></li>`).join('')}</ul></div>
    <div class="modal-foot"><button type="button" class="btn" data-cancel>Go back</button>
      <button type="submit" class="btn btn-primary">${icon('pause', 16)}Hold ${n} post${s}</button></div>`, () => true);
  if (!ok) return;
  try {
    const r = await busy(btn, () => api('/hold', 'POST', target));
    await loadState();
    if (r.failed.length) {
      toast(`${r.held} on hold. ${r.failed.length} could not be held and still go out: ` +
        r.failed.map(f => `#${f.clip} ${NAMES[f.platform]}: ${f.why}`).join(' | '), 'bad', 30000);
    } else {
      toast(`${r.held} post${r.held === 1 ? '' : 's'} on hold. Nothing goes out until you resume ${r.held === 1 ? 'it' : 'them'}: ` +
        'you can shut this computer down.', 'ok', 10000);
    }
  } catch (e) { toast(e.message, 'bad'); }
  redraw();
}
function failedBanner(failed) {                       // 0.18: a video's failed posts, sent again in one go
  const n = failed.length;
  return `<div class="notice failed-banner" role="status">${icon('circle-x')}<span><b>${n} post${n === 1 ? '' : 's'} failed</b>
    from this video. The reason is under each one.</span>
    <button type="button" class="btn" id="retry-failed">${icon('rotate-ccw', 15)}Retry ${n === 1 ? 'it' : 'them'}…</button></div>`;
}
const resumePosts = (target, posts, btn, redraw) => sendOn('resume', target, posts, btn, redraw);
const retryPosts = (target, posts, btn, redraw) => sendOn('retry', target, posts, btn, redraw);
async function sendOn(kind, target, held, btn, redraw) {
  // Resume (0.15, held posts) and Retry (0.18, failed posts): keep their times; move them (Resume) or one every N
  // (Retry: failed posts can be weeks apart, so their old gaps mean nothing); or back to drafts
  const retry = kind === 'retry', verb = retry ? 'Retry' : 'Resume';
  const n = held.length, s = n === 1 ? '' : 's';
  const times = held.map(p => p.when).filter(Boolean).sort(), first = times[0], last = times[times.length - 1];
  const late = held.filter(p => p.when && minutesBetween(S.now, p.when) < 2).length;
  const span = (a, b) => !a ? 'right away' : a === b ? `at <b>${esc(whenText(a))}</b>` : `from <b>${esc(whenText(a))}</b> to <b>${esc(whenText(b))}</b>`;
  const soon = new Date(Math.ceil((Date.parse(S.now + ':00Z') / 60000 + 10) / 15) * 15 * 60000).toISOString().slice(0, 16);
  const why = retry ? (() => {                          // what failed, per platform, before choosing
    const rows = PLATS.map(p => [p, held.filter(x => x.platform === p).length]).filter(([, k]) => k);
    return `<ul class="hold-plats">${rows.map(([p, k]) => `<li>${pf(p)}<span>${k} post${k === 1 ? '' : 's'}</span></li>`).join('')}</ul>
      <p class="muted">Each one is uploaded again from the start. One whose clip file is gone stays failed.</p>`;
  })() : '';
  const ph = postingHours(), nights = ph ? ` Nights skipped: only ${esc(ph.from)} to ${esc(ph.to)}.` : '';
  const pending = dialog(`<div class="modal-body resume-pick"><h2 id="modal-title">${verb} ${n} ${retry ? 'failed ' : ''}post${s}?</h2>
      ${why}
      <fieldset class="choices"><legend class="sr-only">How to send them on</legend>
        <label class="choice ${late ? 'off' : ''}"><input type="radio" name="mode" value="keep" ${late ? 'disabled' : 'checked'}>
          <span><b>Keep their times</b><small>${late ? `${late} of their times ${late === 1 ? 'has' : 'have'} passed.`
            : `${n === 1 ? 'It goes' : 'They go'} out ${span(first, last)}.`}</small></span></label>
        ${retry ? `<label class="choice"><input type="radio" name="mode" value="every" ${late ? 'checked' : ''}>
          <span><b>One every</b><small>In their order, this far apart, the first at the time below: <span id="rs-span"></span>.${nights}</small>
            <span class="rt-every"><input class="input num" type="number" name="n" min="1" max="999" step="1" value="30"
              aria-label="How long between two posts"><select class="select" name="unit" aria-label="Minutes, hours or days">${
              SPREAD_UNITS.map(([u, l]) => `<option value="${u}">${l}</option>`).join('')}</select></span>
            <input class="input num" type="datetime-local" name="start" value="${soon}" min="${esc(S.now)}" aria-label="When the first goes"></span></label>`
        : `<label class="choice"><input type="radio" name="mode" value="move" ${late ? 'checked' : ''}>
          <span><b>Move them</b><small>The first goes at this time, the rest keep their gaps: <span id="rs-span"></span>.${nights}</small>
            <input class="input num" type="datetime-local" name="start" value="${soon}" min="${esc(S.now)}" aria-label="When the first goes"></span></label>`}
        <label class="choice"><input type="radio" name="mode" value="drafts">
          <span><b>Back to drafts</b><small>Pick new times on the Post page (under When).${retry ? '' : ' A video waiting on YouTube is removed.'}</small></span></label>
      </fieldset></div>
    <div class="modal-foot"><button type="button" class="btn" data-cancel>Go back</button>
      <button type="submit" class="btn btn-primary">${icon(retry ? 'rotate-ccw' : 'play', 16)}${verb}</button></div>`,
    form => ({mode: form.mode.value, start: form.start.value, n: Number(form.n?.value), unit: Number(form.unit?.value)}));
  const startEl = $('#modal [name="start"]'), mid = retry ? 'every' : 'move';
  const preview = () => {                             // where the first and the last go (0.19: inside the posting hours)
    const st = startEl.value || S.now, h = postingHours(), t0 = advanceLocal(st, 0, h);
    if (retry) {                                      // 0.18: one every N, in their order
      const gap = Number($('#modal [name="n"]').value) * unitMin($('#modal [name="unit"]').value);
      $('#rs-span').innerHTML = gap > 0 ? span(t0, advanceLocal(st, gap * (n - 1), h)) : 'type how long between two posts';
    } else {
      $('#rs-span').innerHTML = first ? span(t0, advanceLocal(st, betweenLocal(first, last, h), h)) : span(t0, t0);
    }
  };
  $$('#modal [name="start"], #modal [name="n"], #modal [name="unit"]').forEach(el =>
    el.addEventListener('input', () => { $(`#modal [value="${mid}"]`).checked = true; preview(); }));
  preview();
  const pick = await pending;
  if (!pick) return;
  try {
    const every = pick.mode === 'every', days = pick.unit === 1440;     // 0.19: the server counts a day
    const r = await busy(btn, () => api(retry ? '/retry' : '/resume', 'POST', {...target, mode: pick.mode,
      start: pick.mode === mid ? pick.start : null, every: every && !days ? pick.n * pick.unit : null,
      every_days: every && days ? pick.n : null}));
    await loadState();
    const done = retry ? r.retried : r.resumed;
    const msg = pick.mode === 'drafts' ? `${done} back in drafts.` : `${done} post${done === 1 ? '' : 's'} back in the Queue.`;
    if (r.failed.length) {
      toast(`${msg} ${r.failed.length} could not be ${retry ? 'sent again and stay failed' : 'resumed and stay on hold'}: ` +
        r.failed.map(f => `#${f.clip} ${NAMES[f.platform]}: ${f.why}`).join(' | '), 'bad', 30000);
    } else toast(msg, 'ok');
  } catch (e) { toast(e.message, 'bad'); }
  redraw();
}

async function postAct(id, act, btn) {
  try {
    if (act === 'newtime') {
      const when = await timeDialog({title: 'Pick a new time', body: 'The post goes out at this time.', value: S.now});
      if (!when) return false;
      await busy(btn, () => api(`/post/${id}/time`, 'POST', {when}));
    } else {
      if (act === 'cancel' && !await confirmDialog({
        title: 'Cancel this post?', ok: 'Cancel post', danger: true,
        body: 'If it is already uploaded, PostKaro removes it from the platform. You can schedule it again later.'})) return false;
      await busy(btn, () => api(`/post/${id}/${act}`, 'POST', {}));
    }
    toast({cancel: 'Post cancelled.', retry: 'Trying again.', draft: 'Back in drafts.', now: 'Posting now.',
           newtime: 'Scheduled for the new time.', skip: 'Skipped.'}[act], 'ok');
    await loadState();
    return true;
  } catch (e) { toast(e.message, 'bad'); return false; }
}

// ---------------------------------------------------------------- shell

async function loadState() {
  S = await api('/state');
  $('#marks').innerHTML = PLATS.map(p => {
    const a = acc(p);
    const st = a ? a.status : 'off';
    const tip = a ? `${NAMES[p]}: ${a.name}${a.problem ? ' (' + a.problem + ')' : ''}` : `${NAMES[p]}: not connected`;
    return `<span class="mark ${st} ${p}" title="${esc(tip)}">${icon(p, 15)}</span>`;
  }).join('');
  const n = ['scheduled', 'uploading', 'processing', 'waiting', 'publishing', 'missed', 'held'].reduce((t, k) => t + (S.counts[k] || 0), 0);
  $('#qcount').textContent = n || '';
  $('#qcount').classList.toggle('warn', !!S.counts.missed);          // ochre on ink: some missed their time
  $('#qcount').setAttribute('aria-label', S.counts.missed ? `posts waiting, ${S.counts.missed} missed` : 'posts waiting');
}

const ROUTES = [
  [/^#?\/?$/, 'post', home], [/^#\/post\/(\d+)$/, 'post', batchPage], [/^#\/queue$/, 'queue', queuePage],
  [/^#\/posted$/, 'posted', postedPage], [/^#\/accounts$/, 'accounts', accountsPage],
  [/^#\/studio$/, 'studio', studioHome], [/^#\/studio\/(\d+)$/, 'studio', studioClip],
];
function showTab() {                                    // a very narrow window scrolls the tabs: keep this one in view
  const strip = $('.tabs'), cur = $('.tabs [aria-current]');
  if (cur && strip.scrollWidth > strip.clientWidth) cur.scrollIntoView({block: 'nearest', inline: 'nearest'});
}
document.fonts.ready.then(showTab);                     // the tabs only get their real width once the font is in
addEventListener('resize', debounce(showTab, 150));

async function route() {
  clearInterval(timer);
  const h = location.hash || '#/';
  for (const [re, nav, fn] of ROUTES) {
    const m = h.match(re);
    if (!m) continue;
    $$('[data-nav]').forEach(a => {
      if (a.dataset.nav === nav) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    showTab();
    try { await fn(...m.slice(1)); } catch (e) {
      // 0.18: not a dead end: the way back, and a second try
      const back = {post: ['#/', 'All videos'], queue: ['#/queue', 'Queue'], posted: ['#/posted', 'Posted'],
                    accounts: ['#/accounts', 'Accounts'], studio: ['#/studio', 'Studio']}[nav];
      const sub = h !== back[0] && !(nav === 'post' && h === '#/');
      $('#main').innerHTML = `${sub ? `<a class="back" href="${back[0]}">${icon('arrow-left', 14)}${back[1]}</a>` : ''}
        <div class="notice warn">${icon('circle-alert')}<span>${esc(e.message)}</span></div>
        <p class="route-again"><button type="button" class="btn" id="route-again">${icon('refresh-cw', 15)}Try again</button></p>`;
      $('#route-again').onclick = route;
    }
    return;
  }
  location.hash = '#/';
}
addEventListener('hashchange', () => { if ($('#preview').open) $('#preview').close(); route(); window.scrollTo(0, 0); });
addEventListener('scroll', () => { const s = $('.sticky-head'); if (s) s.classList.toggle('stuck', scrollY > 24); }, {passive: true});

// ---------------------------------------------------------------- Post: the list of videos

async function home() {
  const list = await api('/batches');
  pagerDraw.videos = {draw: home, top: '.vboard'};
  const none = PLATS.every(p => !acc(p));
  // one figure per column; a zero stays on the board, quieter
  const fig = (k, n, label, cls = '') => `<span class="fig f${k} ${n ? cls : 'zero'}"><b class="num">${n
    ? n : '<span aria-hidden="true">–</span><span class="sr-only">0</span>'}</b><small>${label}</small></span>`;
  $('#main').innerHTML = `
    <div class="page-head"><div><h1>Post</h1>
      <p class="lead">Add a video from ClipKaro, check each platform's title and caption, then schedule it.</p></div></div>
    ${none ? `<div class="notice page-notice">${icon('info')}<span>Connect your accounts first:
      <a class="link" href="#/accounts">open Accounts</a>.</span></div>` : ''}
    <div class="post-home">
    <form id="add" class="add-plate">
      <label class="field-label" for="path">Add a video</label>
      <p class="import-what" id="path-what">ClipKaro project folder or post.json</p>
      <div class="import">
        <div class="input-icon">${icon('folder-open')}<input id="path" class="input" autocomplete="off" spellcheck="false"
          aria-describedby="path-what"></div>
        <button class="btn btn-primary" id="add-btn">${icon('plus')}Add</button>
      </div>
      <p class="import-help">ClipKaro adds finished videos here by itself and ends with a “Post them” link. To add an older
        one, paste its folder, for example <code>…/Claude_Clipper/output/my-video-abc123</code>.</p>
    </form>
    <section class="section videos">
      <div class="section-head"><h2>Videos ${list.length ? `<span class="count-label">${list.length}</span>` : ''}</h2></div>
      ${list.length ? `<div class="vboard">
        <div class="vrow vhead" aria-hidden="true"><span></span><span>Video</span><span>To schedule</span><span>Scheduled</span><span>Live</span><span>Failed</span><span></span></div>
        ${pageItems('videos', 'videos', list).map(b => `
        <a class="row vrow" href="#/post/${b.id}">
          ${b.first_clip ? thumb(`/media/thumb/${b.first_clip}`) : '<span class="thumb"></span>'}
          <span class="grow"><span class="title">${esc(b.title || b.project)}</span>
            <span class="sub">${b.channel ? `<span>${esc(b.channel)}</span>` : ''}<span>${b.clips} clip${b.clips === 1 ? '' : 's'}</span>${b.created ? `<span>Added ${esc(dayLabelUtc(b.created))}</span>` : ''}${
              b.held ? `<span class="held-note">${icon('pause', 13)}${b.held} on hold</span>` : ''}</span></span>
          ${fig(1, b.drafts, 'to schedule')}${fig(2, b.scheduled, 'scheduled')}${fig(3, b.live, 'live', 'live')}${fig(4, b.failed, 'failed', 'bad')}
          <span class="go">${icon('chevron-right')}</span>
        </a>`).join('')}</div>${pagerHTML('videos', 'videos', list.length, 'Videos')}`
      : `<div class="empty">
          <h2>No videos yet</h2>
          <p>Finish a video in ClipKaro and click its “Post them” link, or paste a project folder in Add a video.</p></div>`}
    </section>
    </div>`;
  $('#add').onsubmit = async e => {
    e.preventDefault();
    const path = $('#path').value.trim();
    if (!path) { $('#path').focus(); return toast('Paste the path of a ClipKaro project folder or a post.json.', 'bad'); }
    try {
      const r = await busy($('#add-btn'), () => api('/import', 'POST', {path}));
      location.hash = '#/post/' + r.id;
    } catch (err) { toast(err.message, 'bad'); }
  };
}

// ---------------------------------------------------------------- Post: one video

// "When" (0.17): Spread over a time, One every (a fixed gap), or Plan for me. The last choice is kept in this browser
// (not the start: a time passes); auto = the start follows "After my last post"
const WHEN_MODES = [['over', 'Spread over'], ['every', 'One every'], ['plan', 'Plan for me']];
let spreadPick = (() => {
  const d = {mode: 'over', n: '1', unit: '1440', en: '1', eunit: '60'};
  let k = {};
  try { k = JSON.parse(localStorage.getItem('pk-when') || '{}') || {}; } catch { /* the defaults */ }
  const v = {...d, ...k, start: '', auto: false};
  if (!WHEN_MODES.some(([m]) => m === v.mode)) v.mode = 'over';
  return v;
})();
function keepWhen() {
  const {mode, n, unit, en, eunit} = spreadPick;
  try { localStorage.setItem('pk-when', JSON.stringify({mode, n, unit, en, eunit})); } catch { /* kept until closed */ }
}
const SPREAD_UNITS = [['1', 'minutes'], ['60', 'hours'], ['1440', 'days']];

function fmtGap(sec) {                                  // 864 -> "14 min 24 s", 7200 -> "2 h"
  sec = Math.round(sec);
  const d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
  return [d && `${d} d`, h && `${h} h`, m && `${m} min`, s && !d && !h && `${s} s`].filter(Boolean).join(' ') || '0 s';
}

function whenRow() {
  // When: how the clips' times are filled in. One line of choices, then what it will do (worked out as you type)
  if (spreadPick.start && spreadPick.start <= (S?.now || '')) Object.assign(spreadPick, {start: '', auto: false});
  const m = spreadPick.mode, unit = (id, v, what) => `<select id="${id}" class="select" aria-label="${what}">${SPREAD_UNITS.map(([u, l]) =>
    `<option value="${u}" ${v === u ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
  return `<div class="bb-row bb-when" role="group" aria-labelledby="bb-when">
    <h3 class="bb-h" id="bb-when">When</h3>
    <div class="bb-body">
      <div class="when-line">
        <div class="seg" role="group" aria-label="How to fill in the times">${WHEN_MODES.map(([k, l]) =>
          `<button type="button" data-when="${k}" aria-pressed="${m === k}">${l}</button>`).join('')}</div>
        <span class="when-part" data-for="over" ${m === 'over' ? '' : 'hidden'}>
          <input id="sp-n" class="input num" type="number" min="1" max="999" step="1" value="${esc(spreadPick.n)}"
            aria-label="How long to spread the clips over">${unit('sp-unit', spreadPick.unit, 'Minutes, hours or days')}</span>
        <span class="when-part" data-for="every" ${m === 'every' ? '' : 'hidden'}>
          <input id="ev-n" class="input num" type="number" min="1" max="999" step="1" value="${esc(spreadPick.en)}"
            aria-label="How long between two clips">${unit('ev-unit', spreadPick.eunit, 'Minutes, hours or days between two clips')}</span>
        <span class="when-part" data-for="over every" ${m === 'plan' ? 'hidden' : ''}>
          <label for="sp-start">starting</label>
          <span class="spread-start"><input id="sp-start" class="input" type="datetime-local" min="${esc(S?.now || '')}" value="${esc(spreadPick.start)}">
            <button type="button" class="btn btn-ghost btn-icon btn-sm" id="sp-clear" title="Clear: the first clip goes when you press Schedule"
              aria-label="Clear the start time">${icon('x', 14)}</button></span></span>
      </div>
      <div class="when-last" id="when-last" hidden>
        <button type="button" class="btn btn-sm" id="sp-last" title="Start one gap after that post">${icon('skip-forward', 15)}After my last post</button>
        <p id="when-last-text"></p></div>
      <div class="when-foot">
        <div class="when-says" id="when-says" role="status"></div>
        <button type="button" class="btn" id="spread">${icon('calendar-clock', 16)}Fill in times</button>
      </div>
    </div></div>`;
}
const cut = (t, n) => (t = t || '').length > n ? t.slice(0, n - 1).trimEnd() + '…' : t;
function whenClips() {                                 // the clips the times go to now: a platform ticked, still a draft
  return $$('#clips > .clip').filter(c => $$('.plat[data-state="draft"]', c).some(r => $('input[data-f="enabled"]', r)?.checked));
}
function whenGap(n) {                                   // minutes between two clips for the choice on screen (0: not set)
  const v = spreadPick.mode === 'every' ? Number($('#ev-n')?.value) * unitMin($('#ev-unit')?.value)
    : Number($('#sp-n')?.value) * unitMin($('#sp-unit')?.value) / (n || 1);
  return v > 0 ? v : 0;
}
// 0.20.2: the last scheduled post that counts for this video: the last one on the YouTube channel its clips go to
// (Instagram and Facebook don't decide it; another channel's posts never do). Clips on several channels: the latest
// of those channels. No YouTube channel connected: the last post anywhere. null: nothing scheduled there
let lastBy = {channels: {}, any: null};
function lastPost() {
  if (!accountsOf('youtube').length) return lastBy.any;
  const rows = $$('#clips .plat[data-plat="youtube"]'), draft = rows.filter(r => r.dataset.state === 'draft');
  const on = draft.filter(r => $('input[data-f="enabled"]', r)?.checked);
  const ids = new Set((on.length ? on : draft.length ? draft : rows).map(r => $('select[data-f="account"]', r)?.value || r.dataset.acc));
  return [...ids].filter(id => lastBy.channels[id]).map(id => ({...lastBy.channels[id], channel: accName('youtube', id)}))
    .sort((a, b) => b.when.localeCompare(a.when))[0] || null;
}
function followLast() {                                 // draw that post's line; a start picked with the button follows it
  const startEl = $('#sp-start');
  if (!startEl) return;
  const lp = lastPost(), plan = spreadPick.mode === 'plan';
  $('#when-last').hidden = !lp || plan;
  if (lp) {
    $('#when-last-text').innerHTML = `Last on <b>${lp.channel ? esc(lp.channel) : 'your accounts'}</b>: <b>${esc(whenText(lp.when))}</b>`;
    $('#when-last-text').title = `#${lp.no} ${lp.video || ''}`;
  }
  if (spreadPick.auto && !plan) {                       // the channel changed to one with nothing scheduled: no start
    const v = lp ? afterLast(lp) : '';
    if (startEl.value !== v) startEl.value = v;
    spreadPick.auto = !!lp;
  }
  $('#sp-clear').hidden = !startEl.value;
  spreadPick.start = startEl.value;
  whenSays();
}
function afterLast(lp) {                                // one gap after the last scheduled post, next whole minute
  const h = postingHours();                             // (0.19: of posting time, and inside the posting hours)
  const m = Math.ceil(advMin(localMin(lp.when), whenGap(whenClips().length), h) - 1e-6);
  return minLocal(advMin(m, 0, h));
}
function whenSays() {                                   // what "Fill in times" will do, before it is pressed
  const el = $('#when-says');
  if (!el) return;
  const html = whenFacts();
  if (el.dataset.html !== html) { el.dataset.html = html; el.innerHTML = html; }      // read out only when it changed
}
function whenFacts() {                                  // 0.20.2: a few labelled facts (it was one long sentence)
  const say = text => `<p>${text}</p>`;
  const facts = list => `<dl class="when-facts">${list.filter(Boolean).map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`;
  const clips = whenClips(), n = clips.length, no = c => $('.clip-no', c).textContent;
  if (!n) return say('No clip has a platform switched on.');
  if (spreadPick.mode === 'plan') {
    const st = S.settings || {}, d = st.per_day || 1;
    const at = PLATS.filter(p => acc(p)).map(p => `${NAMES[p]} ${esc((st.times?.[p] || ['18:00'])[0])}`).join(', ');
    return facts([['On each platform', `Up to ${d} clip${d === 1 ? '' : 's'} a day, the best first`],
      ['Your usual times', `${at ? `${at} ` : ''}<a class="link" href="#/accounts">Change</a>`]]);
  }
  const gap = whenGap(n);
  if (!gap) return say(spreadPick.mode === 'every' ? 'Type how long to wait between two clips.' : 'Type how long to spread the clips over.');
  if (spreadPick.mode === 'over' && gap < 1) return say(`${n} clips need at least ${n} minutes (one a minute at most).`);
  const h = postingHours(), start = $('#sp-start').value, base = start || S.now.slice(0, 16);
  const t0 = advanceLocal(base, 0, h), tn = advanceLocal(base, gap * (n - 1), h);     // 0.19: nights skipped
  const now = !start && t0 === base, first = now ? 'When you press Schedule' : esc(whenText(t0));
  const whole = x => Math.round(x) >= 1 && Math.abs(x - Math.round(x)) < 1e-6;
  const days = h && whole(gap / h.len) ? Math.round(gap / h.len) : 0, perDay = h && !days && whole(h.len / gap) ? Math.round(h.len / gap) : 0;
  const drafts = $$('#clips > .clip').filter(c => $('.plat[data-state="draft"]', c)).length;
  return facts([
    n < drafts && ['Clips', `${n} of ${drafts}`],                                     // the others have no platform on
    [n === 1 ? `Clip #${no(clips[0])}` : `First, #${no(clips[0])}`, first],
    n > 1 && [`Last, #${no(clips[n - 1])}`, esc(whenText(tn))],
    n > 1 && ['Between clips', days ? `${days} day${days === 1 ? '' : 's'}` : `${esc(fmtGap(gap * 60))}${perDay ? `, ${perDay} a day` : ''}`],
    h && ['Posting hours', `<a class="link" href="#/accounts">${esc(h.from)} to ${esc(h.to)}</a>`],
  ]);
}

const KIND = {youtube: 'YouTube channel', instagram: 'Instagram account', facebook: 'Facebook Page'};

function batchBar(live, auto) {
  // 0.17: one panel for the whole video. When: fill in the times (it was a row in the pinned header). Where: per
  // platform, for every clip still a draft, a switch and (0.13) the account they go to
  const cols = PLATS.map(p => {
    const d = live.filter(c => c.posts[p]?.state === 'draft').map(c => ({...c.posts[p], no: c.no}));
    if (!d.length) return '';
    const on = d.filter(x => x.enabled).length;
    return `<div class="batch-plat"><label class="switch"><input type="checkbox" data-batch-plat="${p}" ${on === d.length ? 'checked' : ''}
        data-mixed="${on > 0 && on < d.length ? 1 : 0}" aria-label="${NAMES[p]} for every clip"><span class="track"></span>${pf(p)}</label>${batchTo(p, d, auto, on > 0 && on < d.length ? `On for ${on} of ${d.length} clips` : '')}</div>`;
  }).join('');
  const n = live.filter(c => Object.values(c.posts).some(p => p.state === 'draft')).length;
  return cols ? `<section class="batch-bar" aria-labelledby="bb-title"><div class="batch-bar-head">
      <h2 class="batch-bar-label" id="bb-title">All clips of this video</h2>
      <span class="batch-bar-help">Changes the ${n === 1 ? 'one clip that isn\'t' : `${n} clips that aren\'t`} scheduled yet.</span></div>
    ${whenRow()}
    <div class="bb-row bb-where"><h3 class="bb-h">Where</h3><div class="batch-plats">${cols}</div></div></section>` : '';
}
function batchTo(p, drafts, auto, count) {
  // the account every draft goes to; "Mixed" when they differ. auto: the account named like the video's brand or
  // channel (picked when the video was added); a brand that names no account here is said, so it is never missed.
  // 0.20.2: a pick that matches says so only on hover, and the count shows only when some clips are off
  const list = accountsOf(p);
  if (!list.length) return `<div class="to">Not connected. <a class="link" href="#/accounts">Connect</a></div>`;
  const ids = new Set(drafts.map(x => postAcc(x)?.account_id || ''));      // '': its account is no longer connected
  const one = ids.size === 1 && !ids.has('') ? [...ids][0] : null;
  const m = auto && auto[p], what = auto && (auto.by === 'brand' ? 'the brand' : "the video's channel");
  const why = auto && !m && auto.by === 'brand' ? `No ${KIND[p]} named like the brand <b>${esc(auto.word)}</b> is connected` : '';
  // 0.13.1: an account named like the brand / channel is there, but (some of) the clips go to another one
  const off = m && m !== one ? drafts.filter(x => postAcc(x)?.account_id !== m) : [];
  const offTo = [...new Set(off.map(x => accName(p, postAcc(x)?.account_id)))].map(esc).join('</b>, <b>');
  const picked = m && m === one ? `Picked by itself: matches ${what} ${auto.word}` : '';
  const hint = (count ? `<p class="batch-why">${count}</p>` : '') + (off.length ? `<div class="notice warn batch-warn" role="note">${icon('triangle-alert')}<span><b>${esc(accName(p, m))}</b>
      matches ${what} <b>${esc(auto.word)}</b>, but ${off.length === drafts.length ? `these clips go to <b>${offTo}</b>`
      : `${off.length > 6 ? `${off.length} clips` : off.map(x => `#${x.no}`).join(', ')} go${off.length === 1 ? 'es' : ''} to <b>${offTo}</b>`}.</span></div>`
    : why ? `<p class="batch-why">${why}</p>` : '');
  if (list.length < 2) return `<div class="to" title="${esc(picked)}"><b>${esc(list[0].name)}</b></div>${hint}`;
  return `<label class="to to-pick" title="${esc(picked)}">
    <select class="select select-sm" data-batch-acc="${p}" aria-label="${NAMES[p]} account for every clip">
      ${one ? '' : `<option value="" selected disabled>${ids.size > 1 ? 'Mixed' : 'Pick one'}</option>`}
      ${list.map(x => `<option value="${esc(x.account_id)}" ${x.account_id === one ? 'selected' : ''}>${esc(x.name)}${
        x.active ? ' (default)' : ''}${x.status === 'broken' ? ' (login failed)' : ''}</option>`).join('')}
    </select></label>${hint}`;
}

async function batchPage(id) {
  const b = await api('/batch/' + id);
  const live = b.clips.filter(c => !c.removed), removed = b.clips.filter(c => c.removed);
  const posts = live.flatMap(c => Object.values(c.posts).map(p => ({...p, no: c.no})));
  const holdable = posts.filter(p => HOLDABLE.includes(p.state)), held = posts.filter(p => p.state === 'held');
  const failed = posts.filter(p => p.state === 'failed');
  clearInterval(timer);                                  // a redraw keeps one refresh timer, not one more each time
  $('#main').innerHTML = `
    <div class="sticky-head">
      <a class="back" href="#/">${icon('arrow-left', 14)}All videos</a>
      <div class="page-head"><div style="min-width:0"><h1>${esc(b.title || b.project)}</h1>
        <div class="meta">${b.channel ? `<span>${esc(b.channel)}</span>` : ''}
          <span>${live.length} clip${live.length === 1 ? '' : 's'}</span>
          ${b.source_url ? `<a class="link" href="${esc(b.source_url)}" target="_blank" rel="noopener">Full video</a>` : ''}</div></div>
        <div class="actions">
          ${holdable.length ? `<button class="btn" id="hold" title="Stop this video's scheduled posts from going out until you resume them, also on YouTube and Facebook, which otherwise post by themselves">${icon('pause', 16)}Hold ${holdable.length}</button>` : ''}
          <button class="btn btn-primary" id="sched" aria-describedby="sched-why">${icon('send', 16)}<span id="sched-label">Schedule</span></button>
          <p class="sched-why" id="sched-why" hidden></p>
        </div></div>
    </div>
    ${held.length ? heldBanner(held) : ''}
    ${failed.length ? failedBanner(failed) : ''}
    ${batchBar(live, b.auto)}
    ${b.own ? '' : `<div class="notice warn batch-notice">${icon('triangle-alert')}<span>This video is from
      <b>${esc(b.channel)}</b>, not one of your channels. Clips of other people's videos can get copyright claims or
      less reach. You decide. Your own channels are listed in <a class="link" href="#/accounts">Accounts</a>.</span></div>`}
    ${pagerHTML('clips-' + id, 'clips', live.length, 'Clips')}
    <div id="clips">${live.map(c => clipHTML(c, b.studio)).join('')}</div>
    ${pagerHTML('clips-' + id, 'clips', live.length, 'Clips')}
    ${live.length ? '' : `<div class="empty batch-notice"><h2>No clips left</h2>
      <p>Every clip of this video was removed. Restore one below.</p></div>`}
    ${removed.length ? `<section class="removed"><details class="disclose"><summary>${icon('chevron-right', 14)}Removed clips (${removed.length})</summary>
      <div class="list">${removed.map(c => `<div class="row"><span class="grow"><span class="title">#${c.no} ${esc(c.title)}</span></span>
        <button class="btn btn-sm" data-restore="${c.id}">${icon('undo-2', 14)}Restore</button></div>`).join('')}</div></details></section>` : ''}`;
  pagerDraw['clips-' + id] = {draw: () => clipPage(id), top: '#clips', scroll: `.pager[data-pager="clips-${id}"]`};
  clipPage(id);
  wireBatch(id, b, live);
  $('#hold')?.addEventListener('click', e => holdPosts({batch: Number(id)}, holdable, e.currentTarget, () => batchPage(id)));
  $('#resume')?.addEventListener('click', e => resumePosts({batch: Number(id)}, held, e.currentTarget, () => batchPage(id)));
  $('#retry-failed')?.addEventListener('click', e => retryPosts({batch: Number(id)}, failed, e.currentTarget, () => batchPage(id)));
  $$('[data-batch-plat][data-mixed="1"]').forEach(i => { i.indeterminate = true; });
  $$('[data-batch-plat]').forEach(inp => inp.onchange = async () => {
    try {
      await api(`/batch/${id}/platform`, 'POST', {platform: inp.dataset.batchPlat, enabled: inp.checked});
      await batchPage(id);
    } catch (e) { toast(e.message, 'bad'); }
  });
  $$('[data-batch-acc]').forEach(sel => sel.onchange = async () => {    // 0.13: one account for every clip
    const p = sel.dataset.batchAcc, name = sel.selectedOptions[0].textContent.replace(/ \((default|login failed)\)/g, '');
    try {
      await api(`/batch/${id}/account`, 'POST', {platform: p, account: sel.value});
      await batchPage(id);
      toast(`Every clip not scheduled yet now goes to ${name} on ${NAMES[p]}.`, 'ok');
    } catch (e) { toast(e.message, 'bad'); batchPage(id); }
  });
  updateSchedLabel();
  refreshHints();
  timer = setInterval(() => refreshStates(id), 5000);
}

// 0.16: a video with many clips shows one page of them. The other clips stay in the page, hidden, so Schedule,
// Spread, Plan for me, "All clips of this video" and Preview still work on every clip, as before.
function clipPage(bid) {
  const list = 'clips-' + bid, els = $$('#clips > .clip'), g = pageNow(list, 'clips', els.length);
  els.forEach((el, i) => { el.hidden = i < g.from || i >= g.to; });
  const nos = els.map(el => $('.clip-no', el)?.textContent || '');
  const html = pagerHTML(list, 'clips', els.length, 'Clips', r => `#${nos[r.from]}–#${nos[r.to - 1]}`);
  $$(`.pager[data-pager="${list}"]`).forEach(n => { n.outerHTML = html; });
}

function clipHTML(c, studio = false) {
  return `<section class="clip" data-clip="${c.id}">
    <div class="clip-video">${c.exists
      ? `<video src="${c.media}" poster="${c.thumb}" controls preload="none" playsinline aria-label="Clip ${c.no}"></video>
        <button type="button" class="btn preview-btn" data-preview="${c.id}">${icon('maximize-2', 16)}Preview</button>${coverHTML(c)}`
      : '<div class="gone">Video file not found</div>'}</div>
    <div class="clip-body">
      <div class="clip-head"><span class="clip-no num" aria-hidden="true">${c.no}</span><div class="grow">
          <h2><span class="sr-only">Clip ${c.no}: </span>${esc(c.title)}</h2>
          <div class="meta"><span class="num">${fmtDur(c.duration)}</span>${c.score != null ? `<span>Clip score ${c.score}</span>` : ''}
            ${c.deep ? '<span>Deep clip</span>' : ''}</div></div>
        ${studio ? `<a class="btn btn-sm" href="#/studio/${c.id}" title="Move the start or end, fix a caption word, change the framing, an emoji or a sound; only this clip is made again">${icon('wand-sparkles', 15)}Fix</a>` : ''}
        ${Object.values(c.posts).some(p => p.state === 'draft') ? `<button class="btn btn-sm" data-post-now="${c.id}"
          title="Upload this clip now to its ticked platforms; each goes live as soon as it is processed">${icon('send', 15)}Post now</button>` : ''}
        <button class="btn btn-ghost btn-icon btn-sm btn-danger" data-remove="${c.id}" title="Remove from this video" aria-label="Remove clip ${c.no}">${icon('trash-2', 16)}</button>
      </div>
      ${c.warnings.length ? `<div>${c.warnings.map(w => `<div class="notice warn">${icon('triangle-alert')}<span>${esc(w)}</span></div>`).join('')}</div>` : ''}
      ${PLATS.filter(p => c.posts[p]?.state === 'draft').length > 1 ? `<div class="clip-when">
        <label class="field-label" for="m${c.id}">Time for all platforms</label>
        <input id="m${c.id}" class="input num" type="datetime-local" data-clip-when="${c.id}" aria-describedby="mh${c.id}">
        <span class="hint" id="mh${c.id}"></span>
        <button type="button" class="btn btn-ghost btn-sm" data-each-time aria-expanded="false"
          title="Show a time box on every platform, to give one its own time">${icon('chevron-right', 14)}Different times</button>
      </div>` : ''}
      <div class="lanes">${PLATS.map(p => c.posts[p] ? postHTML(c.posts[p]) : '').join('')}</div>
    </div>
  </section>`;
}

function coverHTML(c) {
  const kind = c.cover ? (c.cover_kind === 'frame' ? `Frame at ${fmtDur(Math.floor((c.cover_ms || 0) / 1000))}` : 'Your image') : 'Automatic';
  return `<div class="cover" data-cover="${c.id}">
    <div class="cover-head"><span>Thumbnail</span><span class="faint">${kind}</span></div>
    <button class="btn btn-sm" data-cover-frame="${c.id}" title="Pause the video on the frame you want, then press this">${icon('scan-eye', 14)}Use this frame</button>
    <label class="btn btn-sm" title="An upright picture (9:16), for example 1080×1920. Instagram can only use a frame from the video">${icon('image', 14)}Upload image<input type="file" class="sr-only" accept="image/jpeg,image/png,image/webp"
      data-cover-file="${c.id}" aria-label="Upload a thumbnail image for clip ${c.no}"></label>
    ${c.cover ? `<button class="btn btn-ghost btn-sm btn-danger" data-cover-remove="${c.id}">${icon('x', 14)}Remove</button>` : ''}
    ${c.cover && c.cover_kind !== 'frame' ? `<p class="cover-text">${esc(c.cover_text)}</p>` : ''}
  </div>`;
}
function showCover(clipEl, cv) {
  const v = $('video', clipEl);
  if (v) v.poster = cv.thumb;
  const box = $('.cover', clipEl);
  const tmp = document.createElement('div');
  tmp.innerHTML = coverHTML(cv);
  box.replaceWith(tmp.firstElementChild);
}
async function uploadCover(cid, file) {
  const r = await fetch(`/api/clip/${cid}/cover`, {method: 'PUT', body: file,
                                                   headers: {'X-PostKaro': KEY, 'Content-Type': file.type || 'application/octet-stream'}});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `${r.status} ${r.statusText}`);
  return j;
}

function counterText(p) {
  if (p.platform === 'youtube') return {title: `${p.title_chars}/100`, body: `${p.desc_bytes}/5000 bytes`};
  if (p.platform === 'instagram') return {body: `${p.chars}/2200, ${p.hashtags}/5 hashtags`};
  return {body: `${p.chars} characters`};
}
function postHTML(p) {
  const draft = p.state === 'draft', locked = p.state === 'live';
  const cnt = counterText(p);
  const ro = locked ? 'readonly' : '';
  const fields = p.platform === 'youtube' ? `
      <div class="field"><label class="field-label" for="t${p.id}"><span>Title</span>
        <span class="counter ${p.title_chars > 100 ? 'over' : ''}" data-cnt="title">${cnt.title}</span></label>
        <textarea id="t${p.id}" class="textarea title-box" data-f="title" rows="2" maxlength="140" ${ro}>${esc(p.title)}</textarea></div>
      <details class="disclose"><summary>${icon('chevron-right', 14)}Description</summary>
        <div class="field"><label class="field-label" for="d${p.id}"><span class="sr-only">Description</span><span></span>
          <span class="counter ${p.desc_bytes > 5000 ? 'over' : ''}" data-cnt="body">${cnt.body}</span></label>
          <textarea id="d${p.id}" class="textarea" data-f="body" rows="4" ${ro}>${esc(p.body)}</textarea></div></details>`
    : `<div class="field"><label class="field-label" for="d${p.id}"><span>Caption</span>
        <span class="counter ${p.chars > 2200 || (p.platform === 'instagram' && p.hashtags > 5) ? 'over' : ''}" data-cnt="body">${cnt.body}</span></label>
        <textarea id="d${p.id}" class="textarea" data-f="body" rows="3" ${ro}>${esc(p.body)}</textarea></div>`;
  return `<div class="plat ${p.enabled ? '' : 'off'} ${locked ? 'locked' : ''}" data-post="${p.id}" data-plat="${p.platform}" data-state="${p.state}"
    data-acc="${esc(postAcc(p)?.account_id || '')}">
    <div class="plat-side">
      <label class="switch"><input type="checkbox" data-f="enabled" ${p.enabled ? 'checked' : ''} ${draft ? '' : 'disabled'}
        aria-label="Post to ${NAMES[p.platform]}"><span class="track"></span>${pf(p.platform)}</label>
      <div class="to">${accountLine(p, draft)}</div>
      <div class="st">${stateBadge(p)}</div>
    </div>
    <div class="plat-off">Not posting to ${NAMES[p.platform]}.</div>
    <div class="plat-main">
      ${fields}
      <div class="plat-foot">
        <div class="when">${locked ? `<span class="went-live">${(p.posted || p.when)
            ? `Went live <b>${esc(whenText(p.posted || p.when))}</b>` : 'Live'}</span>
          <input type="hidden" data-f="when" value="${esc(p.when)}">`         /* 0.18: no empty date box on a live post */
          : `<label class="sr-only" for="w${p.id}">When to post on ${NAMES[p.platform]}</label>
          <input id="w${p.id}" class="input num" type="datetime-local" data-f="when" value="${esc(p.when)}" ${ro}>
          ${(h => `<span class="hint${h.late ? ' late' : ''}">${hintInner(h)}</span>`)(whenHint(p.state, p.when))}`}</div>
        <div class="plat-actions">${actionButtons(p)}</div>
      </div>
      <ul class="msgs">${msgsHTML(p)}</ul>
    </div>
  </div>`;
}
function msgsHTML(p) {
  const live = p.state === 'live';                        // it is out: what to fix before posting no longer matters
  return (live ? [] : p.errors).map(e => `<li class="err">${icon('circle-alert', 14)}<span>${esc(e)}</span></li>`).join('') +
    (live ? [] : p.warnings).map(w => `<li class="warn">${icon('triangle-alert', 14)}<span>${esc(w)}</span></li>`).join('') +
    (p.error && !live ? (isWaiting(p)
      ? `<li class="wait">${icon('clock', 14)}<span>${esc(p.error.slice(WAIT_TAG.length))}</span></li>`
      : `<li class="err">${icon('circle-x', 14)}<span>${esc(p.error)}</span></li>`) : '') +
    (p.note ? `<li class="warn">${icon('info', 14)}<span>${esc(p.note)}</span></li>` : '');
}

function wireBatch(bid, b, live) {
  const clips = $('#clips');
  const savers = {};
  const save = async (row, field, value) => {
    try {
      const v = await api('/post/' + row.dataset.post, 'PATCH', {[field]: value});
      $('.msgs', row).innerHTML = msgsHTML(v);
      row.classList.toggle('off', !v.enabled);
      $('.st', row).innerHTML = stateBadge(v);
      refreshHints();
      updateSchedLabel();
      return v;
    } catch (e) { toast(e.message, 'bad'); }
  };
  clips.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.dataset.f === 'title') e.preventDefault(); });
  clips.addEventListener('input', e => {
    const f = e.target.dataset.f, row = e.target.closest('.plat');
    if (!row || !['title', 'body'].includes(f)) return;
    if (f === 'title' && /[\r\n]/.test(e.target.value)) e.target.value = e.target.value.replace(/\s*[\r\n]+\s*/g, ' ');
    liveCount(row, f, e.target.value);
    const k = row.dataset.post + f;
    (savers[k] ||= debounce(save, 700))(row, f, e.target.value);
  });
  clips.addEventListener('change', async e => {
    if (e.target.dataset.coverFile) {
      const file = e.target.files[0], clipEl = e.target.closest('.clip');
      if (!file) return;
      try { showCover(clipEl, await uploadCover(e.target.dataset.coverFile, file)); toast('Thumbnail saved.', 'ok'); }
      catch (err) { toast(err.message, 'bad'); }
      return;
    }
    if (e.target.dataset.clipWhen) {                          // the clip's main time: every draft takes it
      const value = e.target.value, rows = $$('.plat[data-state="draft"]', e.target.closest('.clip'));
      rows.forEach(r => { $('[data-f="when"]', r).value = value; });
      refreshHints();
      await Promise.all(rows.map(r => save(r, 'when', value)));
      return;
    }
    const f = e.target.dataset.f, row = e.target.closest('.plat');
    if (!row) return;
    if (f === 'enabled') { row.classList.toggle('off', !e.target.checked); updateSchedLabel(); refreshHints(); save(row, 'enabled', e.target.checked); }
    if (f === 'when') { refreshHints(); save(row, 'when', e.target.value); }
    if (f === 'account') {                                   // the default stays '' so it follows the default
      const def = acc(row.dataset.plat);
      followLast();
      save(row, 'account', def && def.account_id === e.target.value ? '' : e.target.value);
    }
  });
  clips.addEventListener('click', async e => {
    const pvb = e.target.closest('[data-preview]');
    if (pvb) { previewClip(pvb.dataset.preview); return; }
    const pn = e.target.closest('[data-post-now]');
    if (pn) { postClipNow(bid, pn); return; }
    const each = e.target.closest('[data-each-time]');
    if (each) {
      const clipEl = each.closest('.clip');
      clipEl.dataset.each = clipEl.dataset.each === '1' ? '' : '1';
      refreshHints();
      return;
    }
    const act = e.target.closest('[data-act]');
    if (act && await postAct(act.dataset.id, act.dataset.act, act)) batchPage(bid);
    const fr = e.target.closest('[data-cover-frame]');
    if (fr) {
      const clipEl = fr.closest('.clip'), v = $('video', clipEl);
      const t = v ? v.currentTime : 0;
      try {
        const cv = await busy(fr, () => api(`/clip/${fr.dataset.coverFrame}/cover-frame`, 'POST', {t}));
        showCover(clipEl, cv);
        toast(`Thumbnail set to the frame at ${fmtDur(t)}.`, 'ok');
      } catch (err) { toast(err.message, 'bad'); }
      return;
    }
    const cr = e.target.closest('[data-cover-remove]');
    if (cr) {
      try { showCover(cr.closest('.clip'), await busy(cr, () => api(`/clip/${cr.dataset.coverRemove}/cover`, 'DELETE'))); toast('Back to the automatic thumbnail.', 'ok'); }
      catch (err) { toast(err.message, 'bad'); }
      return;
    }
    const rm = e.target.closest('[data-remove]');
    if (rm) {
      if (!await confirmDialog({title: 'Remove this clip?', ok: 'Remove', danger: true,
        body: 'Its scheduled posts are cancelled. You can restore the clip later from “Removed clips”.'})) return;
      try { await busy(rm, () => api(`/clip/${rm.dataset.remove}/remove`, 'POST', {})); toast('Clip removed.', 'ok'); batchPage(bid); }
      catch (err) { toast(err.message, 'bad'); }
    }
  });
  $$('[data-restore]').forEach(el => el.onclick = async () => {
    try { await busy(el, () => api(`/clip/${el.dataset.restore}/restore`, 'POST', {})); batchPage(bid); }
    catch (err) { toast(err.message, 'bad'); }
  });
  lastBy = {channels: b.last_posts || {}, any: b.last_post};
  wireWhen(bid);
  $('#sched').onclick = e => scheduleAll(bid, e.currentTarget, b.auto);
}

function wireWhen(bid) {
  // the "When" row (0.17): pick a way, see what it will do, then "Fill in times"
  const startEl = $('#sp-start');
  if (!startEl) return;                                 // nothing left to fill in
  followLast();
  $$('[data-when]').forEach(btn => btn.onclick = () => {
    spreadPick.mode = btn.dataset.when;
    $$('[data-when]').forEach(x => x.setAttribute('aria-pressed', String(x === btn)));
    $$('.bb-when [data-for]').forEach(el => { el.hidden = !el.dataset.for.split(' ').includes(spreadPick.mode); });
    keepWhen();
    followLast();
  });
  startEl.oninput = () => { spreadPick.auto = false; followLast(); };
  $('#sp-clear').onclick = () => { startEl.value = ''; spreadPick.auto = false; followLast(); startEl.focus(); };
  $('#sp-last').onclick = () => { spreadPick.auto = true; followLast(); };
  [['#sp-n', 'n'], ['#sp-unit', 'unit'], ['#ev-n', 'en'], ['#ev-unit', 'eunit']].forEach(([sel, key]) =>
    $(sel).addEventListener('input', () => { spreadPick[key] = $(sel).value; keepWhen(); followLast(); }));
  $('#spread').onclick = async e => {
    const mode = spreadPick.mode, start = startEl.value || null;
    if (mode === 'plan') {
      try {
        await busy(e.currentTarget, () => api(`/batch/${bid}/plan`, 'POST', {}));
        await batchPage(bid);
        toast('Times filled in from your usual times, the best clips first. Change any you like, then press Schedule.', 'ok', 10000);
      } catch (err) { toast(err.message, 'bad'); }
      return;
    }
    const every = mode === 'every', nEl = $(every ? '#ev-n' : '#sp-n'), n = Number(nEl.value);
    const unit = Number($(every ? '#ev-unit' : '#sp-unit').value), days = unit === 1440;   // 0.19: the server counts a day
    if (!(n > 0)) {
      nEl.focus();
      return toast(every ? 'Type how long to wait between two clips.' : 'Type how long to spread the clips over.', 'bad');
    }
    try {
      const r = await busy(e.currentTarget, () => api(`/batch/${bid}/spread`, 'POST',
        every ? (days ? {every_days: n, start} : {every: n * unit, start}) : (days ? {days: n, start} : {minutes: n * unit, start})));
      await batchPage(bid);
      const span = r.gap * Math.max(r.clips - 1, 0);
      toast(`${r.clips} clip${r.clips === 1 ? '' : 's'}, one every ${fmtGap(r.gap)}: ` +
            (r.first ? `the first at ${whenText(r.first)}` : 'the first when you press Schedule') +
            (r.clips > 1 ? (r.last ? `, the last at ${whenText(r.last)}.` : `, the last ${fmtGap(span)} later.`) : '.') +
            (r.hours ? ` Only ${r.hours.from} to ${r.hours.to}, your posting hours.` : '') +
            ` Check the times, then press Schedule.${r.instagram && span > 3600
              ? ' Instagram posts need this computer on at their times.' : ''}`, 'ok', 12000);
      r.warnings.forEach(w => toast(w, 'bad', 20000));
    } catch (err) { toast(err.message, 'bad'); }
  };
}

function liveCount(row, field, value) {
  const plat = row.dataset.plat, el = $(`[data-cnt="${field}"]`, row);
  if (!el) return;
  if (plat === 'youtube' && field === 'title') {
    el.textContent = `${value.length}/100`;
    el.classList.toggle('over', value.length > 100);
  } else if (plat === 'youtube') {
    const n = new TextEncoder().encode(value).length;
    el.textContent = `${n}/5000 bytes`;
    el.classList.toggle('over', n > 5000);
  } else if (plat === 'instagram') {
    const tags = tagCount(value);
    el.textContent = `${value.length}/2200, ${tags}/5 hashtags`;
    el.classList.toggle('over', value.length > 2200 || tags > 5);
  } else {
    el.textContent = `${value.length} characters`;
  }
}

function tickedDrafts() {
  return $$('.plat[data-state="draft"]').filter(r => $('input[data-f="enabled"]', r)?.checked);
}
function updateSchedLabel() {
  followLast();                                         // a switch or a channel changed: the times and the last post too
  const n = tickedDrafts().length, b = $('#sched');
  if (!b) return;
  $('#sched-label').textContent = n ? `Schedule ${n} post${n === 1 ? '' : 's'}` : 'Schedule';
  b.disabled = !n;
  const why = $('#sched-why');                            // 0.18: a greyed-out Schedule says why
  if (why) {
    why.hidden = !!n;
    why.textContent = n ? '' : !$$('#clips > .clip').length ? 'No clips left to schedule.'
      : $$('.plat[data-state="draft"]').length ? 'Every platform is switched off. Switch one on to schedule.'
      : 'Nothing left to schedule: every post is already scheduled, posted, failed or cancelled.';
  }
}

// 0.13.1: what Schedule is about to do, read from the page as it is: when (first, last, the gap, how soon), where
// (each platform's account; Mixed, and an account named like the brand / channel that some clips miss), and every
// post, so a wrong pick is seen before anything goes out. "Post now" on one clip keeps its short question.
function schedPosts(rows) {
  return rows.map(r => {
    const clipEl = r.closest('.clip'), h2 = $('h2', clipEl), plat = r.dataset.plat, sel = $('select[data-f="account"]', r);
    const id = $('.to-gone', r) ? '' : sel ? sel.value : (accountsOf(plat)[0]?.account_id || '');
    return {plat, id, name: accName(plat, id), when: $('[data-f="when"]', r).value, no: Number($('.clip-no', clipEl).textContent),
            title: [...h2.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim()};
  });
}
function schedConfirmHTML(posts, auto) {
  const n = posts.length, clipNos = xs => [...new Set(xs.map(x => x.no))].sort((a, b) => a - b);
  const nums = xs => clipNos(xs).map(no => `#${no}`).join(', ');      // a clip once, also with several platforms
  // when
  const times = [...new Set(posts.map(x => x.when).filter(Boolean))].sort();
  const noTime = posts.filter(x => !x.when).length, late = posts.filter(x => x.when && fromNow(x.when).late);
  const gaps = times.slice(1).map((t, i) => (Date.parse(t + ':00Z') - Date.parse(times[i] + ':00Z')) / 1000);
  const even = gaps.length && Math.max(...gaps) - Math.min(...gaps) < 60;
  const soon = times.length && !fromNow(times[0]).late ? fromNow(times[0]).text.replace(/^Goes live /, '') : '';
  const who = noTime ? (n - noTime === 1 ? 'The other one goes' : `The other ${n - noTime} go`) : n === 1 ? 'It goes' : `They go`;
  const when = [
    noTime ? `<b>${noTime === n ? (n === 1 ? 'It goes' : `All ${n} go`) : `${noTime} go${noTime === 1 ? 'es' : ''}`}</b> out as soon as you press Schedule.` : '',
    times.length === 1 ? `${who} out at <b class="sched-t">${esc(whenText(times[0]))}</b>${soon ? `, ${esc(soon)}` : ''}.` : times.length
      ? `${who} out from <b class="sched-t">${esc(whenText(times[0]))}</b> to <b class="sched-t">${esc(whenText(times[times.length - 1]))}</b>, ${even
        ? `one every <b class="sched-t">${fmtGap(gaps[0])}</b>` : `<b class="sched-t">${fmtGap(Math.min(...gaps))}</b> to <b class="sched-t">${fmtGap(Math.max(...gaps))}</b> apart`}${
        soon ? `; the first ${esc(soon)}` : ''}.` : '',
  ].filter(Boolean).map(s => `<p>${s}</p>`).join('');
  // where, and what looks wrong
  const warns = [];
  if (late.length) warns.push(`${nums(late)} ${clipNos(late).length === 1 ? 'has a time that has' : 'have times that have'} passed: PostKaro skips ${
    clipNos(late).length === 1 ? 'it' : 'them'}. Pick a later time, or clear it to post at once.`);
  // 0.19.1: times outside the posting hours (no time: it goes now) stay as picked; the window says so once
  const ph = postingHours(), isOff = x => !!ph && !(x.when && fromNow(x.when).late) && offHours(x.when || S.now, ph);
  const off = posts.filter(isOff), one = clipNos(off).length === 1;
  if (off.length) warns.push(`${nums(off)} ${one ? 'goes' : 'go'} outside your posting hours (${esc(ph.from)} to ${esc(ph.to)}). ${
    one ? 'It keeps the time' : 'They keep the times'} you picked.`);
  const where = PLATS.map(p => {
    const ps = posts.filter(x => x.plat === p);
    if (!ps.length) return '';
    const by = new Map();
    ps.forEach(x => by.set(x.id, [...(by.get(x.id) || []), x]));
    const m = auto && auto[p], what = auto && (auto.by === 'brand' ? 'the brand' : "the video's channel");
    const odd = m ? ps.filter(x => x.id !== m) : [];
    if (odd.length) warns.push(`${NAMES[p]}: <b>${esc(accName(p, m))}</b> matches ${what} <b>${esc(auto.word)}</b>, but ${
      odd.length === ps.length ? 'every clip goes' : `${nums(odd)} go${odd.length === 1 ? 'es' : ''}`} to <b>${
      esc([...new Set(odd.map(x => x.name))].join(', '))}</b>.`);
    else if (by.size > 1) warns.push(`${NAMES[p]}: the clips go to ${by.size} different accounts (${[...by.values()].map(xs =>
      `<b>${esc(xs[0].name)}</b>: ${nums(xs)}`).join('; ')}). Check that this is what you want.`);
    if (auto && auto.by === 'brand' && !m) warns.push(`${NAMES[p]}: no ${KIND[p]} named like the brand <b>${esc(auto.word)}</b> is connected, so ${
      by.size === 1 ? `every clip goes to <b>${esc(ps[0].name)}</b>` : 'the clips go to the accounts shown'}.`);
    const gone = ps.filter(x => !x.id);
    if (gone.length) warns.push(`${NAMES[p]}: the account picked for ${nums(gone)} is no longer connected: PostKaro skips ${
      gone.length === 1 ? 'it' : 'them'}.`);
    const parts = [...by.values()].map(xs => `<span class="${m && xs[0].id !== m ? 'sched-odd' : ''}"><b>${
      esc(xs[0].name)}</b>${by.size > 1 ? ` (${xs.length})` : ''}</span>`).join(', ');
    return `<li>${pf(p)}<span class="sched-n">${ps.length} post${ps.length === 1 ? '' : 's'}</span><span class="sched-acc">to ${parts}${
      by.size > 1 ? ' <span class="sched-mixed">Mixed</span>' : ''}</span></li>`;
  }).join('');
  // every post, by time; a clip whose platforms share a time is one line
  const lines = new Map();
  posts.forEach(x => { const k = `${x.when}|${x.no}`; lines.set(k, [...(lines.get(k) || []), x]); });
  const list = [...lines.values()].sort((a, b) => a[0].when.localeCompare(b[0].when) || a[0].no - b[0].no).map(xs => {
    const m = p => auto && auto[p];
    return `<li><span class="sched-when">${isOff(xs[0]) ? `<span class="sched-odd" title="${esc(offHoursText(ph))}">${
      esc(whenText(xs[0].when))}</span>` : esc(whenText(xs[0].when))}</span><span class="sched-clip">#${xs[0].no} ${esc(cut(xs[0].title, 44))}</span>
      <span class="sched-to">${xs.map(x => `<span class="sched-dest ${m(x.plat) && x.id !== m(x.plat) ? 'sched-odd' : ''}" title="${NAMES[x.plat]}">${
        `<span class="pf ${x.plat}">${icon(x.plat, 13)}</span>`}<span class="sr-only">${NAMES[x.plat]}: </span>${esc(x.name)}</span>`).join('')}</span></li>`;
  }).join('');
  return `<div class="modal-body sched-confirm"><h2 id="modal-title">Schedule ${n} post${n === 1 ? '' : 's'}?</h2>
      <section class="sched-row"><h3>When</h3><div class="sched-what">${when}${posts.some(x => x.plat === 'instagram' && x.when)
        ? '<p class="sched-note">Instagram posts need this computer on at their times: PostKaro publishes them then.</p>' : ''}</div></section>
      <section class="sched-row"><h3>Where</h3><ul class="sched-where">${where}</ul></section>
      ${warns.length ? `<div class="sched-warns">${warns.map(w => `<div class="notice warn">${icon('triangle-alert')}<span>${w}</span></div>`).join('')}</div>` : ''}
      <section class="sched-every"><h3>Every post</h3><ol class="sched-list">${list}</ol></section></div>
    <div class="modal-foot"><button type="button" class="btn" data-cancel>Go back</button>
      <button type="submit" class="btn btn-primary">${icon('send', 16)}Schedule ${n} post${n === 1 ? '' : 's'}</button></div>`;
}

async function scheduleAll(bid, btn, auto) {
  const rows = tickedDrafts();
  if (!rows.length) return toast('Nothing ticked to schedule.');
  if (!await dialog(schedConfirmHTML(schedPosts(rows), auto), () => true)) return;
  try {
    const r = await busy(btn, () => api('/schedule', 'POST', {batch: Number(bid)}));
    await loadState();
    await batchPage(bid);
    if (r.skipped.length) {
      toast(`${r.scheduled} scheduled. ${r.skipped.length} skipped: ` +
        r.skipped.map(s => `#${s.clip} ${NAMES[s.platform]}: ${s.why.join(' ')}`).join(' | '), 'bad', 15000);
    } else {
      toast(`${r.scheduled} scheduled${r.now ? `, ${r.now} going out now` : ''}.`, 'ok');
    }
  } catch (e) { toast(e.message, 'bad'); }
}

// "Post now" on one clip: its ticked platforms upload at once, whatever time they had, and each goes
// live as soon as the platform has processed it
async function postClipNow(bid, btn) {
  const clipEl = btn.closest('.clip');
  const rows = $$('.plat[data-state="draft"]', clipEl).filter(r => $('input[data-f="enabled"]', r)?.checked);
  if (!rows.length) return toast('Tick at least one platform of this clip first.', 'bad');
  const where = rows.map(r => {
    const sel = $('select[data-f="account"]', r);
    const name = sel ? sel.selectedOptions[0].textContent.replace(/ \((default|login failed)\)/g, '') : $('.to b', r)?.textContent;
    return `${NAMES[r.dataset.plat]}${name ? ` (${name})` : ''}`;
  }).join(', ');
  if (!await confirmDialog({title: `Post #${$('.clip-no', clipEl).textContent} now?`, ok: 'Post now',
    body: `It uploads to ${where} right away, even where a time is set. Each goes live as soon as the platform ` +
          'has processed it, usually within a few minutes. Keep this computer on until the Queue shows it live.'})) return;
  try {
    const r = await busy(btn, () => api('/schedule', 'POST', {ids: rows.map(x => Number(x.dataset.post)), now: true}));
    await loadState();
    await batchPage(bid);
    if (r.skipped.length) {
      toast(`${r.scheduled} going out now. ${r.skipped.length} skipped: ` +
        r.skipped.map(s => `${NAMES[s.platform]}: ${s.why.join(' ')}`).join(' | '), 'bad', 15000);
    } else {
      toast(`Posting now on ${r.scheduled} platform${r.scheduled === 1 ? '' : 's'}. Follow it in the Queue.`, 'ok');
    }
  } catch (e) { toast(e.message, 'bad'); }
}

async function refreshStates(bid) {
  if (!location.hash.startsWith('#/post/') || $('#modal').open) return;
  const b = await api('/batch/' + bid).catch(() => null);
  if (!b) return;
  for (const c of b.clips) for (const p of Object.values(c.posts)) {
    const row = $(`.plat[data-post="${p.id}"]`);
    if (!row) continue;
    if (row.dataset.state !== p.state) {                     // state changed: redraw this platform's row
      const tmp = document.createElement('div');
      tmp.innerHTML = postHTML(p);
      row.replaceWith(tmp.firstElementChild);
    } else if (p.state === 'uploading') {
      $('.st', row).innerHTML = stateBadge(p);
    }
  }
  lastBy = {channels: b.last_posts || {}, any: b.last_post};
  updateSchedLabel();
  refreshHints();
}

// "Goes live in about 5 hours" beside the clip's main time, which is kept in step with the platforms' boxes. 0.20.3:
// while every platform shares that time, their own boxes are put away (.one-time) until "Different times" is pressed;
// they show by themselves once the times differ. Under a box of its own a platform says only what needs a look: no
// time, a time that has passed, or one outside the posting hours (0.19.1)
function refreshHints() {
  const covered = new Set();                               // platform rows whose time the main box already shows
  for (const main of $$('#clips [data-clip-when]')) {
    const clipEl = main.closest('.clip');
    const ticked = $$('.plat[data-state="draft"]', clipEl).filter(r => $('input[data-f="enabled"]', r)?.checked);
    const times = [...new Set(ticked.map(r => $('[data-f="when"]', r).value))];
    if (document.activeElement !== main) main.value = times.length === 1 ? times[0] : '';
    const h = times.length > 1 ? {text: 'Each platform has its own time below', late: false} : whenHint('draft', times[0] || '');
    if (times.length === 1) ticked.forEach(r => covered.add(r));
    const hint = $('.clip-when .hint', clipEl);
    hint.innerHTML = hintInner(h);
    hint.classList.toggle('late', h.late);
    const each = times.length > 1 || clipEl.dataset.each === '1', btn = $('[data-each-time]', clipEl);
    clipEl.classList.toggle('one-time', !each);
    btn.hidden = times.length > 1 || ticked.length < 2;      // nothing to open or close
    btn.setAttribute('aria-expanded', String(each));
  }
  for (const row of $$('#clips .plat')) {
    const hint = $('.when .hint', row), input = $('[data-f="when"]', row);
    if (!hint || !input) continue;
    const h = covered.has(row) ? {text: '', late: false} : whenHint(row.dataset.state, input.value);
    if (input.value && !h.late) h.text = '';                 // the box says when
    hint.innerHTML = hintInner(h);
    hint.classList.toggle('late', h.late);
  }
}

// ---------------------------------------------------------------- Post: a clip on the big screen

// The preview shows one clip large; Previous / Next (or the arrow keys) step through the video's clips.
let pv = null;                                     // {ids: clip ids in page order, i: the one shown}
function pvClip() { return $(`#clips .clip[data-clip="${pv.ids[pv.i]}"]`); }
function previewClip(cid) {
  const d = $('#preview');
  if (!d.dataset.ready) {
    d.innerHTML = `<div class="pv">
      <div class="pv-head"><span class="pv-no" aria-hidden="true"></span><h2 id="preview-title"></h2>
        <span class="pv-count"></span>
        <button type="button" class="btn btn-icon pv-close" data-pv="close" aria-label="Close preview">${icon('x', 20)}</button></div>
      <div class="pv-stage">
        <button type="button" class="btn btn-icon pv-nav" data-pv="prev" aria-label="Previous clip">${icon('chevron-left', 22)}</button>
        <video class="pv-video" controls playsinline></video>
        <button type="button" class="btn btn-icon pv-nav" data-pv="next" aria-label="Next clip">${icon('chevron-right', 22)}</button>
      </div>
      <div class="pv-foot"><button type="button" class="btn" data-pv="frame" title="Pause on the frame you want, then press this">${icon('scan-eye', 16)}<span>Use this frame as thumbnail</span></button></div>
    </div>`;
    d.dataset.ready = '1';
    d.addEventListener('click', async e => {
      if (e.target === d) return d.close();                    // a click on the dark area around it
      const b = e.target.closest('[data-pv]');
      if (!b) return;
      if (b.dataset.pv === 'close') return d.close();
      if (b.dataset.pv === 'prev' || b.dataset.pv === 'next') return pvStep(b.dataset.pv === 'next' ? 1 : -1);
      const v = $('.pv-video', d), el = pvClip(), t = v.currentTime;
      try {
        const cv = await busy(b, () => api(`/clip/${el.dataset.clip}/cover-frame`, 'POST', {t}));
        showCover(el, cv);
        $('span', b).textContent = `Thumbnail set to ${fmtDur(t)}`;    // the label is the feedback
        setTimeout(() => { if (b.isConnected) $('span', b).textContent = 'Use this frame as thumbnail'; }, 2500);
      } catch (err) { toast(err.message, 'bad'); }
    });
    d.addEventListener('keydown', e => {
      if (e.target.tagName === 'VIDEO') return;                  // on the video the arrows move through it
      if (e.key === 'ArrowLeft') pvStep(-1);
      if (e.key === 'ArrowRight') pvStep(1);
    });
    d.addEventListener('close', () => { const v = $('.pv-video', d); v.pause(); v.removeAttribute('src'); v.load(); });
  }
  const ids = $$('#clips .clip').filter(el => $('video', el)).map(el => el.dataset.clip);
  pv = {ids, i: Math.max(0, ids.indexOf(String(cid)))};
  $$('#clips video').forEach(v => v.pause());
  pvShow();
  d.showModal();
  $('[data-pv="close"]', d).focus();
}
function pvStep(n) {
  if (!pv || pv.i + n < 0 || pv.i + n >= pv.ids.length) return;
  pv.i += n;
  pvShow();
}
function pvShow() {
  const d = $('#preview'), el = pvClip(), small = $('video', el), v = $('.pv-video', d);
  v.src = small.getAttribute('src');
  v.poster = small.poster;
  v.play().catch(() => {});
  $('.pv-no', d).textContent = $('.clip-no', el).textContent;
  $('#preview-title').textContent = $('.clip-head h2', el).textContent.replace(/^Clip \d+: /, '');
  $('.pv-count', d).textContent = `${pv.i + 1} of ${pv.ids.length}`;
  $('[data-pv="prev"]', d).disabled = pv.i === 0;
  $('[data-pv="next"]', d).disabled = pv.i === pv.ids.length - 1;
}

// ---------------------------------------------------------------- Queue

async function queuePage() {
  const [list] = await Promise.all([api('/queue'), loadState()]);   // the catch-up bar reads S.catchup
  const missed = list.filter(p => p.state === 'missed'), held = list.filter(p => p.state === 'held');
  const holdable = list.filter(p => HOLDABLE.includes(p.state));
  // the board's order: on hold, then by time (one section a day), then missed; a page shows a slice of it (0.16), and
  // a day cut by the page's edge shows its name again on the next page
  const order = [...held, ...list.filter(p => p.state !== 'missed' && p.state !== 'held'), ...missed];
  const groups = [];
  for (const p of pageItems('queue', 'queue', order)) {
    const d = p.state === 'held' ? 'held' : p.state === 'missed' ? 'missed' : p.when ? dayLabel(p.when) : 'As soon as possible';
    if (!groups.length || groups[groups.length - 1].d !== d) groups.push({d, items: []});
    groups[groups.length - 1].items.push(p);
  }
  pagerDraw.queue = {draw: queuePage, top: '.board'};
  const section = g => g.d === 'held' ? `<section class="board-day board-held">
      <h2 class="board-date">On hold <span class="count-label">${held.length}</span></h2>
      <div class="list">${g.items.map(p => qRow(p, whenText(p.when))).join('')}</div></section>`
    : g.d === 'missed' ? `<section class="board-day board-missed"><h2 class="board-date">Missed
      <span class="count-label">${missed.length}</span></h2>
      <div class="list">${g.items.map(p => qRow(p, whenText(p.when))).join('')}</div></section>`
    : `<section class="board-day"><h2 class="board-date">${esc(g.d)}</h2>
      <div class="list">${g.items.map(p => qRow(p, p.when ? p.when.slice(11, 16) : 'Now')).join('')}</div></section>`;
  $('#main').innerHTML = `
    <div class="page-head"><div><h1>Queue</h1>
      <p class="lead">Posts waiting for their time. YouTube and Facebook go live by themselves; Instagram needs this
        computer on at its time.</p></div>
      ${holdable.length ? `<div class="actions"><button class="btn" id="hold-all" title="Stop every scheduled post from going out until you resume them, also on YouTube and Facebook">${icon('pause', 16)}Hold everything</button></div>` : ''}</div>
    ${held.length ? heldBanner(held, true) : ''}
    ${catchupBar(S.catchup)}
    ${order.length ? `<div class="board">${QHEAD}${groups.map(section).join('')}</div>${pagerHTML('queue', 'queue', order.length, 'Posts')}`
      : `<div class="empty"><h2>Nothing waiting</h2>
          <p>Scheduled posts show up here until they go live.</p>
          <a class="btn" href="#/">${icon('arrow-left', 14)}Go to Post</a></div>`}`;
  $('#hold-all')?.addEventListener('click', e => holdPosts({all: true}, holdable, e.currentTarget, queuePage));
  $('#resume')?.addEventListener('click', e => resumePosts({all: true}, held, e.currentTarget, queuePage));
  $('#cu-start')?.addEventListener('click', e => catchupStart(e.currentTarget));
  $('#cu-gap')?.addEventListener('change', () => { if (S.catchup?.on) catchupStart(null); });
  $('#cu-pause')?.addEventListener('click', async e => {
    try {
      await busy(e.currentTarget, () => api('/catchup/pause', 'POST', {}));
      toast('Catch-up paused. A post already going out still finishes.', 'ok');
    } catch (err) { toast(err.message, 'bad'); }
    queuePage();
  });
  $('#cu-skip')?.addEventListener('click', async () => {
    const n = S.catchup?.missed || 0;
    if (!await confirmDialog({title: `Skip all ${n} missed post${n === 1 ? '' : 's'}?`, ok: 'Skip all', danger: true,
      body: 'They move to the Posted page as Cancelled. From there, Back to drafts brings any of them back.'})) return;
    try { const r = await api('/catchup/skip', 'POST', {}); toast(`Skipped ${r.skipped}.`, 'ok'); }
    catch (err) { toast(err.message, 'bad'); }
    queuePage();
  });
  // one refresh timer for the Queue: the refresh below redraws the Queue, and without this every redraw
  // started one more timer, doubling them every 8 seconds until the tab froze
  clearInterval(timer);
  timer = setInterval(() => {
    if (location.hash === '#/queue' && !$('#modal').open && !$('#main').contains(document.activeElement)) queuePage();
  }, 8000);
}

// ---- catch up (0.12): the missed posts one at a time, a gap apart, while this computer is on
const gapLabel = m => m < 60 ? `${m} minutes` : m === 60 ? '1 hour' : `${m / 60} hours`;
function catchupBar(c) {
  if (!c || (!c.missed && !c.on)) return '';
  const gap = `<label class="cu-gap"><span>One every</span><select class="select" id="cu-gap">${c.gaps.map(m =>
    `<option value="${m}" ${m === c.gap_min ? 'selected' : ''}>${gapLabel(m)}</option>`).join('')}</select></label>`;
  if (!c.on) {
    return `<section class="catchup" aria-labelledby="cu-title">
      <div class="cu-text"><h2 id="cu-title">${c.missed} post${c.missed === 1 ? '' : 's'} missed ${c.missed === 1 ? 'its' : 'their'} time</h2>
        <p>PostKaro can only post to Instagram while this computer is on. Catch-up sends the first right away, then one
          per gap, oldest first, whenever this computer is on, and carries on by itself after a restart.</p></div>
      <div class="cu-controls">${gap}
        <button type="button" class="btn btn-cu" id="cu-start">${icon('play', 15)}Start catch-up</button>
        <button type="button" class="btn-link" id="cu-skip">Skip all</button></div>
    </section>`;
  }
  const at = t => t <= S.now ? 'in a moment' : `about ${dayLabel(t) === 'Today' ? t.slice(11, 16) : whenText(t)}`;
  const lines = c.sending.map(p => p.error
    ? `#${p.no} ${esc(p.title)} tries again by itself: ${esc(p.error)}`
    : `Sending #${p.no} ${esc(p.title)} now.`);
  for (const a of c.accounts) {
    const who = c.accounts.length > 1 ? `${esc(a.name || 'Instagram')}: ` : '';
    const next = `#${a.next.no} ${esc(a.next.title)}`;
    lines.push(who + ({
      limit: `Next: ${next}. Instagram allows about 100 posts a day on one account, so it waits for the count to drop.`,
      account: `${next} and the rest wait: this Instagram account isn't connected. Connect it on the Accounts page.`,
    }[a.why] || `Next: ${next}, ${at(a.at)}.`));
  }
  return `<section class="catchup on" aria-labelledby="cu-title">
    <div class="cu-text"><h2 id="cu-title">${c.left ? `Catching up: ${c.left} left` : 'Catching up: the last ones are going out'}</h2>
      <p>One every ${gapLabel(c.gap_min)} while this computer is on. A post Meta's upload server drops tries again by
        itself and doesn't hold up the next. When the computer is off, nothing is missed: it carries on later.</p>
      ${lines.map(l => `<p class="cu-line">${l}</p>`).join('')}</div>
    <div class="cu-controls">${gap}
      <button type="button" class="btn" id="cu-pause">${icon('pause', 15)}Pause</button></div>
  </section>`;
}
async function catchupStart(btn) {
  const gap = Number($('#cu-gap').value), was = S.catchup?.on;
  try {
    await busy(btn, () => api('/catchup', 'POST', {gap_min: gap}));
    toast(was ? `Now one every ${gapLabel(gap)}.` : `Catch-up started: one every ${gapLabel(gap)} while this computer is on.`, 'ok');
  } catch (e) { toast(e.message, 'bad'); }
  queuePage();
}

const QHEAD = '<div class="q-row qhead" aria-hidden="true"><span class="time">Time</span><span class="thumb-col"></span>' +
  '<span class="info">Clip</span><span class="pfcell">Platform</span><span class="status">Status</span><span class="acts"></span></div>';
function qRow(p, timeText) {
  // "#1 Short title" names the clip (the same number on its YouTube, Instagram and Facebook rows);
  // under it, what actually goes out: the YouTube title or the first line of the caption
  const first = (p.platform === 'youtube' ? p.title : p.body || '').split('\n')[0];
  let preview = first && first !== p.clip_title ? first : (p.video || '');
  if (preview.length > 72) preview = preview.slice(0, 70).trimEnd() + '…';   // one short line under the title
  return `<div class="q-row ${esc(p.state)}" data-post="${p.id}">
    <span class="time">${esc(timeText)}</span>
    ${p.thumb ? thumb(p.thumb) : '<span class="thumb"></span>'}
    <div class="info"><a href="#/post/${p.batch}">#${p.no} ${esc(p.clip_title)}</a>
      <div class="sub">${esc(preview)}</div>
      ${p.numbers ? numbersLine(p.numbers) : ''}
      ${p.error && p.state !== 'live' ? (isWaiting(p) ? `<div class="why wait">${esc(p.error.slice(WAIT_TAG.length))}</div>`
        : `<div class="why">${esc(p.error)}</div>`) : ''}</div>
    <span class="pfcell">${pf(p.platform)}${accountsOf(p.platform).length > 1 && postAcc(p)
      ? `<small class="pf-to">to ${esc(postAcc(p).name)}</small>` : ''}</span>
    <span class="status">${stateBadge(p)}</span>
    <span class="acts">${actionButtons(p)}</span>
  </div>`;
}

function numbersLine(n) {                               // how a live post did (0.10)
  const k = v => v >= 10000 ? `${(v / 1000).toFixed(0)}k` : v >= 1000 ? `${(v / 1000).toFixed(1)}k` : `${v}`;
  const parts = [];
  if (n.reach != null) parts.push(`${k(n.reach)} views`);
  if (n.watched_pct != null) parts.push(`watched ${Math.round(n.watched_pct)}%`);
  if (n.shares_per_1k != null) parts.push(`${n.shares_per_1k} shares / 1k`);
  else if (n.likes != null) parts.push(`${k(n.likes)} likes`);
  if (n.comments) parts.push(`${k(n.comments)} comments`);
  // 0.18: thin dividers between the numbers, like the video's meta line (no middle dots)
  return parts.length ? `<div class="numbers num">${parts.map(x => `<span>${x}</span>`).join('')}<span class="faint">day ${Math.round(n.age_days)}</span></div>` : '';
}

// one click handler for the Queue and Posted lists (the page itself is redrawn, the handler stays)
$('#main').addEventListener('click', async e => {
  if (!['#/queue', '#/posted'].includes(location.hash)) return;
  const b = e.target.closest('[data-act]');
  if (b && await postAct(b.dataset.id, b.dataset.act, b)) (location.hash === '#/queue' ? queuePage : postedPage)();
});

// ---------------------------------------------------------------- Posted

// numbers PostKaro can't read yet, in one short notice (0.18): one line per step, Instagram and Facebook together
function numbersNote(gaps) {
  const steps = {};
  gaps.filter(g => g.fix !== 'later').forEach(g => (steps[g.fix === 'enable' ? 'enable' : 'reconnect'] ||= []).push(g));
  if (!Object.keys(steps).length) return '';
  const names = gs => [...new Set(gs.map(g => NAMES[g.platform]))].join(', ').replace(/, ([^,]*)$/, ' and $1');
  return `<div class="notice numbers-note">${icon('info')}<div>Some numbers can't be read yet, so those posts show only likes
    and comments. One step each:<ul>${steps.enable ? `<li><b>YouTube</b>: turn on the <a class="link" href="${esc(steps.enable[0].link)}"
      target="_blank" rel="noopener">YouTube Analytics API</a> (one click: Enable), then <b>Reconnect</b> YouTube in
      <a class="link" href="#/accounts">Accounts</a>.</li>` : ''}${steps.reconnect ? `<li><b>${names(steps.reconnect)}</b>:
      <b>Reconnect</b> in <a class="link" href="#/accounts">Accounts</a> and allow everything (read only).</li>` : ''}</ul></div></div>`;
}

let postedFilter = 'all';
let postedSort =(() => { try { return localStorage.getItem('pk-posted-sort') === 'views' ? 'views' : 'new'; } catch { return 'new'; } })();
async function postedPage() {
  // one page at a time from the server (0.16): its numbers are read only for the posts shown. 0.18: or most views
  // first (sorted on the server, over every post), and the failed ones sent again in one go
  const size = pageSize('posted'), page = pageAt.posted || 1;
  const [r, gaps] = await Promise.all([api(`/posted?show=${postedFilter}&limit=${size}&offset=${(page - 1) * size}` +
                                           (postedSort === 'views' ? '&sort=views' : '')),
                                       api('/numbers/gaps').catch(() => [])]);
  const {posts: shown, counts, total} = r;                // counts cover every post, not only the page shown
  if (pageNow('posted', 'posted', total).page !== page) return postedPage();   // fewer pages now: the last one
  pagerDraw.posted = {draw: postedPage, top: '.list.posted'};
  const all = counts.live + counts.failed + counts.cancelled;
  const seg = [['all', 'All', all], ['live', 'Live', counts.live], ['failed', 'Failed', counts.failed],
               ['cancelled', 'Cancelled', counts.cancelled]];
  $('#main').innerHTML = `
    <div class="page-head"><div><h1>Posted</h1><p class="lead">Everything PostKaro sent, ${postedSort === 'views' ? 'most views first' : 'newest first'}.</p></div>
      ${all ? `<div class="seg" role="group" aria-label="Show">${seg.map(([k, label, c]) =>
        `<button type="button" data-filter="${k}" aria-pressed="${postedFilter === k}">${label} <span class="faint num">${fmtCount(c)}</span></button>`).join('')}</div>` : ''}</div>
    ${all ? `<div class="posted-tools"><label class="posted-sort"><span>Sort</span>
        <select class="select select-sm" id="posted-sort">
          <option value="new" ${postedSort === 'new' ? 'selected' : ''}>Newest first</option>
          <option value="views" ${postedSort === 'views' ? 'selected' : ''}>Most views first</option></select></label>
      ${counts.failed ? `<button type="button" class="btn" id="retry-all">${icon('rotate-ccw', 15)}Retry ${fmtCount(counts.failed)} failed…</button>` : ''}</div>` : ''}
    ${numbersNote(gaps)}
    ${shown.length ? `<div class="list posted">${QHEAD}${shown.map(p => qRow(p, whenText(p.posted || p.updated))).join('')}</div>
      ${pagerHTML('posted', 'posted', total, 'Posts')}`
      : `<div class="empty">
          <h2>${all ? 'Nothing here' : 'Nothing posted yet'}</h2>
          <p>${all ? 'No posts match this filter.' : 'Live posts and their links show up here, with anything that failed.'}</p></div>`}`;
  $$('[data-filter]').forEach(b => b.onclick = () => { postedFilter = b.dataset.filter; pageAt.posted = 1; postedPage(); });
  const sortEl = $('#posted-sort');
  if (sortEl) sortEl.onchange = () => {
    postedSort = sortEl.value;
    try { localStorage.setItem('pk-posted-sort', postedSort); } catch { /* kept until closed */ }
    pageAt.posted = 1;
    postedPage();
  };
  $('#retry-all')?.addEventListener('click', async e => {
    const btn = e.currentTarget;
    try {                                               // every failed post, not only this page: their times
      const all = await busy(btn, () => api('/posted?show=failed&limit=5000'));
      retryPosts({all: true}, all.posts, btn, postedPage);
    } catch (err) { toast(err.message, 'bad'); }
  });
}

// ---------------------------------------------------------------- Accounts

const CATEGORIES = [['24', 'Entertainment'], ['22', 'People & Blogs'], ['27', 'Education'], ['20', 'Gaming'],
                    ['25', 'News & Politics'], ['23', 'Comedy'], ['28', 'Science & Technology'], ['1', 'Film & Animation']];

function accStatus(a) {
  if (a.status === 'broken') return '<span class="badge bad"><span class="dot"></span>Login failed</span>';
  if (a.status === 'warn') return '<span class="badge warn"><span class="dot"></span>Reconnect soon</span>';
  return `<span class="badge ok">${icon('circle-check', 14)}Connected</span>`;
}
function accRow(a, login) {
  const id = `${a.platform}|${a.account_id}`;
  return `<div class="acc ${a.status}">
    <span class="avatar" aria-hidden="true">${esc(initials(a.name))}</span>
    <div class="who"><div class="name"><span>${esc(a.name)}</span>${a.active ? '<span class="badge brand" title="New posts go here">Default</span>' : ''}</div>
      ${a.username ? `<div class="handle">@${esc(a.username)}</div>` : ''}
      ${a.problem && a.status !== 'ok' ? `<div class="problem">${esc(a.problem)}</div>` : ''}</div>
    ${accStatus(a)}
    <span class="checked" title="${esc(a.checked || '')}">Checked ${esc(ago(a.checked))}</span>
    <div class="acts">
      ${a.status !== 'ok' ? `<button class="btn btn-sm" data-connect="${login}">${icon('refresh-cw', 14)}Reconnect</button>` : ''}
      ${a.active ? '' : `<button class="btn btn-sm" data-activate="${esc(id)}">Make default</button>`}
      <button class="btn btn-ghost btn-icon btn-sm" data-check="${esc(id)}" title="Check connection" aria-label="Check connection of ${esc(a.name)}">${icon('refresh-cw', 15)}</button>
      <button class="btn btn-ghost btn-icon btn-sm btn-danger" data-disconnect="${esc(id)}" title="Disconnect" aria-label="Disconnect ${esc(a.name)}">${icon('unplug', 15)}</button>
    </div>
  </div>`;
}

const catName = v => (CATEGORIES.find(([id]) => id === String(v)) || [null, 'Entertainment'])[1];

// 0.20: the YouTube category, with one box per channel ("Same as default" or its own) once two or more channels are
// connected, or when the one channel already has its own
function catRow(s, yt, opt) {
  const own = s.youtube_categories || {};
  const def = `<select id="s-cat" class="select" name="youtube_category">${CATEGORIES.map(([v, n]) => opt(v, s.youtube_category, n)).join('')}</select>`;
  if (yt.length < 2 && !yt.some(a => own[a.account_id])) {
    return `<div class="set-row"><div><label class="label" for="s-cat">YouTube category</label></div>
          <div class="ctl">${def}</div></div>`;
  }
  return `<div class="set-row"><div><span class="label">YouTube category</span><div class="desc">Each channel can have its
          own, for example Gaming for a gaming channel. The others use the default.</div></div>
          <div class="ctl"><div class="cats"><label for="s-cat">Default${def}</label>
            ${yt.map((a, i) => `<label for="s-cat-${i}">${esc(a.name)}<select id="s-cat-${i}" class="select" data-ytcat="${esc(a.account_id)}">
              <option value="" data-same ${own[a.account_id] ? '' : 'selected'}>Same as default (${esc(catName(s.youtube_category))})</option>
              ${CATEGORIES.map(([v, n]) => opt(v, own[a.account_id] || '-', n)).join('')}</select></label>`).join('')}</div></div></div>`;
}

// 0.20.1: the posting hours in plain words under the boxes, with the hours a day, so a To of 12:00 PM (noon) is not
// taken for midnight; a short day is marked. Same rule as postingHours(): from the start, up to but not the end
const clock12 = t => {
  const [h, m] = String(t).split(':').map(Number);
  if (!m && h === 0) return '12:00 midnight';
  if (!m && h === 12) return '12:00 noon';
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
};
function hoursNote(ph) {
  if (!ph.on) return {text: 'Off: posts can go at any hour, day and night.'};
  const min = x => { const [a, b] = String(x || '').split(':').map(Number); return a * 60 + b; };
  const len = ((min(ph.to) - min(ph.from)) % 1440 + 1440) % 1440;
  if (!Number.isFinite(len) || !len) return {text: 'From and To must be two different times.', warn: true};
  const h = Math.floor(len / 60), m = len % 60;
  const span = [h && `${h} hour${h === 1 ? '' : 's'}`, m && `${m} minute${m === 1 ? '' : 's'}`].filter(Boolean).join(' ');
  const next = (a, b) => min(b) < min(a) && min(b) ? ' the next day' : '';      // a stretch that runs past midnight
  let text = `Posts go only from ${clock12(ph.from)} to ${clock12(ph.to)}${next(ph.from, ph.to)}: ${span} a day. `
           + `Nothing goes from ${clock12(ph.to)} to ${clock12(ph.from)}${next(ph.to, ph.from)}.`;
  const short = len < 8 * 60;
  if (short) text += ph.to === '12:00' ? ` That is only ${span}. If you meant midnight, set To to 12:00 AM (12:00 PM is noon).`
                                       : ` That is only ${span}: check these are the times you meant.`;
  return {text, warn: short};
}
const hoursNoteHTML = n => `${n.warn ? icon('triangle-alert', 14) : ''}<span>${esc(n.text)}</span>`;

async function accountsPage() {
  await loadState();
  const s = S.settings, ph = s.posting_hours || {on: false, from: '09:00', to: '21:00'};
  const list = p => S.accounts.filter(a => a.platform === p);
  const yt = list('youtube'), ig = list('instagram'), fb = list('facebook');
  const opt = (v, cur, label) => `<option value="${esc(v)}" ${String(cur) === String(v) ? 'selected' : ''}>${esc(label ?? v)}</option>`;
  $('#main').innerHTML = `
    <div class="page-head"><div><h1>Accounts</h1>
      <p class="lead">Where PostKaro posts. Logins stay on this computer, encrypted, with the key in
        ${esc(S.vault.where)}. The setup guide is <code>docs/connect-accounts.md</code> in the PostKaro folder.</p></div></div>
    ${S.vault.ok ? '' : `<div class="notice warn">${icon('triangle-alert')}<span>${esc(S.vault.problem || 'The password store has a problem.')}</span></div>`}

    <section class="panel integration">
      <div class="int-head"><span class="int-logo youtube">${icon('youtube', 20)}</span>
        <div class="grow"><h2>YouTube</h2><p>Shorts on your channels. New posts go to the default channel.</p></div>
        <button class="btn ${yt.length ? '' : 'btn-primary'}" data-connect="google" ${S.apps.google ? '' : 'disabled'}>
          ${icon(yt.length ? 'plus' : 'link-2', 15)}${yt.length ? 'Add channel' : 'Connect YouTube'}</button></div>
      ${S.apps.google ? '' : `<div class="setup">
        <p><b>First, your own Google app</b> (one time, about 15 minutes: guide part A). Then paste the downloaded
          <code>client_secret_….json</code> here, or choose the file.</p>
        <label class="sr-only" for="gjson">Google client JSON</label>
        <textarea id="gjson" class="textarea" rows="3" placeholder='{"installed":{"client_id":"…","client_secret":"…"}}'></textarea>
        <div class="setup-acts"><label class="btn">${icon('upload', 16)}Choose file
          <input type="file" id="gfile" accept=".json,application/json" class="sr-only"></label>
          <button class="btn btn-primary" id="gsave">Save Google app</button></div></div>`}
      <div class="int-body">${yt.length ? yt.map(a => accRow(a, 'google')).join('') : '<div class="no-accounts">No channel connected yet.</div>'}</div>
      ${S.apps.google ? `<div class="int-foot"><span class="ok-line">${icon('circle-check', 14)}Google app saved</span>
        <button class="btn-link" data-delapp="google">Replace</button></div>` : ''}
    </section>

    <section class="panel integration">
      <div class="int-head"><span class="int-logo meta">${icon('instagram', 18)}</span>
        <div class="grow"><h2>Instagram and Facebook</h2><p>Reels on your Instagram professional account and your Facebook
          Pages. One Meta login connects both.</p></div>
        <button class="btn ${fb.length ? '' : 'btn-primary'}" data-connect="meta" ${S.apps.meta ? '' : 'disabled'}>
          ${icon(fb.length ? 'refresh-cw' : 'link-2', 15)}${fb.length ? 'Reconnect' : 'Connect'}</button></div>
      ${S.apps.meta ? '' : `<div class="setup">
        <p><b>First, your own Meta app</b> (one time, about 20 minutes: guide part B). Then paste its App ID and App
          Secret from App settings → Basic.</p>
        <div class="two"><label class="field"><span class="field-label">App ID</span><input id="mid" class="input" inputmode="numeric" autocomplete="off"></label>
          <label class="field"><span class="field-label">App Secret</span><input id="msecret" class="input" type="password" autocomplete="off"></label>
          <button class="btn btn-primary" id="msave">Save Meta app</button></div></div>`}
      <div class="int-body">
        ${ig.length || fb.length ? `
          <div class="sub-label">Instagram</div>
          ${ig.length ? ig.map(a => accRow(a, 'meta')).join('') : '<div class="no-accounts">No Instagram account found. It must be a Creator or Business account linked to your Facebook Page; then Reconnect.</div>'}
          <div class="sub-label">Facebook Pages</div>
          ${fb.map(a => accRow(a, 'meta')).join('')}` : '<div class="no-accounts">Nothing connected yet.</div>'}
      </div>
      <div class="int-foot">
        ${S.apps.meta ? `<span class="ok-line">${icon('circle-check', 14)}Meta app saved <button class="btn-link" data-delapp="meta">Replace</button></span>` : '<span></span>'}
        <span class="copyline">Login return address <code id="redir">${esc(S.redirects.meta)}</code>
          <button class="btn btn-ghost btn-icon btn-sm" id="copy-redir" title="Copy" aria-label="Copy the login return address">${icon('copy', 14)}</button></span>
      </div>
    </section>

    <section class="section">
      <div class="section-head"><h2>Posting defaults</h2></div>
      <form class="panel settings" id="sets">
        <div class="set-row"><div><label class="label" for="s-tz">Time zone</label><div class="desc">Times you type and see are in this zone.</div></div>
          <div class="ctl"><input id="s-tz" class="input" name="timezone" value="${esc(s.timezone)}"></div></div>
        <div class="set-row"><div><label class="label" for="s-pd">Clips per day</label><div class="desc">How many clips “Plan for me” puts on each platform per day.</div></div>
          <div class="ctl"><input id="s-pd" class="input num" name="per_day" type="number" min="1" max="10" value="${s.per_day}"></div></div>
        <div class="set-row"><div><span class="label">Usual times</span><div class="desc">Where “Plan for me” puts each day's first clip.</div></div>
          <div class="ctl"><div class="times">${PLATS.map(p => `<label>${NAMES[p]}<input class="input num" type="time" name="time_${p}" value="${esc((s.times[p] || ['18:00'])[0])}"></label>`).join('')}</div></div></div>
        <div class="set-row"><div><span class="label">Posting hours</span><div class="desc">PostKaro puts clips only between these
          times, and skips the night. With 9:00 to 21:00, Spread over 3 days means three days of 12 hours, so 6 clips go
          2 a day. The same for One every, Retry and Resume. Times you type yourself stay as you typed them.</div></div>
          <div class="ctl"><div class="hours"><label class="switch"><input type="checkbox" name="ph_on" ${ph.on ? 'checked' : ''}
              aria-label="Post only in my posting hours"><span class="track"></span>On</label>
            <span class="hours-range"><label>From<input class="input num" type="time" name="ph_from" value="${esc(ph.from)}" required></label>
            <label>To<input class="input num" type="time" name="ph_to" value="${esc(ph.to)}" required></label></span>
            <p id="ph-note" class="ph-note ${hoursNote(ph).warn ? 'warn' : ''}" aria-live="polite">${hoursNoteHTML(hoursNote(ph))}</p></div></div></div>
        <div class="set-row"><div><label class="label" for="s-mc">My channels</label><div class="desc">Videos from these channels get no copyright warning. One per line.</div></div>
          <div class="ctl"><textarea id="s-mc" class="textarea" name="my_channels" rows="3">${esc((s.my_channels || []).join('\n'))}</textarea></div></div>
        <div class="set-row"><div><label class="label" for="s-vis">YouTube visibility</label><div class="desc">Unlisted is handy for a quiet test.</div></div>
          <div class="ctl"><select id="s-vis" class="select" name="youtube_visibility">${['public', 'unlisted', 'private'].map(v => opt(v, s.youtube_visibility, v[0].toUpperCase() + v.slice(1))).join('')}</select></div></div>
        <div class="set-row"><div><label class="label" for="s-kids">Made for kids</label><div class="desc">YouTube asks this for every video.</div></div>
          <div class="ctl"><select id="s-kids" class="select" name="youtube_made_for_kids">${opt('false', String(!!s.youtube_made_for_kids), 'No')}${opt('true', String(!!s.youtube_made_for_kids), 'Yes')}</select></div></div>
        ${catRow(s, yt, opt)}
        <div class="set-row"><div><span class="label">Tell subscribers</span><div class="desc">YouTube notifies subscribers about new Shorts.</div></div>
          <div class="ctl"><label class="switch"><input type="checkbox" name="youtube_notify_subscribers" ${s.youtube_notify_subscribers ? 'checked' : ''} aria-label="Tell subscribers"><span class="track"></span></label></div></div>
        <div class="set-row"><div><span class="label">“Full video” line</span><div class="desc">When the full video is on YouTube, new posts get a line about it, above the hashtags: the link on YouTube (in the description) and Facebook, the channel and the video's title on Instagram, where links can't be tapped.</div></div>
          <div class="ctl"><div class="switches">${PLATS.map(p => `<label class="switch"><input type="checkbox" name="${p}_full_video_line" ${s[p + '_full_video_line'] !== false ? 'checked' : ''} aria-label="Full video line on ${NAMES[p]}"><span class="track"></span>${NAMES[p]}</label>`).join('')}</div></div></div>
        <div class="set-row"><div><span class="label">Instagram: lighter copy of big clips</span><div class="desc">Clips over 20 MB go to Instagram as a copy of about 16 MB. Meta's upload server often drops big files; Instagram makes every Reel smaller anyway. YouTube and Facebook always get the original.</div></div>
          <div class="ctl"><label class="switch"><input type="checkbox" name="ig_light" ${s.ig_light !== false ? 'checked' : ''} aria-label="Send Instagram a lighter copy of big clips"><span class="track"></span></label></div></div>
        <div class="set-row"><div><label class="label" for="s-late">Instagram, if this computer was off</label><div class="desc">Instagram can't schedule by itself, so PostKaro publishes at the time.</div></div>
          <div class="ctl"><select id="s-late" class="select" name="late">${opt('ask', s.late, 'Ask me')}${opt('post', s.late, 'Post it when the computer is back on')}</select></div></div>
        <div class="set-foot"><button class="btn btn-primary" id="sets-save">Save changes</button></div>
      </form>
    </section>`;
  wireAccounts();
}

function wireAccounts() {
  const gsave = $('#gsave');
  if (gsave) {
    $('#gfile').onchange = async e => { $('#gjson').value = await e.target.files[0].text(); };
    gsave.onclick = async () => {
      try { await busy(gsave, () => api('/apps/google', 'POST', {client: $('#gjson').value})); toast('Google app saved.', 'ok'); accountsPage(); }
      catch (e) { toast(e.message, 'bad'); }
    };
  }
  const msave = $('#msave');
  if (msave) msave.onclick = async () => {
    try { await busy(msave, () => api('/apps/meta', 'POST', {app_id: $('#mid').value, app_secret: $('#msecret').value})); toast('Meta app saved.', 'ok'); accountsPage(); }
    catch (e) { toast(e.message, 'bad'); }
  };
  $$('[data-delapp]').forEach(b => b.onclick = async () => {
    if (!await confirmDialog({title: 'Replace this app?', ok: 'Forget app', danger: true,
      body: 'PostKaro forgets this app\'s ID and secret, so you can save new ones. Connected accounts keep working until you reconnect.'})) return;
    try { await api('/apps/' + b.dataset.delapp, 'DELETE'); accountsPage(); } catch (e) { toast(e.message, 'bad'); }
  });
  $$('[data-connect]').forEach(b => b.onclick = () => connect(b.dataset.connect, b));
  const acct = (attr, action, ask) => $$(`[data-${attr}]`).forEach(b => b.onclick = async () => {
    const [p, ...rest] = b.dataset[attr].split('|');
    const id = rest.join('|');
    if (ask && !await confirmDialog(ask)) return;
    try {
      await busy(b, () => api(`/account/${p}/${encodeURIComponent(id)}/${action}`, 'POST', {}));
      if (action === 'check') toast('Connection checked.', 'ok');
      accountsPage();
    } catch (e) { toast(e.message, 'bad'); }
  });
  acct('check', 'check');
  acct('activate', 'activate');
  acct('disconnect', 'disconnect', {title: 'Disconnect this account?', ok: 'Disconnect', danger: true,
    body: 'PostKaro forgets its login and asks the platform to cancel its access. Scheduled posts for it fail until you connect again.'});
  $('#copy-redir').onclick = async () => {
    try { await navigator.clipboard.writeText($('#redir').textContent); toast('Copied.', 'ok'); }
    catch { getSelection().selectAllChildren($('#redir')); toast('Selected: press Ctrl+C to copy.'); }
  };
  $('#s-cat').onchange = e => $$('[data-same]').forEach(o => { o.textContent = `Same as default (${catName(e.target.value)})`; });
  const sets = $('#sets');
  const phNow = () => ({on: sets.ph_on.checked, from: sets.ph_from.value, to: sets.ph_to.value});
  ['ph_on', 'ph_from', 'ph_to'].forEach(name => sets[name].addEventListener('input', () => {
    const note = hoursNote(phNow());
    $('#ph-note').classList.toggle('warn', !!note.warn);
    $('#ph-note').innerHTML = hoursNoteHTML(note);
  }));
  sets.onsubmit = async e => {
    e.preventDefault();
    const f = new FormData(e.target);
    const body = {
      timezone: f.get('timezone').trim(), per_day: Number(f.get('per_day')) || 1,
      times: Object.fromEntries(PLATS.map(p => [p, [f.get('time_' + p) || '18:00']])),
      my_channels: f.get('my_channels').split('\n').map(x => x.trim()).filter(Boolean),
      youtube_made_for_kids: f.get('youtube_made_for_kids') === 'true',
      youtube_visibility: f.get('youtube_visibility'), youtube_category: f.get('youtube_category'),
      ...($$('[data-ytcat]').length ? {youtube_categories: Object.fromEntries($$('[data-ytcat]').map(x => [x.dataset.ytcat, x.value]))} : {}),
      youtube_notify_subscribers: f.get('youtube_notify_subscribers') === 'on',
      ...Object.fromEntries(PLATS.map(p => [p + '_full_video_line', f.get(p + '_full_video_line') === 'on'])), late: f.get('late'),
      ig_light: f.get('ig_light') === 'on',
      posting_hours: {on: f.get('ph_on') === 'on', from: f.get('ph_from'), to: f.get('ph_to')},
    };
    // 0.20.1: when the posting hours change, the toast says them in words, and that posts already scheduled stay put
    const was = S.settings.posting_hours || {}, ph = body.posting_hours;
    const moved = !!was.on !== ph.on || (ph.on && (was.from !== ph.from || was.to !== ph.to));
    try {
      await busy($('#sets-save'), () => api('/settings', 'PUT', body));
      if (moved) toast(`Saved. ${hoursNote(ph).text}${ph.on ? ' Posts already scheduled keep their times: to move them, '
                       + 'press Hold, then Resume and pick Move them.' : ''}`, 'ok', 15000);
      else toast('Saved.', 'ok');
      loadState();
    } catch (err) { toast(err.message, 'bad'); }
  };
}

async function connect(name, btn) {
  const before = JSON.stringify(S.accounts);
  try {
    const r = await busy(btn, () => api('/connect/' + name, 'POST', {}));
    window.open(r.url, '_blank', 'noopener');
    toast('Finish the login in the new tab. This page updates by itself.', 'info', 10000);
    for (let i = 0; i < 90; i++) {                        // up to 3 minutes
      await new Promise(res => setTimeout(res, 2000));
      await loadState();
      if (JSON.stringify(S.accounts) !== before) { accountsPage(); toast('Connected.', 'ok'); return; }
      if (location.hash !== '#/accounts') return;
    }
  } catch (e) { toast(e.message, 'bad'); }
}

// ---------------------------------------------------------------- start

(async () => {
  try { await loadState(); } catch (e) {
    $('#main').innerHTML = `<div class="notice warn">${icon('circle-alert')}<span>${esc(e.message)}</span></div>`;
    return;
  }
  route();
  setInterval(() => loadState().catch(() => {}), 30000);
})();

// ---------------------------------------------------------------- Studio (0.9): fix a clip, render only it again

async function studioHome() {
  const list = await api('/studio');
  pagerDraw.studio = {draw: studioHome, top: '.studio-group'};
  $('#main').innerHTML = `
    <div class="page-head"><div><h1>Studio</h1>
      <p class="lead">Fix a finished clip by clicking: move its start or end, correct a caption word, change the
        framing, switch an emoji or a sound off. Only that clip is made again; your posts keep their texts.</p></div></div>
    ${list.length ? pageItems('studio', 'studio', list).map(b => `
      <section class="section studio-group">
        <div class="section-head"><h2>${esc(b.title)} <span class="count-label">${b.clips.length}</span></h2>
          <a class="link" href="#/post/${b.id}">Posts</a></div>
        <div class="studio-grid">${b.clips.map(c => `
          <a class="studio-tile" href="#/studio/${c.id}">
            <img class="studio-thumb" src="${c.thumb}" alt="" loading="lazy" onerror="this.replaceWith(Object.assign(document.createElement('span'), {className: 'studio-thumb'}))">
            <span class="studio-tile-text"><span class="num">#${c.no}</span> ${esc(c.title)}<small class="num">${fmtDur(c.duration)}</small></span>
          </a>`).join('')}</div>
      </section>`).join('') + pagerHTML('studio', 'studio', list.length, 'Videos')
    : `<div class="empty"><h2>Nothing to fix yet</h2>
        <p>Videos added from a ClipKaro project folder show up here (ClipKaro v2.10 or newer).</p></div>`}`;
}

let ST = null;          // the open clip: {info, ch: pending changes}

function fmtClock(sec) {                                 // 5437.03 -> "1:30:37"
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
  return (h ? `${h}:${String(m).padStart(2, '0')}` : `${m}`) + ':' + String(s).padStart(2, '0');
}

const EMOJI_PICK = ['😂', '🤣', '😱', '🤯', '💀', '🔥', '💥', '😭', '👀', '😎', '🤡', '💸', '🏆', '🙏', '❤️', '🤔'];

function newChanges() { return {words: {}, cuts: [], adds: [], emojiAdd: [], sfxAdd: []}; }

function stChanges() {                                   // the pending changes as ClipKaro takes them
  const c = ST.ch, out = {};
  if (c.start != null) out.start = c.start;
  if (c.end != null) out.end = c.end;
  if (c.framing) out.framing = c.framing;
  const words = Object.entries(c.words).map(([i, v]) => ({i: +i, ...v}));
  if (words.length) out.words = words;
  if (c.emoji) out.emoji_off = [...c.emoji];
  if (c.moods) out.moods_off = [...c.moods];
  if (c.whooshes != null) out.whooshes = c.whooshes;
  if (c.order) out.order = c.order;                      // hook first (ClipKaro v2.18): 'normal' or 'hook'
  if (c.broll) out.broll_off = [...c.broll];
  if (c.decor) out.decor_off = [...c.decor];               // added things (ClipKaro, decorated clips)
  if (c.cuts.length) out.cut = c.cuts.map(x => [x.a, x.b]);
  if (c.adds.length) out.add = c.adds.map(x => [x.a, x.b]);
  if (c.emojiAdd.length) out.emoji_add = c.emojiAdd.map(x => [x.word, x.char, x.at]);
  if (c.sfxAdd.length) out.sfx_add = c.sfxAdd.map(x => [x.at, x.mood]);
  return out;
}

function stCount() {
  const c = stChanges();
  return (c.start != null) + (c.end != null) + !!c.framing + (c.words || []).length + (c.whooshes != null) + !!c.order
    + (c.emoji_off ? 1 : 0) + (c.moods_off ? 1 : 0) + (c.broll_off ? 1 : 0) + (c.decor_off ? 1 : 0) + (c.cut || []).length + (c.add || []).length
    + (c.emoji_add || []).length + (c.sfx_add || []).length;
}

async function studioClip(cid) {
  $('#main').innerHTML = `<p class="muted">${icon('loader-circle', 16, 'spin')} Reading the clip from ClipKaro…</p>`;
  const info = await api('/studio/clip/' + cid);
  ST = {info, ch: newChanges(), sel: null, mom: {lines: [], label: '', first: null, last: null}};
  studioDraw();
  if (info.job) studioFollow(info.job);
}

function allWords() { return ST.info.pieces_words.flatMap(p => p.lines.flatMap(l => l.words)); }
function cutOf(w) { return ST.ch.cuts.find(x => w.s >= x.a - 0.01 && w.e <= x.b + 0.01); }
function quote(ws) {                                     // "first words … last words" of a stretch
  const t = ws.map(w => w.text || w.w);
  return t.length <= 6 ? t.join(' ') : `${t.slice(0, 3).join(' ')} … ${t.slice(-2).join(' ')}`;
}

function studioDraw() {
  const d = ST.info, c = ST.ch;
  const live = d.posts.filter(p => p.state === 'live').map(p => NAMES[p.platform]);
  const up = d.posts.filter(p => ['uploading', 'processing', 'waiting', 'publishing'].includes(p.state)).map(p => NAMES[p.platform]);
  const start = c.start ?? d.start, end = c.end ?? d.end;
  const first = d.edges.start.find(w => w.s >= start - 0.05), last = [...d.edges.end].reverse().find(w => w.e <= end + 0.05);
  const edge = (list, kind) => list.map(w => {
    const inside = kind === 'start' ? w.s >= start - 0.05 : w.e <= end + 0.05;
    const here = w === (kind === 'start' ? first : last);
    return `<button type="button" class="word ${inside ? 'in' : 'out'} ${here ? 'here' : ''}" data-edge="${kind}"
      data-t="${kind === 'start' ? w.s : w.e}" title="${kind === 'start' ? 'Start here' : 'End after this word'} (${fmtClock(kind === 'start' ? w.s : w.e)})">${esc(w.w)}</button>`;
  }).join(' ');
  const chip = w => {
    const fix = c.words[w.i], cut = cutOf(w), sel = ST.sel && ST.sel.i === w.i;
    const em = c.emojiAdd.find(x => Math.abs(x.at - w.s) < 0.02), snd = c.sfxAdd.find(x => Math.abs(x.at - w.s) < 0.02);
    const shown = w.text || w.w;
    const label = fix ? (fix.hide ? `<s>${esc(shown)}</s>` : fix.show ? esc(w.w) : `<s>${esc(shown)}</s> ${esc(fix.text)}`) : esc(shown);
    const cls = ['word', 'cap', w.hidden && !fix?.show ? 'out' : '', fix ? 'changed' : '', cut ? 'cutout' : '', sel ? 'here' : ''].join(' ');
    return `<button type="button" class="${cls}" data-w="${w.i}" title="${w.hidden ? 'No caption now. ' : ''}Click for: fix, emoji, sound, cut out">${label}${em ? ` <span class="badge-em">${esc(em.char)}</span>` : ''}${snd ? ` <span class="badge-snd">♪ ${esc(snd.mood)}</span>` : ''}</button>`;
  };
  const emojiOff = c.emoji ?? new Set(d.emoji.filter(e => !e.on).map(e => e.word));
  const moodOff = c.moods ?? new Set(d.moods.filter(m => !m.on).map(m => m.t));
  const whoosh = c.whooshes ?? d.whooshes;
  const hookNow = !!d.order && d.order !== 'plain';      // the clip opens on a hook said later (ClipKaro v2.18)
  const hookOn = c.order ? c.order === 'hook' : hookNow;
  const brollOff = c.broll ?? new Set((d.broll || []).filter(b => !b.on).map(b => b.i));
  const decorOff = c.decor ?? new Set((d.decor || []).filter(x => !x.on).map(x => x.i));
  const FR = {auto: 'Automatic', left: 'Left person', right: 'Right person', center: 'Centre', split: 'Both people', full: 'Whole picture'};
  const n = stCount();
  const mom = ST.mom;
  const inClip = w => d.ranges.some(([a, b]) => w.s >= a - 0.05 && w.s < b);
  const momChip = (w, k) => {
    const lo = mom.first && mom.last ? Math.min(mom.first.k, mom.last.k) : mom.first?.k, hi = mom.first && mom.last ? Math.max(mom.first.k, mom.last.k) : mom.first?.k;
    const picked = lo != null && k >= lo && k <= hi;
    return `<button type="button" class="word ${inClip(w) ? 'incl' : ''} ${picked ? 'here' : ''}" data-mw="${k}"
      title="${inClip(w) ? 'Already in the clip' : 'Click the first and the last word of the moment'}">${esc(w.w)}</button>`;
  };
  let mk = 0;
  const momFlat = mom.lines.flatMap(l => l.words);
  // where the clip comes from in the video: its earliest to its latest second (a hook-first clip opens on a later line)
  const span = (d.ranges || []).length ? [Math.min(...d.ranges.map(r => r[0])), Math.max(...d.ranges.map(r => r[1]))]
                                      : [d.start, d.end];
  $('#main').innerHTML = `
    <div class="sticky-head">
      <a class="back" href="#/post/${d.batch_id}">${icon('arrow-left', 14)}${esc(d.video_title)}</a>
      <div class="page-head"><div style="min-width:0"><h1><span class="num">#${d.no}</span> ${esc(d.title)}</h1>
        <div class="meta"><span class="num">${fmtDur(d.duration)}</span><span>${d.pieces} piece${d.pieces === 1 ? '' : 's'}</span>
          <span>in the video ${fmtClock(span[0])}–${fmtClock(span[1])}</span></div></div>
        <div class="actions">
          ${d.can_undo ? `<button class="btn" id="st-undo" title="Put the clip back as it was before the last change">${icon('undo-2', 16)}Undo last change</button>` : ''}
          <button class="btn btn-primary" id="st-go" ${n ? '' : 'disabled'}>${icon('refresh-cw', 16)}Make the clip again${n ? ` <span class="num">(${n})</span>` : ''}</button>
        </div></div>
    </div>
    ${up.length ? `<div class="notice warn">${icon('triangle-alert')}<span>Already uploaded to <b>${up.join(', ')}</b>, not live yet.
      To change this clip, cancel that post first (Queue), then schedule it again.</span></div>` : ''}
    ${live.length ? `<div class="notice">${icon('info')}<span>Live on ${live.join(', ')}: that post stays as it is. A fixed
      clip can be scheduled again.</span></div>` : ''}
    <div id="st-job"></div>
    <div class="studio">
      <div class="studio-video">${d.edited ? `<video id="st-video" src="/media/clip/${d.clip_id}?v=${Math.floor(d.updated || 0)}"
        poster="/media/thumb/${d.clip_id}?v=${Math.floor(d.updated || 0)}" controls playsinline preload="metadata"
        aria-label="Clip ${d.no}"></video>` : '<div class="gone">Not edited yet</div>'}</div>
      <div class="studio-tools">
        <section class="panel studio-panel">
          <h2>Start</h2>
          <p class="hint">Click the word the clip should start on. Grey words are before the clip.</p>
          <div class="words">${edge(d.edges.start, 'start')}</div>
          ${c.start != null ? `<p class="studio-change">${icon('check', 14)}Starts ${c.start < d.start ? 'earlier' : 'later'} by ${Math.abs(c.start - d.start).toFixed(1)} s
            <button type="button" class="btn-link" data-reset="start">Keep the old start</button></p>` : ''}
          <h2>End</h2>
          <p class="hint">Click the last word the clip should keep. Grey words are after the clip.</p>
          <div class="words">${edge(d.edges.end, 'end')}</div>
          ${c.end != null ? `<p class="studio-change">${icon('check', 14)}Ends ${c.end > d.end ? 'later' : 'earlier'} by ${Math.abs(c.end - d.end).toFixed(1)} s
            <button type="button" class="btn-link" data-reset="end">Keep the old end</button></p>` : ''}
          ${hookNow || d.can_hook_order ? `<h2>Hook first</h2>
          <p class="hint">${hookNow ? `The clip opens on a line said later (${esc(d.order_label)}), then goes back.`
            : 'The clip opened on a line said later before you switched it off.'} Off plays it in the order it was said.</p>
          <div class="toggles"><label class="switch"><input type="checkbox" id="st-hook" ${hookOn ? 'checked' : ''}>
            <span class="track"></span><span>Open on the hook</span></label></div>` : ''}
        </section>
        <section class="panel studio-panel" id="st-words">
          <h2>Words</h2>
          <p class="hint">Every word of the clip. Click one to fix it, put an emoji or a sound on it, or cut a part out.
            Faded words have no caption. The sound never changes.</p>
          ${ST.sel ? `<div class="notice warn studio-sel">${icon('info')}<span>Cutting out from “${esc(ST.sel.text || ST.sel.w)}”:
            now click the <b>last</b> word to cut out.</span><button type="button" class="btn btn-sm" id="sel-cancel">Cancel</button></div>` : ''}
          ${d.pieces_words.map((p, k) => `${d.pieces_words.length > 1 ? `<div class="piece-head">Piece ${k + 1} <span class="faint num">${fmtClock(p.a)}</span></div>` : ''}
            <div class="caps">${p.lines.map(l => `<div class="cap-row"><span class="num faint">${l.t != null ? l.t.toFixed(1) : ''}</span>
              <span class="words">${l.words.map(chip).join(' ')}</span></div>`).join('')}</div>`).join('')}
          ${c.cuts.length ? `<ul class="studio-list">${c.cuts.map((x, k) => `<li>${icon('x', 14)}Cut out: “${esc(x.label)}” <span class="num faint">${(x.b - x.a).toFixed(1)} s</span>
            <button type="button" class="btn-link" data-uncut="${k}">Keep it</button></li>`).join('')}</ul>` : ''}
        </section>
        <section class="panel studio-panel">
          <h2>Add a moment</h2>
          <p class="hint">Find words said anywhere in the video, or look just before or after the clip. Click the first and the
            last word of the moment, then <b>Add</b>. It plays in its place in time (before, between or after the clip's pieces).</p>
          <form class="studio-find" id="mom-find"><input id="mom-q" class="input" placeholder="Words said in the video" autocomplete="off"
            spellcheck="false" value="${esc(mom.q || '')}"><button class="btn">${icon('scan-eye', 16)}Find</button></form>
          <div class="studio-find-more"><button type="button" class="btn btn-sm" data-mom="before">The 2 minutes before the clip</button>
            <button type="button" class="btn btn-sm" data-mom="after">The 2 minutes after the clip</button></div>
          ${mom.label ? `<p class="hint">${esc(mom.label)}</p>` : ''}
          ${mom.lines.length ? `<div class="caps studio-results">${mom.lines.map(l => `<div class="cap-row"><span class="num faint">${fmtClock(l.s)}</span>
            <span class="words">${l.words.map(w => momChip(w, mk++)).join(' ')}</span></div>`).join('')}</div>` : ''}
          ${mom.first ? `<div class="studio-change">${icon('check', 14)}“${esc(quote(momFlat.slice(Math.min(mom.first.k, (mom.last || mom.first).k), Math.max(mom.first.k, (mom.last || mom.first).k) + 1)))}”
            <button type="button" class="btn btn-sm btn-primary" id="mom-add" ${mom.last ? '' : 'disabled'}>${icon('plus', 14)}Add this moment</button>
            <button type="button" class="btn-link" id="mom-clear">Clear</button></div>` : ''}
          ${c.adds.length ? `<ul class="studio-list">${c.adds.map((x, k) => `<li>${icon('plus', 14)}Added: “${esc(x.label)}” <span class="num faint">${fmtClock(x.a)}, ${(x.b - x.a).toFixed(1)} s</span>
            <button type="button" class="btn-link" data-unadd="${k}">Remove</button></li>`).join('')}</ul>` : ''}
        </section>
        ${d.framings.length ? `<section class="panel studio-panel">
          <h2>Framing</h2>
          <p class="hint">Who the whole clip shows.${d.framing === 'custom' ? ' Now: set moment by moment by Claude.' : ''}</p>
          <div class="seg" role="group" aria-label="Framing">${d.framings.map(f =>
            `<button type="button" data-framing="${f}" aria-pressed="${(c.framing || d.framing) === f}">${FR[f]}</button>`).join('')}</div>
        </section>` : ''}
        <section class="panel studio-panel">
          <h2>Emojis and sounds</h2>
          <p class="hint">Add your own on a word: click it under Words. At most 3 emojis show in a clip.</p>
          ${d.emoji.length ? `<div class="toggles">${d.emoji.map(e => `<label class="switch"><input type="checkbox" data-emoji="${esc(e.word)}"
            ${emojiOff.has(e.word) ? '' : 'checked'}><span class="track"></span><span>${esc(e.char)} on “${esc(e.word)}”</span></label>`).join('')}</div>` : ''}
          ${d.moods.length ? `<div class="toggles">${d.moods.map(m => `<label class="switch"><input type="checkbox" data-mood="${m.t}"
            ${moodOff.has(m.t) ? '' : 'checked'}><span class="track"></span><span>${esc(m.mood)} sound${m.clip_t != null ? ` at ${m.clip_t.toFixed(1)} s` : ''}</span></label>`).join('')}</div>` : ''}
          ${c.emojiAdd.length || c.sfxAdd.length ? `<ul class="studio-list">
            ${c.emojiAdd.map((x, k) => `<li>${icon('plus', 14)}${esc(x.char)} on “${esc(x.word)}”<button type="button" class="btn-link" data-unemoji="${k}">Remove</button></li>`).join('')}
            ${c.sfxAdd.map((x, k) => `<li>${icon('plus', 14)}${esc(x.mood)} sound on “${esc(x.word)}”<button type="button" class="btn-link" data-unsfx="${k}">Remove</button></li>`).join('')}</ul>` : ''}
          <div class="toggles"><label class="switch"><input type="checkbox" id="st-whoosh" ${whoosh ? 'checked' : ''}>
            <span class="track"></span><span>Whooshes on the zooms</span></label></div>
        </section>
        ${(d.broll || []).length ? `<section class="panel studio-panel">
          <h2>B-roll</h2>
          <p class="hint">Pictures and trailer pieces over the speaker. Switch one off to show the speaker there again
            (for example after a copyright claim on a trailer piece).</p>
          <div class="toggles">${d.broll.map(b => `<label class="switch"><input type="checkbox" data-broll="${b.i}"
            ${brollOff.has(b.i) ? '' : 'checked'}><span class="track"></span><span>${esc(b.what)}${b.clip_t != null ? ` at ${b.clip_t.toFixed(1)} s` : ''}
            <span class="faint">${esc(b.credit)}</span></span></label>`).join('')}</div>
        </section>` : ''}
        ${(d.decor || []).length ? `<section class="panel studio-panel">
          <h2>Added things</h2>
          <p class="hint">What ClipKaro added to this clip: a meme, your face large, a frozen or grey moment, a
            drawn joke. Switch one off to leave it out.</p>
          <div class="toggles">${d.decor.map(x => `<label class="switch"><input type="checkbox" data-decor="${x.i}"
            ${decorOff.has(x.i) ? '' : 'checked'}><span class="track"></span><span>${esc(x.what)}${x.clip_t != null ? ` at ${x.clip_t.toFixed(1)} s` : ''}</span></label>`).join('')}</div>
        </section>` : ''}
      </div>
    </div>`;
  $('#st-go').onclick = () => studioRun(false);
  if ($('#st-undo')) $('#st-undo').onclick = async () => {
    if (await confirmDialog({title: 'Undo the last change?', body: 'The clip goes back to how it was before it, and is made again.', ok: 'Undo'}))
      studioRun(true);
  };
  $$('[data-edge]').forEach(b => b.onclick = () => {
    const t = +b.dataset.t, k = b.dataset.edge;
    ST.ch[k] = Math.abs(t - d[k]) < 0.05 ? null : t;
    studioDraw();
  });
  $$('[data-reset]').forEach(b => b.onclick = () => { ST.ch[b.dataset.reset] = null; studioDraw(); });
  const byI = Object.fromEntries(allWords().map(w => [w.i, w]));
  $$('[data-w]').forEach(b => b.onclick = () => {
    const w = byI[b.dataset.w];
    if (ST.sel) {                                         // the second click of "cut out from here"
      const ws = allWords(), i0 = ws.indexOf(ST.sel), i1 = ws.indexOf(w), lo = Math.min(i0, i1), hi = Math.max(i0, i1);
      const span = ws.slice(lo, hi + 1);
      c.cuts.push({a: span[0].s, b: span[span.length - 1].e, label: quote(span)});
      ST.sel = null;
      return studioDraw();
    }
    studioWord(w);
  });
  if ($('#sel-cancel')) $('#sel-cancel').onclick = () => { ST.sel = null; studioDraw(); };
  $$('[data-uncut]').forEach(b => b.onclick = () => { c.cuts.splice(+b.dataset.uncut, 1); studioDraw(); });
  $$('[data-unadd]').forEach(b => b.onclick = () => { c.adds.splice(+b.dataset.unadd, 1); studioDraw(); });
  $$('[data-unemoji]').forEach(b => b.onclick = () => { c.emojiAdd.splice(+b.dataset.unemoji, 1); studioDraw(); });
  $$('[data-unsfx]').forEach(b => b.onclick = () => { c.sfxAdd.splice(+b.dataset.unsfx, 1); studioDraw(); });
  $$('[data-framing]').forEach(b => b.onclick = () => { ST.ch.framing = b.dataset.framing === d.framing ? null : b.dataset.framing; studioDraw(); });
  $$('[data-emoji]').forEach(i => i.onchange = () => {
    const off = new Set(emojiOff);
    if (i.checked) off.delete(i.dataset.emoji); else off.add(i.dataset.emoji);
    ST.ch.emoji = off; studioDraw();
  });
  $$('[data-mood]').forEach(i => i.onchange = () => {
    const off = new Set(moodOff), t = +i.dataset.mood;
    if (i.checked) off.delete(t); else off.add(t);
    ST.ch.moods = off; studioDraw();
  });
  $$('[data-broll]').forEach(i => i.onchange = () => {
    const off = new Set(brollOff), k = +i.dataset.broll;
    if (i.checked) off.delete(k); else off.add(k);
    const was = new Set((d.broll || []).filter(b => !b.on).map(b => b.i));
    ST.ch.broll = off.size === was.size && [...off].every(x => was.has(x)) ? null : off;
    studioDraw();
  });
  $$('[data-decor]').forEach(i => i.onchange = () => {
    const off = new Set(decorOff), k = +i.dataset.decor;
    if (i.checked) off.delete(k); else off.add(k);
    const was = new Set((d.decor || []).filter(x => !x.on).map(x => x.i));
    ST.ch.decor = off.size === was.size && [...off].every(x => was.has(x)) ? null : off;
    studioDraw();
  });
  const hk = $('#st-hook');
  if (hk) hk.onchange = e => { ST.ch.order = e.target.checked === hookNow ? null : (e.target.checked ? 'hook' : 'normal'); studioDraw(); };
  $('#st-whoosh').onchange = e => { ST.ch.whooshes = e.target.checked === d.whooshes ? null : e.target.checked; studioDraw(); };
  // Add a moment
  $('#mom-find').onsubmit = async e => {
    e.preventDefault();
    const q = $('#mom-q').value.trim();
    if (!q) return $('#mom-q').focus();
    await momentLoad(`?q=${encodeURIComponent(q)}`, q, l => l.length ? `${l.length} line${l.length === 1 ? '' : 's'} say “${q}”${l.length >= 25 ? ' (the first 25)' : ''}.` : `Nothing says “${q}”. Try fewer words.`);
  };
  $$('[data-mom]').forEach(b => b.onclick = () => {
    const before = b.dataset.mom === 'before', a = before ? Math.max(0, d.start - 120) : d.end, z = before ? d.start : d.end + 120;
    momentLoad(`?from=${a}&to=${z}`, '', () => before ? 'The 2 minutes before the clip:' : 'The 2 minutes after the clip:');
  });
  $$('[data-mw]').forEach(b => b.onclick = () => {
    const k = +b.dataset.mw;
    if (!mom.first || mom.last) { mom.first = {k}; mom.last = null; } else mom.last = {k};
    studioDraw();
  });
  if ($('#mom-clear')) $('#mom-clear').onclick = () => { mom.first = mom.last = null; studioDraw(); };
  if ($('#mom-add')) $('#mom-add').onclick = () => {
    const lo = Math.min(mom.first.k, mom.last.k), hi = Math.max(mom.first.k, mom.last.k), span = momFlat.slice(lo, hi + 1);
    const a = span[0].s, b = span[span.length - 1].e;
    if (b - a < 1) return toast('A moment must be at least 1 second long: pick a few more words.', 'bad');
    c.adds.push({a, b, label: quote(span)});
    mom.first = mom.last = null;
    studioDraw();
  };
}

async function momentLoad(query, q, say) {
  try {
    const r = await api(`/studio/clip/${ST.info.clip_id}/lines${query}`);
    ST.mom = {lines: r.lines, label: say(r.lines), first: null, last: null, q};
    studioDraw();
    $('#mom-q')?.closest('section')?.scrollIntoView({block: 'start'});
  } catch (e) { toast(e.message, 'bad'); }
}

function studioWord(w) {                                 // one word: fix it, emoji, sound, or cut out from here
  const c = ST.ch, cur = c.words[w.i], shown = w.text || w.w, moods = ST.info.moods_available;
  dialog(`<div class="modal-body studio-menu"><h2 id="modal-title">“${esc(shown)}”</h2>
      <section><h3>Its caption</h3>
        <div class="studio-fix"><input id="st-word" class="input" value="${esc(cur?.text ?? shown)}" autocomplete="off" spellcheck="false" autofocus>
          <button type="submit" class="btn btn-primary">Use it</button></div>
        ${w.hidden ? `<label class="switch"><input type="checkbox" id="st-show" ${cur?.show ? 'checked' : ''}><span class="track"></span>
          <span>Show a caption for it (now it has none)</span></label>`
        : `<label class="switch"><input type="checkbox" id="st-hide" ${cur?.hide ? 'checked' : ''}><span class="track"></span>
          <span>No caption for this word (the sound stays)</span></label>`}</section>
      <section><h3>An emoji on it</h3><div class="emoji-pick">${EMOJI_PICK.map(e => `<button type="button" class="btn btn-sm" data-em="${e}">${e}</button>`).join('')}
        <input id="st-em" class="input input-sm" placeholder="or any emoji" maxlength="8" autocomplete="off"></div></section>
      ${moods.length ? `<section><h3>A sound on it</h3><div class="emoji-pick">${moods.map(m => `<button type="button" class="btn btn-sm" data-snd="${esc(m.mood)}">${esc(m.mood)}</button>`).join('')}</div></section>` : ''}
      <section><h3>Cut a part out</h3><button type="button" class="btn" id="st-cutfrom">${icon('x', 15)}Cut out from here…</button>
        <span class="hint">then click the last word to cut out</span></section></div>
    <div class="modal-foot"><button type="button" class="btn" data-cancel>Close</button></div>`,
  () => {
    const t = $('#st-word').value.trim(), hide = $('#st-hide')?.checked, show = $('#st-show')?.checked;
    if (hide) c.words[w.i] = {hide: true};
    else if (show) c.words[w.i] = {show: true};
    else if (!t || t === shown) delete c.words[w.i];
    else c.words[w.i] = {text: t};
    studioDraw();
  });
  const close = () => $('#modal').close();
  const addEmoji = ch => {
    c.emojiAdd = c.emojiAdd.filter(x => x.word !== w.w);
    c.emojiAdd.push({word: w.w, char: ch, at: w.s});
    close(); studioDraw();
  };
  $$('[data-em]', $('#modal')).forEach(b => b.onclick = () => addEmoji(b.dataset.em));
  $('#st-em').onkeydown = e => { if (e.key === 'Enter' && e.target.value.trim()) { e.preventDefault(); addEmoji(e.target.value.trim()); } };
  $$('[data-snd]', $('#modal')).forEach(b => b.onclick = () => {
    c.sfxAdd = c.sfxAdd.filter(x => Math.abs(x.at - w.s) > 0.02);
    c.sfxAdd.push({at: w.s, mood: b.dataset.snd, word: shown});
    close(); studioDraw();
  });
  $('#st-cutfrom').onclick = () => { ST.sel = w; close(); studioDraw(); $('#st-words')?.scrollIntoView({block: 'start'}); };
  setTimeout(() => $('#st-word')?.select(), 50);
}

async function studioRun(undo) {
  const d = ST.info;
  try {
    const r = undo ? await api(`/studio/clip/${d.clip_id}/undo`, 'POST', {})
                   : await api(`/studio/clip/${d.clip_id}/apply`, 'POST', {changes: stChanges()});
    studioFollow(r.job);
  } catch (e) { toast(e.message, 'bad'); }
}

const ST_STEPS = ['saved', 'cut', 'edit', 'check', 'landscape copy'];
function studioFollow(jid) {
  const box = $('#st-job');
  if ($('#st-go')) $('#st-go').disabled = true;
  clearInterval(timer);
  const tick = async () => {
    let j;
    try { j = await api('/studio/job/' + jid); } catch (e) { clearInterval(timer); return toast(e.message, 'bad'); }
    if (!location.hash.startsWith('#/studio/')) return clearInterval(timer);
    const done = j.steps.map(s => s.split(' ')[0] === 'saved' || s.startsWith('put') ? 'saved' : s);
    box.innerHTML = `<div class="panel studio-job ${j.state}">
      <h2>${j.state === 'running' ? `${icon('loader-circle', 18, 'spin')} Making clip #${ST.info.no} again… <span class="num faint">${j.seconds} s</span>`
        : j.state === 'done' ? `${icon('circle-check', 18)} Done in ${j.seconds} s` : `${icon('circle-x', 18)} It didn't work`}</h2>
      <ol class="steps">${ST_STEPS.filter(s => s !== 'landscape copy' || done.includes(s)).map(s => {
        const k = done.indexOf(s), cur = j.state === 'running' && k === done.length - 1;
        return `<li class="${k >= 0 ? (cur ? 'now' : 'ok') : ''}">${k >= 0 && !cur ? icon('check', 14) : ''}${{saved: 'Changes saved', cut: 'Cut', edit: 'Edit (captions, sounds)', check: 'Quality check', 'landscape copy': 'Landscape copy'}[s]}</li>`;
      }).join('')}</ol>
      ${j.state === 'failed' ? `<p class="studio-failed">ClipKaro stopped before clip #${ST.info.no} was made again. Try
        <b>Make the clip again</b> once more, or change what you picked; if it stops again, open a ClipKaro chat with the message below.</p>
        <details class="disclose"><summary>${icon('chevron-right', 14)}ClipKaro's own message</summary>
        <pre class="studio-log">${esc(j.lines.join('\n'))}</pre></details>` : ''}</div>`;
    if (j.state !== 'running') {
      clearInterval(timer);
      if (j.state === 'done') {
        toast(`Clip #${ST.info.no} is made again.`, 'ok');
        const info = await api('/studio/clip/' + ST.info.clip_id);
        ST = {info, ch: newChanges(), sel: null, mom: {lines: [], label: '', first: null, last: null}};
        studioDraw();
        $('#st-job').innerHTML = box.innerHTML;
      } else if ($('#st-go')) $('#st-go').disabled = false;
    }
  };
  tick();
  timer = setInterval(tick, 1500);
}
