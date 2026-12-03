// 평가셋 보기 (과제 평가자용, 읽기 전용): 문항 | 정답과 근거 | 서비스 기본 버전의 실행 결과
const TASK_ORDER = ['cls', 'ext', 'inv', 'score'];
const DIFF = { easy: '쉬움', medium: '보통', hard: '어려움' };
const CONF = { high: '높음', medium: '보통', low: '낮음' };
const GROUP_ORDER = {
  cls: ['욕설·비하', '고의 트롤', '탈주·잠수', '불법 프로그램', '대리 게임', '기타', '판단 불가'],
  inv: ['신고문', '조회', '특정 불가'],
  score: ['확인됨', '일부 확인', '확인 불가', '기록과 다름'],
};
const GROUP_NAME = { cls: '정답 유형', inv: '게임 특정', score: '기록 대조' };
const RESULT_FILTERS = ['전체', '틀린 적 있음', '항상 정답'];

let sets = [];
let current = null;
const flt = { difficulty: '전체', result: '전체', group: '전체', q: '' };

const pct = (x) => (x == null ? '-' : `${(x * 100).toFixed(1)}%`);
const yn = (b) => (b ? '예' : '아니오');
const none = (x, empty = '없음') => (x === null || x === undefined || x === '' || (Array.isArray(x) && !x.length) ? empty : x);
function mark(ok) { return ok == null ? null : h('span', { class: `mk ${ok ? 'ok' : 'ng'}` }, ok ? '✓ 일치' : '✗ 불일치'); }
function line(v, ok) { return h('span', {}, v, mark(ok)); }
function stat(k, v, sub) { return h('div', { class: 'stat' }, h('span', { class: 'k' }, k), h('span', { class: 'v' }, v, sub ? h('small', {}, sub) : null)); }
function zone(kind, title, sub, ...body) {
  return h('section', { class: `zone ${kind}` }, h('header', {}, h('h3', {}, title), sub ? h('span', { class: 'sub' }, sub) : null), h('div', { class: 'body' }, ...body));
}
function blk(title, ...body) { return h('div', { class: 'blk' }, h('h4', {}, title), ...body); }
function kv(pairs) { return h('dl', { class: 'kv wide' }, pairs.filter(Boolean).flatMap(([k, v]) => [h('dt', {}, k), h('dd', {}, v)])); }
function sortGroups(task, groups) {
  const order = GROUP_ORDER[task] || [];
  return Object.entries(groups || {}).sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
}
function diffText(d) { return ['easy', 'medium', 'hard'].filter((k) => d[k]).map((k) => `${DIFF[k]} ${d[k]}`).join(' · '); }

// ---------------------------------------------------------------------------
// 왼쪽 목록
// ---------------------------------------------------------------------------
function renderSets() {
  const total = sets.reduce((a, s) => a + s.n, 0);
  $('#sets-note').textContent = `${sets.length}개 파일, ${total}문항. 화면에서는 고칠 수 없습니다(실행 기록과 맞추기 위해 읽기 전용).`;
  $('#setlist').replaceChildren(...TASK_ORDER.map((t) => sets.filter((s) => s.task === t)).filter((xs) => xs.length).map((xs) => h('li', {},
    h('h3', { class: 'grp' }, `${xs[0].task_name} · ${xs.reduce((a, s) => a + s.n, 0)}문항`),
    h('ul', { class: 'qlist' }, xs.map((s) => h('li', {}, h('button', {
      type: 'button', class: `qitem ${current && current.file === s.file ? 'sel' : ''}`, 'aria-current': current && current.file === s.file ? 'true' : null,
      onclick: () => selectSet(s.file),
    },
      h('span', { class: 'tag' }, s.kind),
      h('span', { class: 'l1' }, h('span', { class: 'who mono' }, s.file), s.representative ? h('span', { class: 'flag rep', title: 'README 결과 표에 쓴 대표 평가셋' }, '대표') : null),
      h('span', { class: 'ev' }, `${s.n}문항`),
      h('span', { class: 'l2' }, s.result ? `${s.result.version} · ${s.result.metric_name} ${pct(s.result.mean)} (${s.result.n_runs}회 평균)` : '현재 버전으로 돌린 기록 없음'))))))));
}

// ---------------------------------------------------------------------------
// 오른쪽: 평가셋 머리
// ---------------------------------------------------------------------------
function renderHead(m) {
  const r = m.result;
  const scored = m.items.filter((it) => it.result);
  const always = scored.filter((it) => it.result.n_correct === it.result.n_runs).length;
  return [
    h('div', { class: 'dhead' }, h('h2', {}, m.file), h('span', { class: 'tag' }, `${m.task_name} · ${m.kind}`),
      m.representative ? h('span', { class: 'flag rep' }, 'README 대표 평가셋') : null),
    h('p', { class: 'small' }, m.kind_note),
    h('div', { class: 'summary-strip' },
      stat('문항', m.n, diffText(m.difficulty)),
      stat(`서비스 버전 ${r ? r.metric_name : '결과'}`, r ? pct(r.mean) : '-', r ? `${r.version} · ${r.n_runs}회 평균` : '기록 없음'),
      stat('모든 실행에서 정답', r ? `${always}/${scored.length}` : '-', r ? '문항' : ''),
      stat('한 번이라도 틀림', r ? `${scored.length - always}` : '-', r ? '문항' : '')),
    r ? h('p', { class: 'note' },
      `서비스 기본 버전 ${r.version}(prompt_sha ${r.prompt_sha})으로 지금 데이터 파일(data_sha ${m.data_sha})을 돌린 실행만 모았습니다: `,
      r.runs.map((x) => `${x.run_id} ${pct(x.metric)}${x.n_errors ? ` 오류 ${x.n_errors}` : ''}`).join(', '),
      '. 프롬프트나 데이터가 바뀐 뒤의 옛 기록은 빠집니다.')
      : h('p', { class: 'note' }, '서비스 기본 버전과 지금 데이터 파일로 돌린 실행 기록이 없습니다.'),
  ];
}

function chips(label, values, key, names = {}) {
  return h('div', { class: 'chips', role: 'group', 'aria-label': label }, h('span', { class: 'lbl' }, label),
    values.map((v) => h('button', {
      type: 'button', class: flt[key] === v ? 'on' : '', 'aria-pressed': String(flt[key] === v),
      onclick: () => { flt[key] = v; renderDetail(); },
    }, names[v] || v)));
}

function renderToolbar(m) {
  const groups = sortGroups(m.task, m.groups);
  const diffNames = Object.fromEntries(Object.entries(DIFF).map(([k, v]) => [k, `${v} ${m.difficulty[k]}`]));
  const scored = m.items.filter((it) => it.result);
  const always = scored.filter((it) => it.result.n_correct === it.result.n_runs).length;
  const resNames = { '틀린 적 있음': `틀린 적 있음 ${scored.length - always}`, '항상 정답': `항상 정답 ${always}` };
  const q = h('input', { class: 'input', type: 'search', placeholder: 'ID, 신고문, 태그, 근거 검색', 'aria-label': '문항 검색', value: flt.q });
  q.addEventListener('input', () => { flt.q = q.value; renderList(); });
  return h('div', { class: 'panel toolbar' },
    chips('난이도', ['전체', 'easy', 'medium', 'hard'].filter((d) => d === '전체' || m.difficulty[d]), 'difficulty', diffNames),
    m.result ? chips('결과', RESULT_FILTERS, 'result', resNames) : null,
    groups.length > 1 ? chips(GROUP_NAME[m.task], ['전체', ...groups.map(([k]) => k)], 'group', Object.fromEntries(groups.map(([k, n]) => [k, `${k} ${n}`]))) : null,
    q, h('span', { class: 'note', id: 'shown' }));
}

function visible(it) {
  if (flt.difficulty !== '전체' && it.difficulty !== flt.difficulty) return false;
  if (flt.group !== '전체' && it.group !== flt.group) return false;
  if (flt.result !== '전체') {
    if (!it.result) return false;
    const always = it.result.n_correct === it.result.n_runs;
    if (flt.result === '항상 정답' ? !always : always) return false;
  }
  const q = flt.q.trim().toLowerCase();
  if (q && ![it.id, it.report, it.rationale, ...(it.tags || [])].join(' ').toLowerCase().includes(q)) return false;
  return true;
}

// ---------------------------------------------------------------------------
// 문항 카드: 입력 | 정답 / 모델 답 / 참조 게임 기록
// ---------------------------------------------------------------------------
function targetsText(ts, withSource) {
  return none((ts || []).map((t) => (withSource ? `${t.nickname} (${t.source})` : t.nickname ? (t.description ? `${t.nickname} (${t.description})` : t.nickname) : `닉네임 없음: ${t.description}`)).join(', '));
}

function inputBody(task, it) {
  const up = it.upstream || {};
  const ex = up.extraction || {};
  const rs = up.resolution;
  return [
    blk('신고문', h('div', { class: 'quote' }, it.report)),
    task !== 'cls' ? blk('앞 단계 결과 (평가 입력으로 고정)', kv([
      ['분류', up.category],
      it.reporter_account ? ['신고자 계정', it.reporter_account] : null,
      up.extraction ? ['추출 게임 ID', none(ex.game_id)] : null,
      up.extraction ? ['추출 대상', targetsText(ex.targets)] : null,
      up.extraction ? ['추출 내용', none((ex.content || {}).summary)] : null,
      rs ? ['조회 게임', rs.game_id ? `${rs.game_id} (${rs.game_id_source})` : `특정 불가`] : null,
      rs ? ['조회 대상', targetsText(rs.targets, true)] : null,
      rs && rs.unresolved && rs.unresolved.length ? ['미특정', rs.unresolved.join(', ')] : null,
    ])) : null,
  ];
}

function goldBody(task, it) {
  const g = it.gold || {};
  const gd = it.result && it.result.rows[it.result.default_run].gold_derived;
  let rows;
  if (task === 'cls') rows = [['유형', h('strong', {}, it.label)]];
  if (task === 'ext') {
    rows = [['게임 ID', none(g.game_id, '없음 (null)')], ['대상 닉네임', none((g.target_nicknames || []).join(', '))],
      ['묘사로만 지목', yn(g.target_description_only)], ['신고 내용', g.content_present ? '있음' : '없음'],
      g.content_present ? ['내용 키워드', h('span', {}, (g.content_keywords || []).map((grp) => h('span', { class: 'kw' }, grp.join(' | '))))] : null];
  }
  if (task === 'inv') {
    rows = [['게임 ID', none(g.game_id, '없음 (null)')], ['게임 특정', g.game_id_source],
      ['대상', none(Object.entries(g.target_sources || {}).map(([n, s]) => `${n} (${s})`).join(', '))]];
  }
  if (task === 'score') {
    rows = [['행위 구체성', `${g.specificity}/2`], ['기록 대조', h('strong', {}, g.corroboration)], ['심각도', `${g.severity}/3`],
      gd ? ['코드 계산', `증거 ${gd.evidence_total}/8 ${gd.evidence_level} · 우선순위 ${gd.priority_level} (${gd.priority_score}/7) · 이력 ${gd.h}/2${gd.needs_supplement ? ' · 보완 필요' : ''}`] : null,
      it.confidence ? ['정답 확신도', CONF[it.confidence] || it.confidence] : null];
  }
  return [kv(rows), blk('정답 근거', h('p', { class: 'small' }, it.rationale))];
}

function predBody(task, L) {
  const p = L.pred || {};
  const c = L.correct || {};
  if (L.error || !L.pred) {
    return [h('div', { class: 'form-error' }, `오류: ${L.error || '출력 없음'}`), L.raw_excerpt ? h('pre', { class: 'md' }, L.raw_excerpt) : null];
  }
  if (task === 'cls') return [kv([['유형', line(h('strong', {}, p.category), c === true)], ['모델 근거', p.basis]])];
  if (task === 'ext') {
    const content = p.content || {};
    return [kv([
      ['게임 ID', line(none(p.game_id, '없음 (null)') + (p.game_id_raw && p.game_id_raw !== p.game_id ? ` (원문 표기 ${p.game_id_raw})` : ''), c.game_id)],
      ['대상', line(targetsText(p.targets), c.target_set)],
      ['묘사로만 지목', line((p.targets || []).some((t) => !t.nickname && t.description) ? '있음' : '없음', c.desc_only)],
      ['신고 내용', line(none(content.summary), c.content_presence)],
      content.claims && content.claims.length ? ['개별 주장', h('ul', { class: 'plain' }, content.claims.map((x) => h('li', {}, x)))] : null,
      L.kw_recall != null ? ['키워드 재현', `${Math.round(L.kw_recall * 100)}% (참고 지표, 완전 일치 기준 아님)`] : null,
      L.hallucinated_nicknames && L.hallucinated_nicknames.length ? ['신고문에 없는 닉네임', h('span', { class: 'bad' }, L.hallucinated_nicknames.join(', '))] : null,
    ])];
  }
  if (task === 'inv') {
    return [kv([
      ['게임 ID', line(none(p.game_id, '없음 (null)'), c.game_id)],
      ['게임 특정', line(p.game_id_source, c.game_id_source)],
      ['대상', line(targetsText(p.targets, true), c.target_set && c.target_sources !== false)],
      p.unresolved && p.unresolved.length ? ['미특정', p.unresolved.join(', ')] : null,
      ['모델 메모', p.note],
    ]),
    blk(`도구 호출 ${(L.tool_calls || []).length}회 · ${L.rounds}라운드`, h('ul', { class: 'toolcalls' },
      (L.tool_calls || []).map((t) => h('li', { class: t.is_error ? 'err' : '' }, `${t.name}(${JSON.stringify(t.input)})${t.is_error ? ' → 오류' : ''}`))))];
  }
  if (task === 'score') {
    const po = L.pred_output || {};
    const pd = L.pred_derived || {};
    return [kv([
      ['행위 구체성', line(`${p.specificity}/2`, c.specificity)],
      ['기록 대조', line(h('strong', {}, p.corroboration), c.corroboration)],
      ['심각도', line(`${p.severity}/3`, c.severity)],
      ['우선순위', line(`${pd.priority_level} (${pd.priority_score}/7) · 증거 ${pd.evidence_total}/8 ${pd.evidence_level}`, c.priority_level)],
      ['보완 필요', line(yn(pd.needs_supplement), c.needs_supplement)],
    ]),
    blk('모델 근거', h('ul', { class: 'plain' },
      h('li', {}, h('strong', {}, '구체성: '), (po.specificity || {}).basis || ''),
      h('li', {}, h('strong', {}, '기록 대조: '), (po.corroboration || {}).basis || ''),
      h('li', {}, h('strong', {}, '심각도: '), (po.severity || {}).basis || ''))),
    po.review_note ? blk('검토 메모', h('p', { class: 'small' }, po.review_note)) : null];
  }
  return [];
}

function resultBadge(res) {
  if (!res) return h('span', { class: 'res none' }, '실행 기록 없음');
  const all = res.n_correct === res.n_runs;
  return h('span', { class: `res ${all ? 'ok' : 'ng'}`, title: res.runs.map((r) => `${r.run_id} ${r.correct ? '정답' : '오답'}`).join('\n') },
    `${res.n_runs}회 중 ${res.n_correct}회 정답`);
}

function gameRef(task, it) {
  if (task === 'inv') return { gid: (it.gold || {}).game_id, targets: (it.gold || {}).target_nicknames || [] };
  if (task === 'score') {
    const rs = (it.upstream || {}).resolution || {};
    return { gid: rs.game_id, targets: (rs.targets || []).map((t) => t.nickname) };
  }
  return { gid: null, targets: [] };
}

function itemCard(task, it) {
  const res = it.result;
  const miss = res && res.n_correct < res.n_runs;
  const { gid, targets } = gameRef(task, it);
  const box = h('div', { class: 'body' }, h('p', { class: 'note' }, '불러오는 중…'));
  const game = gid ? h('details', { class: 'zone gamebox' }, h('summary', {}, h('span', {}, `참조 게임 기록 ${gid}`), h('span', { class: 'sub' }, 'DB 원본, 정답 확인용')), box) : null;
  if (game) {
    game.addEventListener('toggle', async () => {
      if (!game.open || game.dataset.loaded) return;
      game.dataset.loaded = '1';
      try { box.replaceChildren(...matchView(await api(`/api/evals/matches/${encodeURIComponent(gid)}?reporter_account=${encodeURIComponent(it.reporter_account || '')}`), targets)); }
      catch (e) { box.replaceChildren(h('div', { class: 'form-error' }, e.message)); delete game.dataset.loaded; }
    });
  }
  let pred = null;
  if (res) {
    // 실행 기록을 누르면 그 실행의 답으로 바꿔 보여준다. 처음에는 틀린 실행(있으면) 또는 가장 최근 실행.
    const body = h('div', { class: 'body' });
    const sub = h('span', { class: 'sub' });
    const show = (runId) => {
      const row = res.rows[runId];
      const latest = runId === res.runs[res.runs.length - 1].run_id;
      sub.textContent = `${row.correct === true || (row.correct || {}).item ? '맞은' : '틀린'} 실행 ${runId}의 답${latest ? ' (가장 최근)' : ''}`;
      body.replaceChildren(
        h('div', { class: 'runs', role: 'group', 'aria-label': '실행 선택' }, h('span', { class: 'lbl' }, '실행'),
          res.runs.map((r) => h('button', {
            type: 'button', class: `mk ${r.correct ? 'ok' : 'ng'} ${r.run_id === runId ? 'on' : ''}`, 'aria-pressed': String(r.run_id === runId),
            onclick: () => show(r.run_id),
          }, `${r.run_id} ${r.correct ? '✓ 정답' : '✗ 오답'}`))),
        ...predBody(task, row));
    };
    show(res.default_run);
    pred = h('details', { class: 'zone ai', open: miss }, h('summary', {}, h('span', {}, '모델 답'), sub), body);
  }
  return h('article', { class: `ecard ${miss ? 'miss' : ''}`, id: `item-${it.id}` },
    h('header', {}, h('span', { class: 'id mono' }, it.id), h('span', { class: `tag d-${it.difficulty}` }, DIFF[it.difficulty] || it.difficulty), resultBadge(res),
      h('span', { class: 'tags' }, (it.tags || []).map((t) => h('span', { class: 'tag light' }, t)))),
    h('div', { class: 'ecols' }, zone('claim', '입력', '모델이 받는 내용', ...inputBody(task, it)), zone('fact', '정답', '라벨러가 정한 기준', ...goldBody(task, it))),
    pred,
    game);
}

function matchView(d, targets) {
  const m = d.match;
  const tset = new Set(targets);
  const ref = d.reference || {};
  const cell = (v, hot) => h('td', { class: `num ${hot ? 'hot' : ''}` }, v);
  return [
    kv([['정보', `${m.mode} · ${m.started_at.replace('T', ' ')} 시작 · ${m.duration} · ${m.winner} 승`],
      ['신고자', none(d.reporter)], ['대상', none(targets.map((t) => `★ ${t}`).join(', '))]]),
    blk('참가자 (빨간 값: 잠수 60초 이상, 상위 1% 기준을 넘는 명중률·반응, 새 기기)', h('div', { class: 'tablewrap' }, h('table', { class: 'grid' },
      h('thead', {}, h('tr', {}, ['팀', '역할', '영웅', '닉네임', 'K/D/A', 'CS', '피해량', '잠수(초)', '끊김', '명중률', '반응(ms)', '접속'].map((x, i) => h('th', { class: i >= 4 && i <= 10 && i !== 8 ? 'num' : '' }, x)))),
      h('tbody', {}, m.participants.map((p) => h('tr', { class: `${tset.has(p.nickname) ? 'target' : ''} ${p.nickname === d.reporter ? 'reporter' : ''}` },
        h('td', {}, p.team), h('td', {}, p.role), h('td', {}, p.hero), h('td', {}, (tset.has(p.nickname) ? '★ ' : '') + p.nickname),
        cell(`${p.kills}/${p.deaths}/${p.assists}`), cell(p.cs), cell(p.damage), cell(p.afk_sec, p.afk_sec >= 60),
        h('td', { class: p.disconnects.length ? 'hot' : '' }, p.disconnects.map(([a, b]) => `${a}-${b || '종료'}`).join(', ') || '-'),
        cell(p.skill_hit_rate.toFixed(2), p.skill_hit_rate >= (ref.skill_hit_rate_top1pct || 1)),
        cell(p.avg_reaction_ms, p.avg_reaction_ms <= (ref.avg_reaction_ms_top1pct || 0)),
        h('td', { class: p.login.new_device ? 'hot' : '' }, `${p.login.region} · ${p.login.device}${p.login.new_device ? ' (새 기기)' : ''}`))))))),
    blk(`타임라인 ${(m.timeline || []).length}건`, (m.timeline || []).length ? h('ul', { class: 'events' }, m.timeline.map((e) => h('li', { style: tset.has(e.nickname) ? '' : 'opacity:0.6' },
      h('span', { class: 'tm' }, e.time), h('span', { class: 'ev' }, `${tset.has(e.nickname) ? '★ ' : ''}${e.nickname} ${e.event}`), h('span', {}, e.detail || '')))) : h('p', { class: 'note' }, '기록된 이벤트 없음')),
    blk(`채팅 ${(m.chat || []).length}줄 (음성 채팅은 기록되지 않음)`, (m.chat || []).length ? h('ul', { class: 'chatlog' }, m.chat.map((c) => h('li', { class: tset.has(c.nickname) ? 't' : '' },
      h('span', { class: 'tm' }, c.time), h('span', { class: 'sc' }, c.scope), h('span', { class: 'nk' }, `${tset.has(c.nickname) ? '★ ' : ''}${c.nickname}`), h('span', {}, c.text)))) : h('p', { class: 'note' }, '채팅 없음')),
  ];
}

// ---------------------------------------------------------------------------
function renderList() {
  const rows = current.items.filter(visible);
  $('#shown').textContent = `${rows.length}/${current.items.length}문항 표시`;
  $('#items').replaceChildren(...(rows.length ? rows.map((it) => itemCard(current.task, it)) : [h('div', { class: 'panel' }, h('div', { class: 'empty-box' }, '조건에 맞는 문항이 없습니다.'))]));
}

function renderDetail() {
  $('#detail').replaceChildren(...renderHead(current), renderToolbar(current), h('div', { class: 'items', id: 'items' }));
  renderList();
}

async function selectSet(file) {
  try {
    current = await api(`/api/evals/sets/${encodeURIComponent(file)}`);
  } catch (e) {
    $('#detail').replaceChildren(h('div', { class: 'panel' }, h('div', { class: 'form-error' }, e.message)));
    return;
  }
  Object.assign(flt, { difficulty: '전체', result: '전체', group: '전체', q: '' });
  if (location.hash.slice(1) !== file) history.replaceState(null, '', `#${file}`);
  renderSets();
  renderDetail();
  window.scrollTo(0, 0);
}

(async () => {
  await setupTop();
  ({ sets } = await api('/api/evals'));
  renderSets();
  const want = decodeURIComponent(location.hash.slice(1));
  const first = sets.find((s) => s.file === want) || sets.find((s) => s.representative) || sets[0];
  if (first) await selectSet(first.file);
})();
