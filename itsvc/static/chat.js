/* IT 요청 데스크 채팅 화면.
   요청 입력 → 처리 중(단계별 진행) → 결과 확인. 누락된 자산번호는 화면에서 추가해 다시 분석한다. */
(() => {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = (n) => Number(n).toLocaleString('ko-KR');
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const STAGES = [
    ['route', '의도 파악'],
    ['classify', '분류'],
    ['extract', '정보 추출'],
    ['score', '채점'],
    ['reply', '조회와 응답'],
  ];
  const ASSET_RE = /^[A-Za-z]{2,4}-\d{3,5}$/;

  let me = null;
  let busy = false;
  let lastStages = null;
  let sessionUsage = null;

  const thread = $('#thread');
  const input = $('#input');
  const sendBtn = $('#send');
  const resetBtn = $('#btn-reset');

  async function api(path, opts = {}) {
    const res = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...opts });
    if (res.status === 401) {
      location.href = '/';
      throw new Error('로그인이 필요합니다.');
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || '요청에 실패했습니다.');
    return data;
  }

  /* ---------- 간단한 마크다운 ---------- */
  function inline(s) {
    return esc(s).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  }
  function renderMd(text, opts = {}) {
    const lines = String(text || '').replace(/\r/g, '').split('\n');
    let html = '';
    let para = [];
    let inList = false;
    const flush = () => {
      if (para.length) html += `<p>${para.map(inline).join('<br>')}</p>`;
      para = [];
    };
    const closeList = () => {
      if (inList) html += '</ul>';
      inList = false;
    };
    for (const raw of lines) {
      const m = raw.match(/^(\s*)[-*]\s+(.*)$/);
      if (m) {
        flush();
        if (!inList) { html += '<ul>'; inList = true; }
        const depth = Math.min(Math.floor(m[1].length / 2), 3);
        let body = inline(m[2]);
        if (opts.boldLead) {
          const lead = m[2].match(/^([^:：]{1,24})[:：]\s*(.*)$/);
          if (lead) body = `<strong>${esc(lead[1])}</strong> ${inline(lead[2])}`;
        }
        html += `<li style="margin-left:${depth * 16}px">${body}</li>`;
      } else if (!raw.trim()) {
        flush();
        closeList();
      } else {
        closeList();
        para.push(raw.replace(/^#+\s*/, ''));
      }
    }
    flush();
    closeList();
    return html;
  }

  /* ---------- 사용량 ---------- */
  const hitRate = (u) => {
    const total = u.input + u.cache_read + u.cache_write;
    return total ? Math.round((u.cache_read / total) * 100) : 0;
  };
  const usageTag = (u) => {
    if (!u) return '';
    if (u.cache_read > 0) return `<span class="tag cache" title="정적 prefix를 캐시에서 읽은 토큰">캐시 읽기 ${fmt(u.cache_read)}</span>`;
    if (u.cache_write > 0) return `<span class="tag" title="정적 prefix를 캐시에 저장한 토큰">캐시 저장 ${fmt(u.cache_write)}</span>`;
    return '';
  };

  /* ---------- 대화 렌더링 ---------- */
  function scrollBottom() {
    thread.scrollTop = thread.scrollHeight;
  }
  function addEl(html, cls) {
    const el = document.createElement('div');
    el.className = `msg ${cls}`;
    el.innerHTML = html;
    thread.appendChild(el);
    scrollBottom();
    return el;
  }
  function clearEmpty() {
    const e = $('#empty');
    if (e) e.remove();
  }
  function showEmpty() {
    if (thread.children.length) return;
    const el = document.createElement('div');
    el.className = 'empty';
    el.id = 'empty';
    el.innerHTML =
      '<h2>무엇을 도와드릴까요?</h2>' +
      '<p>장애, 권한, 사용법 문의를 보내 주세요. 자산번호를 알려주시면 내 자산의 상태와 알려진 장애를 함께 확인합니다.</p>' +
      `<div class="suggest">${(me.suggestions || []).map((q) => `<button type="button" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div>`;
    thread.appendChild(el);
  }
  const addUser = (text) => addEl(`<div class="bubble-user">${esc(text)}</div>`, 'user');
  const addSystem = (text) => addEl(esc(text), 'system');
  const addError = (text) => addEl(`<div class="bot-body">${esc(text)}</div>`, 'bot error');

  function stepsHtml(stages, toolCalls) {
    const rows = stages.map((s) => {
      const cls = s.skipped ? 'skip' : 'done';
      const time = s.elapsed != null ? `${s.elapsed.toFixed(1)}초` : '';
      let h = `<li class="step ${cls}"><span class="dot"></span><span class="name">${esc(s.label)}</span><span class="sum">${esc(s.summary)} ${usageTag(s.usage)}</span><span class="time">${time}</span></li>`;
      if (s.stage === 'reply') {
        h += (toolCalls || []).map((t) => `<li class="tool-line">↳ ${esc(t.name)}('${esc(t.input.asset_id || '')}') → ${esc(t.summary)}</li>`).join('');
      }
      return h;
    });
    return rows.join('');
  }

  function idForm() {
    const chips = (me.assets || []).map((a) => `<button type="button" class="chip" data-asset="${esc(a.asset_id)}" title="${esc(a.type)} · ${esc(a.model)}">${esc(a.asset_id)}</button>`).join('');
    return '<div class="idform"><div class="label">자산번호가 빠져 있습니다. 추가하면 다시 분석합니다.</div>' +
      `<div class="row">${chips}</div>` +
      '<form data-idform><input type="text" name="asset" placeholder="예: NB-0392" maxlength="12" aria-label="자산번호 직접 입력"><button class="btn primary" type="submit">추가해서 다시 분석</button></form></div>';
  }

  function botHtml(result) {
    const s = result.sections || {};
    let h = '<div class="bot-body">';
    if (s.answer || s.asset || s.followups) {
      if (s.answer) h += `<div class="answer md">${renderMd(s.answer)}</div>`;
      if (s.asset) h += `<div class="card"><h4>자산 조회 결과</h4><div class="md">${renderMd(s.asset)}</div></div>`;
      if (s.followups && s.followups.trim() !== '없음') h += `<div class="card followups"><h4>추가 확인 사항</h4><div class="md">${renderMd(s.followups, { boldLead: true })}</div></div>`;
    } else {
      h += `<div class="answer md">${renderMd(result.reply_text)}</div>`;
    }
    if (result.needs_asset_id) h += idForm();
    const total = hitRate(result.usage_total);
    h += `<details class="trace"><summary>처리 과정 · ${result.elapsed.toFixed(1)}초 · 캐시 읽기 ${total}%</summary><ul class="steps">${stepsHtml(result.stages, result.tool_calls)}</ul></details>`;
    const a = result.analysis;
    h += '<div class="meta">' +
      `<span>request_id <code>${esc(result.request_id)}</code></span>` +
      `<span class="tag" title="${esc(result.intent_reason)}">${esc(result.intent)}</span>` +
      (a ? `<span>분류 ${esc(a.category || '빈값')} · ${esc(a.total)} (${esc(a.ratio)})</span>` : '') +
      '</div></div>';
    return h;
  }
  const addBot = (result) => addEl(botHtml(result), 'bot');

  function renderHistory(messages) {
    thread.innerHTML = '';
    for (const m of messages) {
      if (m.role === 'user') addUser(m.text);
      else if (m.role === 'bot') { addBot(m.result); lastStages = m.result.stages; }
      else if (m.role === 'error') addError(m.text);
      else if (m.role === 'system') addSystem(m.text);
    }
    showEmpty();
  }

  /* ---------- 처리 중 표시 ---------- */
  function addPending() {
    const rows = STAGES.map(([k, label]) => `<li class="step wait" data-stage="${k}"><span class="dot"></span><span class="name">${label}</span><span class="sum">대기</span><span class="time"></span></li>`).join('');
    return addEl(`<div class="bot-body"><div class="pending-title">처리 중입니다…</div><ul class="steps">${rows}</ul></div>`, 'bot pending');
  }
  function applyEvent(pend, ev) {
    if (ev.type === 'stage') {
      const row = pend.querySelector(`[data-stage="${ev.stage}"]`);
      if (!row) return;
      row.classList.remove('wait', 'run', 'done', 'skip');
      if (ev.status === 'start') {
        row.classList.add('run');
        row.querySelector('.sum').textContent = '진행 중';
      } else {
        row.classList.add(ev.status === 'skip' ? 'skip' : 'done');
        row.querySelector('.sum').innerHTML = `${esc(ev.summary)} ${usageTag(ev.usage)}`;
        row.querySelector('.time').textContent = ev.elapsed != null ? `${ev.elapsed.toFixed(1)}초` : '';
      }
    } else if (ev.type === 'tool') {
      const row = pend.querySelector('[data-stage="reply"]');
      const li = document.createElement('li');
      li.className = 'tool-line';
      li.textContent = `↳ ${ev.name}('${ev.input.asset_id || ''}') → ${ev.summary}`;
      row.after(li);
    }
    scrollBottom();
  }

  /* ---------- 사이드 패널 ---------- */
  function renderAssets() {
    $('#assets').innerHTML = (me.assets || []).map((a) => {
      const bad = a.status !== '정상';
      return `<li><button type="button" data-asset="${esc(a.asset_id)}"><span class="aid">${esc(a.asset_id)}</span><span class="am">${esc(a.type)} · ${esc(a.model)}</span><span class="st ${bad ? 'bad' : 'ok'}">${esc(a.status)}</span></button></li>`;
    }).join('');
  }
  function renderMemory(m) {
    const pips = Array.from({ length: m.recent_limit }, (_, i) => `<i class="${i < m.recent_turns ? 'on' : ''}"></i>`).join('');
    const facts = m.facts.length
      ? m.facts.map((f) => `<dd>${esc(f.asset_id)} · ${f.found ? esc(f.status) : '내 자산 아님'}${f.found ? ` · 장애 ${f.incident_count}건` : ''} <span class="note">(${f.fresh ? (f.age_sec < 60 ? '방금 조회' : `${Math.round(f.age_sec / 60)}분 전 조회`) : '만료, 다시 조회'})</span></dd>`).join('')
      : '<dd class="note">없음</dd>';
    $('#memory').innerHTML =
      '<dl class="kv">' +
      `<dt>현재 문의</dt><dd>${m.active ? `진행 중 (입력 ${m.inputs}개)` : '없음'}</dd>` +
      (m.active
        ? `<dt>분류</dt><dd>${esc(m.category || '빈값')}</dd><dt>자산번호</dt><dd>${esc(m.asset_id || '없음')}</dd><dt>OS</dt><dd>${esc(m.os || '없음')}</dd><dt>증상</dt><dd>${esc(m.symptom || '없음')}</dd>`
        : '') +
      `<dt>조회 사실</dt>${facts}` +
      `<dt>최근 대화</dt><dd><span class="pips" title="LLM에는 최근 ${m.recent_limit}턴 요약만 보냅니다">${pips}</span></dd>` +
      '</dl><p class="note">LLM에는 대화 원본이 아니라 확정 상태, 조회한 사실, 최근 대화 요약만 보냅니다. 원본은 서버에 따로 보관합니다.</p>';
  }
  function renderCache() {
    const rows = (lastStages || []).filter((s) => s.usage).map((s) => {
      const u = s.usage;
      return `<tr><td>${esc(s.label)}</td><td>${fmt(u.input)}</td><td>${fmt(u.cache_read)}</td><td>${fmt(u.cache_write)}</td><td>${fmt(u.output)}</td></tr>`;
    }).join('');
    const table = rows
      ? `<table class="cache"><thead><tr><th>최근 요청</th><th>신규</th><th>읽기</th><th>저장</th><th>출력</th></tr></thead><tbody>${rows}</tbody></table>`
      : '<p class="note">요청을 보내면 단계별 토큰이 여기에 표시됩니다.</p>';
    let totals = '';
    if (sessionUsage) {
      const t = sessionUsage;
      const all = t.input + t.cache_read + t.cache_write || 1;
      totals = `<div class="label" style="margin-top:6px">이 세션 누적 · 캐시 읽기 ${hitRate(t)}%</div>` +
        `<div class="bar"><i class="read" style="width:${(t.cache_read / all) * 100}%"></i><i class="fresh" style="width:${((t.input + t.cache_write) / all) * 100}%"></i></div>` +
        `<p class="note">읽기 ${fmt(t.cache_read)} · 저장 ${fmt(t.cache_write)} · 신규 ${fmt(t.input)} 토큰</p>`;
    }
    $('#cache').innerHTML = table + totals +
      '<p class="note">규칙과 도구 정의는 정적 prefix로 캐시하고, 이번 입력과 단기 메모리만 새로 계산합니다. 캐시는 마지막 사용 후 5분 동안 유지됩니다.</p>';
  }
  async function refreshState() {
    try {
      const st = await api('/api/state');
      sessionUsage = st.usage_total;
      renderMemory(st.memory);
      renderCache();
    } catch (e) { /* 사이드 패널 갱신 실패는 대화에 영향이 없다 */ }
  }

  /* ---------- 전송 ---------- */
  function setBusy(v) {
    busy = v;
    input.disabled = v;
    sendBtn.disabled = v;
    resetBtn.disabled = v;
    sendBtn.textContent = v ? '처리 중…' : '전송';
    if (!v) input.focus();
  }

  async function send(text) {
    text = String(text || '').trim();
    if (!text || busy) return;
    setBusy(true);
    clearEmpty();
    addUser(text);
    input.value = '';
    input.style.height = '';
    const pend = addPending();
    try {
      const { request_id } = await api('/api/chat', { method: 'POST', body: JSON.stringify({ message: text }) });
      let after = 0;
      for (;;) {
        const d = await api(`/api/requests/${request_id}?after=${after}`);
        d.events.forEach((ev) => applyEvent(pend, ev));
        after = d.next;
        if (d.status === 'done') {
          pend.remove();
          addBot(d.result);
          lastStages = d.result.stages;
          break;
        }
        if (d.status === 'error') {
          pend.remove();
          addError(`${d.error} (request_id ${request_id})`);
          break;
        }
        await sleep(600);
      }
    } catch (e) {
      pend.remove();
      addError(e.message || '처리 중 오류가 발생했습니다.');
    } finally {
      setBusy(false);
      await refreshState();
      scrollBottom();
    }
  }

  /* ---------- 이벤트 ---------- */
  $('#composer').addEventListener('submit', (e) => {
    e.preventDefault();
    send(input.value);
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      send(input.value);
    }
  });
  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
  });

  thread.addEventListener('click', (e) => {
    const q = e.target.closest('[data-q]');
    if (q) return send(q.getAttribute('data-q'));
    const chip = e.target.closest('.chip[data-asset]');
    if (chip) return send(`자산번호는 ${chip.getAttribute('data-asset')}입니다.`);
  });
  thread.addEventListener('submit', (e) => {
    const f = e.target.closest('[data-idform]');
    if (!f) return;
    e.preventDefault();
    const v = f.elements.asset.value.trim().toUpperCase();
    if (!ASSET_RE.test(v)) {
      f.elements.asset.setCustomValidity('NB-0392 같은 형식으로 입력해 주세요.');
      f.elements.asset.reportValidity();
      f.elements.asset.setCustomValidity('');
      return;
    }
    send(`자산번호는 ${v}입니다.`);
  });
  $('#assets').addEventListener('click', (e) => {
    const b = e.target.closest('[data-asset]');
    if (!b || busy) return;
    const id = b.getAttribute('data-asset');
    input.value += (input.value && !/\s$/.test(input.value) ? ' ' : '') + id;
    input.focus();
  });
  resetBtn.addEventListener('click', async () => {
    if (busy) return;
    try {
      await api('/api/reset', { method: 'POST', body: '{}' });
      clearEmpty();
      addSystem('새 문의를 시작합니다. 현재 문의 상태와 최근 대화를 비웠습니다. 10분 안에 조회한 자산 정보는 다시 씁니다.');
      await refreshState();
    } catch (err) {
      addError(err.message);
    }
  });
  $('#btn-logout').addEventListener('click', async () => {
    try { await api('/api/logout', { method: 'POST', body: '{}' }); } finally { location.href = '/'; }
  });

  /* ---------- 시작 ---------- */
  (async () => {
    me = await api('/api/me');
    $('#user-chip').innerHTML = `<span>${esc(me.user.name)} · ${esc(me.user.department)}</span><span class="uid">ID ${esc(me.user.id)}</span>`;
    renderAssets();
    const h = await api('/api/history');
    renderHistory(h.messages);
    await refreshState();
    input.focus();
  })().catch((e) => addError(e.message || '화면을 불러오지 못했습니다.'));
})();
