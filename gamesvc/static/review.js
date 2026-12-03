// 운영자 검토 화면: 대기열(우선순위 순) + 상세(신고자 주장 | DB 조회 사실 | AI 판단 구분)
const FILTERS = ['전체', '검토 대기', '보완 필요', '분석 중', '처리 완료', '오류'];
let filter = '전체';
let selected = null;
let queueTimer = null;
let detailTimer = null;
let reference = null;

function priClass(level) { return level ? level.slice(0, 2) : ''; }

function renderFilters() {
  $('#filters').replaceChildren(...FILTERS.map((f) => h('button', {
    type: 'button', class: f === filter ? 'on' : '', 'aria-pressed': String(f === filter),
    onclick: () => { filter = f; renderFilters(); loadQueue(); },
  }, f)));
}

async function loadQueue() {
  const { reports } = await api('/api/queue');
  const rows = reports.filter((r) => filter === '전체' || r.status === filter);
  const ul = $('#qlist');
  if (!rows.length) ul.replaceChildren(h('li', { class: 'empty-box' }, '해당하는 신고가 없습니다.'));
  else ul.replaceChildren(...rows.map((r) => h('li', {}, h('button', {
    type: 'button', class: `qitem ${r.id === selected ? 'sel' : ''} ${r.status === '처리 완료' ? 'dim' : ''}`,
    onclick: () => { selected = r.id; loadQueue(); loadDetail(); },
  },
    r.priority_level ? h('span', { class: `pri ${priClass(r.priority_level)}`, title: `우선순위 점수 ${r.priority_score}/7` }, r.priority_level) : statusBadge(r.status),
    h('span', { class: 'l1' }, h('span', { class: 'who' }, r.category ? `${r.category} · ${r.targets.join(', ') || '대상 미특정'}` : r.text)),
    h('span', { class: 'ev' }, r.evidence_total != null ? `증거 ${r.evidence_total}/8` : ''),
    h('span', { class: 'flags' },
      r.priority_level ? statusBadge(r.status) : null,
      r.needs_supplement ? h('span', { class: 'flag supp' }, '보완 필요') : null,
      r.false_report_suspected ? h('span', { class: 'flag false' }, '허위 신고 의심') : null,
      r.decision ? h('span', { class: 'tag' }, `처리: ${r.decision.action}`) : null,
      h('span', { class: 'tag mono' }, r.game_id || '게임 미특정')),
    h('span', { class: 'l2' }, r.note || r.text)))));
  clearTimeout(queueTimer);
  if (reports.some((r) => r.status === '분석 중')) queueTimer = setTimeout(loadQueue, 2000);
}

// ---------------------------------------------------------------------------
// 상세
// ---------------------------------------------------------------------------
function zone(kind, title, sub, ...body) {
  return h('section', { class: `zone ${kind}` }, h('header', {}, h('h3', {}, title), h('span', { class: 'sub' }, sub)), h('div', { class: 'body' }, ...body));
}
function blk(title, ...body) { return h('div', { class: 'blk' }, h('h4', {}, title), ...body); }
function kv(pairs) { return h('dl', { class: 'kv' }, pairs.flatMap(([k, v]) => [h('dt', {}, k), h('dd', {}, v)])); }

function claimZone(r) {
  const res = r.result || {};
  const ex = res.extraction || {};
  const content = ex.content || {};
  const targets = (ex.targets || []).map((t) => t.nickname ? (t.description ? `${t.nickname} (${t.description})` : t.nickname) : `닉네임 없음: ${t.description}`);
  return zone('claim', '신고자 주장', '확인 전 내용',
    blk('신고문', h('div', { class: 'quote' }, r.text)),
    r.supplements.length ? blk('보완 입력', r.supplements.map((s, i) => h('div', { class: 'added' }, `${i + 1}. ${s.text} (${fmtTime(s.ts)})`))) : null,
    res.extraction ? blk('추출 결과', kv([
      ['게임 ID', ex.game_id || '없음'],
      ['신고 대상', targets.join(', ') || '없음'],
      ['신고 내용', content.summary || '없음'],
    ])) : null,
    content.claims && content.claims.length ? blk('개별 주장', h('ul', { class: 'plain' }, content.claims.map((c) => h('li', {}, c)))) : null,
    res.missing && res.missing.length ? h('p', { class: 'note' }, `빠진 항목: ${res.missing.map((m) => ({ game_id: '게임 ID', target: '신고 대상', content: '신고 내용' }[m])).join(', ')}`) : null);
}

// 참가자 표: 기본은 신고 유형에 맞는 열만(채점 LLM에 보낸 열과 같은 기준), 버튼으로 모든 열
const EXTRA_COLS = {
  afk: [['잠수(초)', (p) => p.afk_sec, (p) => p.afk_sec >= 60, true],
        ['끊김', (p) => p.disconnects.map(([a, b]) => `${a}-${b || '종료'}`).join(', ') || '-', (p) => p.disconnects.length > 0, false]],
  skill: [['명중률', (p) => p.skill_hit_rate.toFixed(2), (p, ref) => p.skill_hit_rate >= (ref.skill_hit_rate_top1pct || 1), true],
          ['반응(ms)', (p) => p.avg_reaction_ms, (p, ref) => p.avg_reaction_ms <= (ref.avg_reaction_ms_top1pct || 0), true]],
  login: [['접속', (p) => `${p.login.region} · ${p.login.device}`, () => false, false],
          ['새 기기', (p) => (p.login.new_device ? '예' : '아니오'), (p) => p.login.new_device, false]],
};
let showAllCols = false;
function participantsTable(match, targets, reporter, selectedCols) {
  const ref = reference || {};
  const tset = new Set(targets);
  const keys = showAllCols ? ['afk', 'skill', 'login'] : selectedCols;
  const extra = keys.flatMap((k) => EXTRA_COLS[k] || []);
  const head = [['팀'], ['역할'], ['영웅'], ['닉네임'], ['K/D/A', true], ['CS', true], ['골드', true], ['피해량', true], ...extra.map(([n, , , num]) => [n, num])];
  const table = h('table', { class: 'grid' },
    h('thead', {}, h('tr', {}, head.map(([x, num]) => h('th', { class: num ? 'num' : '' }, x)))),
    h('tbody', {}, match.participants.map((p) => h('tr', { class: `${tset.has(p.nickname) ? 'target' : ''} ${p.nickname === reporter ? 'reporter' : ''}` },
      h('td', {}, p.team), h('td', {}, p.role), h('td', {}, p.hero), h('td', {}, (tset.has(p.nickname) ? '★ ' : '') + p.nickname),
      h('td', { class: 'num' }, `${p.kills}/${p.deaths}/${p.assists}`), h('td', { class: 'num' }, p.cs), h('td', { class: 'num' }, p.gold), h('td', { class: 'num' }, p.damage),
      extra.map(([, val, hot, num]) => h('td', { class: `${num ? 'num' : ''} ${hot(p, ref) ? 'hot' : ''}` }, val(p)))))));
  const toggle = h('button', { type: 'button', class: 'btn', style: 'padding:1px 10px;font-size:12px', onclick: () => { showAllCols = !showAllCols; loadDetail(); } },
    showAllCols ? '유형 관련 열만 보기' : '모든 열 보기');
  return h('div', {}, h('div', { class: 'tablewrap' }, table),
    h('div', { class: 'actions', style: 'margin-top:6px' }, toggle,
      h('span', { class: 'note' }, selectedCols.length ? `채점에 보낸 추가 열: ${selectedCols.map((k) => EXTRA_COLS[k].map((c) => c[0]).join(', ')).join(', ')}` : '채점에는 기본 열만 보냈습니다.')));
}

function factZone(r) {
  const res = r.result || {};
  const m = r.match;
  const targets = ((res.resolution || {}).targets || []).map((t) => t.nickname);
  const tset = new Set(targets);
  if (!res.resolution) return zone('fact', 'DB 조회 사실', '게임 기록', h('div', { class: 'empty-box' }, '아직 조회하지 않았습니다.'));
  if (!m) {
    return zone('fact', 'DB 조회 사실', '게임 기록',
      h('div', { class: 'empty-box' }, '게임을 특정하지 못해 조회한 게임 기록이 없습니다.'),
      historyBlk(r.histories));
  }
  const timeline = m.timeline || [];
  const chat = m.chat || [];
  const tChat = chat.filter((c) => tset.has(c.nickname)).length;
  return zone('fact', 'DB 조회 사실', '게임 기록 원본',
    blk('게임', kv([
      ['게임 ID', h('span', { class: 'mono' }, m.game_id)],
      ['정보', `${m.mode} · ${m.started_at.replace('T', ' ')} 시작 · ${m.duration} · ${m.winner} 승`],
      ['신고 대상', targets.length ? targets.map((t) => `★ ${t}`).join(', ') : '특정하지 못함'],
    ])),
    blk('참가자', participantsTable(m, targets, r.reporter, (((res.facts || {}).sections || {}).cols) || []),
      reference && (showAllCols || ((((res.facts || {}).sections || {}).cols) || []).includes('skill')) ? h('p', { class: 'note' }, `기준값: 명중률 평균 ${reference.skill_hit_rate_avg.toFixed(2)} (상위 1% ${reference.skill_hit_rate_top1pct.toFixed(2)}), 반응 평균 ${reference.avg_reaction_ms_avg}ms (상위 1% ${reference.avg_reaction_ms_top1pct}ms). 빨간 값은 기준을 벗어난 값입니다.`) : null),
    blk(`타임라인 (대상 ${timeline.filter((e) => tset.has(e.nickname)).length}건 / 전체 ${timeline.length}건)`,
      timeline.length ? h('ul', { class: 'events' }, timeline.map((e) => h('li', { style: tset.has(e.nickname) ? '' : 'opacity:0.55' },
        h('span', { class: 'tm' }, e.time), h('span', { class: 'ev' }, `${tset.has(e.nickname) ? '★ ' : ''}${e.nickname} ${e.event}`), h('span', {}, e.detail || '')))) : h('p', { class: 'note' }, '기록된 이벤트 없음')),
    blk(`채팅 (대상 발언 ${tChat}줄 / 전체 ${chat.length}줄, 음성 채팅은 기록되지 않음)`,
      chat.length ? h('ul', { class: 'chatlog' }, chat.map((c) => h('li', { class: tset.has(c.nickname) ? 't' : '' },
        h('span', { class: 'tm' }, c.time), h('span', { class: 'sc' }, c.scope), h('span', { class: 'nk' }, `${tset.has(c.nickname) ? '★ ' : ''}${c.nickname}`), h('span', {}, c.text)))) : h('p', { class: 'note' }, '채팅 없음')),
    (r.profiles || []).length ? blk('대상 프로필', r.profiles.map((p) => h('p', { class: 'small' },
      `${p.nickname}: ${p.tier}, 주 포지션 ${p.main_roles.join(', ')}, 평소 접속 ${p.usual_login.region} · ${p.usual_login.device}, 시즌 이력 ${(p.season_history || []).join(', ') || '없음'}, 계정 생성 ${p.created_at}`))) : null,
    historyBlk(r.histories));
}

function historyBlk(histories) {
  if (!histories || !histories.length) return blk('대상 신고·제재 이력', h('p', { class: 'note' }, '대상을 특정하지 못했거나 이력이 없습니다.'));
  return blk('대상 신고·제재 이력', histories.map((hst) => h('div', { class: 'small' },
    h('strong', {}, hst.nickname), ': ',
    hst.sanctions.length ? `제재 ${hst.sanctions.map((s) => `${s.date} ${s.action}`).join(', ')}` : '제재 없음', ' / ',
    hst.reports_received.length ? `받은 신고 ${hst.reports_received.map((x) => `${x.date} ${x.type}(${x.result})`).join(', ')}` : '받은 신고 없음')));
}

function historyBasis(histories, h_) {
  if (!histories || !histories.length) return '대상을 특정하지 못해 이력 없음';
  const parts = histories.map((x) => `${x.nickname}: 제재 ${x.sanctions.length}건, 받은 신고 ${x.reports_received.length}건(기각 ${x.reports_received.filter((y) => y.result === '기각').length})`);
  const rule = { 2: '180일 안 제재 또는 30일 안 유효 신고 3건 이상', 1: '90일 안 유효 신고 1건 이상', 0: '해당 이력 없음' }[h_];
  return `${parts.join(' / ')} → ${rule}`;
}

function aiZone(r) {
  const res = r.result;
  if (!res) {
    return zone('ai', 'AI 판단', '참고용', r.status === '오류' ? h('div', { class: 'form-error' }, r.error || '분석 오류') : stepsOf(r.events, r.status));
  }
  const d = res.derived;
  const sc = res.score;
  const rs = res.resolution;
  const gameBasis = { '신고문': `신고문의 게임 번호 ${rs.game_id}를 DB에서 확인`, '조회': `신고문에 번호가 없거나 틀려 조회로 ${rs.game_id} 특정` }[rs.game_id_source] || '게임 특정 불가';
  const tgtBasis = rs.targets.length ? rs.targets.map((t) => `${t.nickname}(${t.source === '신고문' ? '신고문 닉네임 확인' : '조회로 특정'})`).join(', ') + (rs.unresolved.length ? ` / 미특정: ${rs.unresolved.join(', ')}` : '') : `대상 특정 불가${rs.unresolved.length ? `: ${rs.unresolved.join(', ')}` : ''}`;
  const row = (name, who, score, max, basis) => h('tr', {}, h('td', {}, name), h('td', {}, h('span', { class: `who ${who}` }, who === 'llm' ? 'LLM' : '코드')), h('td', { class: 'sc' }, `${score}/${max}`), h('td', { class: 'basis' }, basis));
  return zone('ai', 'AI 판단', '참고용, 최종 판단은 운영자',
    blk('분류', h('p', {}, h('strong', {}, res.category), ' · ', res.cls_basis)),
    blk('조회 (function calling)', h('p', { class: 'small' }, res.inv_note),
      h('ul', { class: 'toolcalls' }, res.tool_calls.map((c) => h('li', { class: c.is_error ? 'err' : '' }, `${c.name}(${JSON.stringify(c.input)})${c.is_error ? ` → 오류: ${c.output.error}` : ''}`)))),
    blk('채점', h('table', { class: 'rubric' },
      h('thead', {}, h('tr', {}, h('th', {}, '항목'), h('th', {}, '판단'), h('th', {}, '점수'), h('th', {}, '근거'))),
      h('tbody', {},
        row('게임 특정', 'code', d.e1, 2, gameBasis),
        row('대상 특정', 'code', d.e2, 2, tgtBasis),
        row('행위 구체성', 'llm', d.e3, 2, sc.specificity.basis),
        row(`기록 대조 · ${d.corroboration}`, 'llm', d.e4, 2, sc.corroboration.basis),
        h('tr', { class: 'total' }, h('td', { colspan: '2' }, '증거 완성도'), h('td', { class: 'sc' }, `${d.evidence_total}/8`), h('td', {}, d.evidence_level)),
        row('심각도', 'llm', d.s, 3, sc.severity.basis),
        row('기록 대조', 'code', d.e4, 2, '위 기록 대조 점수를 다시 반영'),
        row('누적 이력', 'code', d.h, 2, historyBasis(r.histories, d.h)),
        h('tr', { class: 'total' }, h('td', { colspan: '2' }, '검토 우선순위'), h('td', { class: 'sc' }, `${d.priority_score}/7`), h('td', {}, d.priority_level))))),
    sc.supplement_requests.length ? blk('신고자 보완 요청', h('ul', { class: 'plain' }, sc.supplement_requests.map((s) => h('li', {}, s)))) : null,
    blk('검토 메모', h('p', {}, sc.review_note)));
}

function actionPanel(r) {
  if (r.status === '분석 중') return null;
  const memo = h('input', { class: 'input', maxlength: '500', placeholder: '처리 메모 (선택)', 'aria-label': '처리 메모' });
  const act = (action) => async () => {
    try { await api(`/api/reports/${r.id}/decision`, { method: 'POST', body: JSON.stringify({ action, memo: memo.value }) }); await Promise.all([loadQueue(), loadDetail()]); }
    catch (e) { alert(e.message); }
  };
  const rerun = async () => {
    try { await api(`/api/reports/${r.id}/rerun`, { method: 'POST' }); await Promise.all([loadQueue(), loadDetail()]); }
    catch (e) { alert(e.message); }
  };
  return h('section', { class: 'panel' }, h('h2', {}, '처리'),
    r.decision ? h('div', { class: 'decided' }, `${r.decision.ts.replace('T', ' ')} ${r.decision.by}: ${r.decision.action}${r.decision.memo ? ` · ${r.decision.memo}` : ''}`) : null,
    h('div', { class: 'actions' }, memo,
      h('button', { class: 'btn danger', type: 'button', onclick: act('제재') }, '제재'),
      h('button', { class: 'btn', type: 'button', onclick: act('경고') }, '경고'),
      h('button', { class: 'btn', type: 'button', onclick: act('기각') }, '기각'),
      h('button', { class: 'btn', type: 'button', onclick: rerun, title: '현재 프롬프트 버전으로 다시 분석' }, '재분석')));
}

function tracePanel(r) {
  const stages = r.stages || {};
  const keys = STAGE_NAMES.filter(([k]) => stages[k]);
  if (!keys.length) return null;
  const tot = { latency: 0, input: 0, cache_read: 0, cache_write: 0, output: 0 };
  const rows = keys.map(([k, name]) => {
    const s = stages[k];
    tot.latency += s.latency; for (const f of ['input', 'cache_read', 'cache_write', 'output']) tot[f] += s.usage[f];
    return h('tr', {}, h('td', {}, name), h('td', {}, s.version || ''), h('td', {}, `${s.latency.toFixed(2)}초`),
      h('td', {}, s.usage.input), h('td', {}, s.usage.cache_read), h('td', {}, s.usage.cache_write), h('td', {}, s.usage.output), h('td', {}, s.stop_reason));
  });
  const allIn = tot.input + tot.cache_read + tot.cache_write;
  return h('section', { class: 'panel' }, h('details', { class: 'trace' },
    h('summary', {}, `처리 과정 · ${tot.latency.toFixed(1)}초 · 입력 ${allIn} 토큰 중 캐시 읽기 ${allIn ? Math.round(tot.cache_read / allIn * 100) : 0}%`),
    h('div', { class: 'tablewrap' }, h('table', { class: 'cost' },
      h('thead', {}, h('tr', {}, ['단계', '버전', '시간', '입력', '캐시 읽기', '캐시 쓰기', '출력', 'stop'].map((x) => h('th', {}, x)))),
      h('tbody', {}, rows, h('tr', {}, h('td', {}, '합계'), h('td', {}), h('td', {}, `${tot.latency.toFixed(2)}초`), h('td', {}, tot.input), h('td', {}, tot.cache_read), h('td', {}, tot.cache_write), h('td', {}, tot.output), h('td', {}))))),
    keys.filter(([k]) => stages[k].thinking).map(([k, name]) => blk(`${name} thinking 요약 (모델이 만든 요약이라 영어로 나올 수 있음)`, h('div', { class: 'think' }, stages[k].thinking))),
    r.result && r.result.facts_md ? blk('채점 LLM에 보낸 조회 사실 (유형별 선별)', h('pre', { class: 'md' }, r.result.facts_md)) : null));
}

async function loadDetail() {
  if (!selected) return;
  const r = await api(`/api/reports/${selected}`);
  reference = r.reference || reference;
  const d = (r.result || {}).derived;
  const box = $('#detail');
  box.replaceChildren(
    h('div', { class: 'dhead' }, h('h2', {}, r.id), statusBadge(r.status),
      d ? h('span', { class: `pri ${priClass(d.priority_level)}` }, d.priority_level) : null,
      d && d.needs_supplement ? h('span', { class: 'flag supp' }, '보완 필요') : null,
      d && d.false_report_suspected ? h('span', { class: 'flag false' }, '허위 신고 의심') : null,
      h('span', { class: 'meta' }, h('span', {}, `신고자 ${r.reporter}`), h('span', {}, `접수 ${fmtTime(r.created_at)}`), h('span', {}, `분석 ${r.runs}회`))),
    d ? h('div', { class: 'summary-strip' },
      h('div', { class: 'stat' }, h('span', { class: 'k' }, '검토 우선순위'), h('span', { class: 'v' }, d.priority_level, h('small', {}, `${d.priority_score}/7`))),
      h('div', { class: 'stat' }, h('span', { class: 'k' }, '증거 완성도'), h('span', { class: 'v' }, `${d.evidence_total}/8`, h('small', {}, d.evidence_level))),
      h('div', { class: 'stat' }, h('span', { class: 'k' }, '신고 유형'), h('span', { class: 'v' }, r.result.category)),
      h('div', { class: 'stat' }, h('span', { class: 'k' }, '기록 대조'), h('span', { class: 'v' }, d.corroboration))) : null,
    h('div', { class: 'cols' }, claimZone(r), factZone(r)),
    aiZone(r),
    actionPanel(r),
    tracePanel(r));
  clearTimeout(detailTimer);
  if (r.status === '분석 중') detailTimer = setTimeout(loadDetail, 1000);
}

(async () => {
  await setupTop();
  renderFilters();
  await loadQueue();
})();
