// 공용 도우미
const $ = (sel, root = document) => root.querySelector(sel);
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'html') el.innerHTML = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...opts });
  if (res.status === 401) { location.href = '/'; throw new Error('로그인이 필요합니다.'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `요청 실패 (${res.status})`);
  return data;
}
const STATUS_CLASS = { '분석 중': 's-run', '검토 대기': 's-wait', '보완 필요': 's-supp', '처리 완료': 's-done', '오류': 's-err' };
function statusBadge(s) { return h('span', { class: `st ${STATUS_CLASS[s] || ''}` }, s); }
const STAGE_NAMES = [['classify', '분류'], ['extract', '추출'], ['investigate', '조회'], ['score', '채점']];
function stepsOf(events, status) {
  const state = {};
  for (const e of events || []) {
    if (e.type === 'stage') state[e.stage] = e.status;
  }
  return h('ul', { class: 'steps', 'aria-label': '처리 단계' },
    STAGE_NAMES.map(([k, name]) => {
      let st = state[k] === 'start' ? 'run' : (state[k] || '');
      if (st === 'run' && status !== '분석 중') st = 'error';
      return h('li', { class: st }, h('span', { class: 'dot' }), name);
    }));
}
function fmtTime(iso) { return iso ? iso.replace('T', ' ').slice(5, 16) : ''; }
async function setupTop() {
  const me = await api('/api/me');
  $('#user-chip').append(h('span', {}, me.nickname), h('span', { class: 'uid' }, `ID ${me.account}`));
  $('#btn-logout').addEventListener('click', async () => { await api('/api/logout', { method: 'POST' }); location.href = '/'; });
  return me;
}
