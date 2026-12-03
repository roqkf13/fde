// 신고자 화면: 신고 접수, 내 최근 게임, 내 신고 상태와 보완 입력
const textEl = $('#text');
const sendBtn = $('#send');
let pollTimer = null;

textEl.addEventListener('input', () => { $('#count').textContent = `${textEl.value.length} / 2000`; });

function insertText(s) {
  const v = textEl.value;
  textEl.value = v ? `${s} ${v}` : `${s} `;
  textEl.dispatchEvent(new Event('input'));
  textEl.focus();
}

async function loadMatches() {
  const { matches } = await api('/api/my/matches');
  const ul = $('#matches');
  ul.replaceChildren(...matches.map((m) => h('li', {},
    h('button', { type: 'button', onclick: () => insertText(`게임번호 ${m.game_id}`) },
      h('span', { class: 'gid' }, m.game_id),
      h('span', { class: m.result === '승' ? 'win' : 'lose' }, m.result),
      h('span', { class: 'muted' }, `${m.my_role} ${m.my_hero} · ${m.mode}`),
      h('span', { class: 'muted small' }, fmtTime(m.started_at))))));
}

function renderSamples(samples) {
  const box = $('#samples');
  if (!samples.length) { box.append(h('span', { class: 'hint' }, '예시가 없습니다.')); return; }
  box.replaceChildren(...samples.map((s) => h('button', { type: 'button', onclick: () => { textEl.value = s; textEl.dispatchEvent(new Event('input')); textEl.focus(); } }, s)));
}

function reportCard(r) {
  const card = h('article', { class: 'myreport' },
    h('div', { class: 'head' }, statusBadge(r.status), h('span', { class: 'id' }, r.id),
      r.category ? h('span', { class: 'tag' }, r.category) : null,
      r.game_id ? h('span', { class: 'tag mono' }, r.game_id) : null,
      h('span', { class: 'muted', style: 'margin-left:auto' }, fmtTime(r.created_at))),
    h('div', { class: 'text' }, r.text),
    r.supplements.map((s, i) => h('div', { class: 'added' }, `추가 입력 ${i + 1}: ${s.text}`)));
  if (r.status === '분석 중') card.append(stepsOf(r.events, r.status));
  if (r.status === '오류') card.append(h('div', { class: 'form-error' }, '분석 중 문제가 생겼습니다. 운영자가 다시 확인합니다.'));
  if (r.status === '처리 완료' && r.decision) {
    const msg = { '제재': '신고가 확인되어 대상에게 제재가 적용되었습니다.', '경고': '신고가 확인되어 대상에게 경고가 전달되었습니다.', '기각': '검토 결과 제재 사유를 확인하지 못했습니다.' }[r.decision.action];
    card.append(h('div', { class: 'decided' }, `처리 결과: ${r.decision.action}. ${msg}`));
  }
  if (r.needs_supplement && r.status === '보완 필요') {
    const input = h('input', { class: 'input', maxlength: '1000', placeholder: '예: 게임번호 G-123456, 닉네임은 ○○○입니다', 'aria-label': '보완 내용' });
    const btn = h('button', { class: 'btn primary', type: 'submit' }, '보완 제출');
    const form = h('form', { onsubmit: async (e) => {
      e.preventDefault();
      if (!input.value.trim()) return;
      btn.disabled = true;
      try { await api(`/api/reports/${r.id}/supplement`, { method: 'POST', body: JSON.stringify({ text: input.value.trim() }) }); await loadMine(); }
      catch (err) { alert(err.message); btn.disabled = false; }
    } }, input, btn);
    card.append(h('div', { class: 'supp-box' },
      h('strong', {}, '검토에 필요한 정보가 부족합니다. 아래 내용을 보완해 주세요.'),
      r.supplement_requests.length ? h('ul', {}, r.supplement_requests.map((s) => h('li', {}, s))) : null,
      form));
  }
  return card;
}

async function loadMine() {
  const { reports } = await api('/api/my/reports');
  const box = $('#mine');
  if (!reports.length) box.replaceChildren(h('div', { class: 'empty-box' }, '아직 접수한 신고가 없습니다.'));
  else box.replaceChildren(...reports.map(reportCard));
  clearTimeout(pollTimer);
  if (reports.some((r) => r.status === '분석 중')) pollTimer = setTimeout(loadMine, 1000);
}

sendBtn.addEventListener('click', async () => {
  const text = textEl.value.trim();
  const err = $('#send-error');
  err.hidden = true;
  if (!text) { err.textContent = '신고 내용을 입력해 주세요.'; err.hidden = false; return; }
  sendBtn.disabled = true;
  try {
    await api('/api/reports', { method: 'POST', body: JSON.stringify({ text }) });
    textEl.value = '';
    textEl.dispatchEvent(new Event('input'));
    await loadMine();
  } catch (e) { err.textContent = e.message; err.hidden = false; }
  finally { sendBtn.disabled = false; }
});

(async () => {
  const me = await setupTop();
  renderSamples(me.samples || []);
  await Promise.all([loadMatches(), loadMine()]);
})();
