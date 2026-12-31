import {connect} from './bridge.js'

const {invoke} = connect()
const el = id => document.getElementById(id)
const tabs = document.querySelectorAll('nav button')
const RUBRIC_TAGS = ['accuracy', 'reasoning', 'code', 'clarity', 'concise', 'style']

let matches = []
let suites = []
let activePanel = 'arena'
let busy = false
let pendingView = null
let selectedRubricTags = new Set()
let draftNote = ''
let draftMatchId

function node(tag, text, cls = '') {
  const item = document.createElement(tag)
  if (text !== undefined && text !== null) item.textContent = String(text)
  if (cls) item.className = cls
  return item
}

function show(panel) {
  activePanel = panel
  for (const tab of tabs) {
    const active = panel === tab.dataset.panel
    tab.setAttribute('aria-pressed', String(active))
    el(tab.dataset.panel).hidden = !active
  }
}

async function loadPanel(panel) {
  show(panel)
  el('remove').textContent = 'Delete'
  if (panel === 'board') await board()
  if (panel === 'h2h') await renderHeadToHead()
  if (panel === 'export') await scorecard()
  if (panel === 'arena' && !suites.length) await refresh()
}

function navigateTo(panel) {
  if (busy) {
    pendingView = panel
    return
  }
  return action(() => loadPanel(panel))
}

async function action(work) {
  if (busy) return
  busy = true
  const view = document.querySelector?.('main')
  if (view) {
    view.inert = true
    view.setAttribute('aria-busy', 'true')
  }
  el('error').textContent = ''
  el('notice').textContent = ''
  try {
    await work()
  } catch (err) {
    el('error').textContent = err.message
  } finally {
    if (view) {
      view.inert = false
      view.setAttribute('aria-busy', 'false')
    }
    busy = false
    if (pendingView !== null) {
      const nextPanel = pendingView
      pendingView = null
      action(() => loadPanel(nextPanel))
    }
  }
}

async function list(tool, key, extra = {}) {
  const rows = []
  while (true) {
    const page = await invoke(tool, {...extra, offset: rows.length})
    rows.push(...page[key])
    if (rows.length >= page.total || !page[key].length) return rows
  }
}

function options(id, rows, label, selected) {
  const select = el(id)
  select.replaceChildren(...rows.map(row => new Option(label(row), row.id)))
  if (rows.some(row => row.id === selected)) select.value = selected
}

function formatCost(cost) {
  if (typeof cost !== 'number' || !Number.isFinite(cost)) return null
  return cost === 0 ? '$0/1k' : '$' + cost.toFixed(cost < 0.01 ? 4 : 3) + '/1k'
}

function metrics(item) {
  const row = node('div', '', 'metrics tabular')
  row.append(
    node('span', item.local ? '$0.00 Local' : 'Remote / mixed', item.local ? 'local' : ''),
    node('span', item.tps + ' tok/s'),
    node('span', item.latency_ms + ' ms')
  )
  if (typeof item.efficiency_score === 'number') {
    row.append(node('span', 'Eff ' + item.efficiency_score, 'eff'))
  }
  if (item.family) {
    row.append(node('span', item.family, 'family'))
  }
  const costLabel = formatCost(item.cost_per_1k_tok)
  if (costLabel && !(item.local && item.cost_per_1k_tok === 0)) {
    row.append(node('span', costLabel))
  }
  return row
}

function current() {
  return matches.find(m => m.id === Number(el('matches').value))
}

async function castVote(m, choice) {
  if (!m || !m.blind) return
  await action(async () => {
    const payload = {matchup_id: m.id, vote: choice}
    if (selectedRubricTags.size) {
      payload.rubric_tags = RUBRIC_TAGS.filter(t => selectedRubricTags.has(t))
    }
    const cleanNote = draftNote.trim()
    if (cleanNote) payload.note = cleanNote
    const {matchup} = await invoke('matchup_vote', payload)
    Object.assign(m, matchup)
    selectedRubricTags.clear()
    draftNote = ''
    battle()
    await refresh(m.id)
  })
}

function voteButton(m, choice, label, shortcut) {
  const button = node('button', '', 'primary vote-btn')
  button.type = 'button'
  button.append(document.createTextNode(label + ' '), node('kbd', shortcut))
  button.addEventListener('click', () => castVote(m, choice))
  return button
}

function buildRubricEditor() {
  const box = node('div', '', 'rubric-box')
  const header = node('div', '', 'rubric-header')
  header.append(
    node('small', 'Optional rubric criteria & judge note'),
    node('span', 'Shortcuts: 1 Vote A · 2 Vote B · T Tie', 'kbd-legend')
  )
  const pills = node('div', '', 'pill-row')
  for (const tag of RUBRIC_TAGS) {
    const btn = node('button', tag, 'rubric-pill')
    btn.type = 'button'
    btn.setAttribute('aria-pressed', String(selectedRubricTags.has(tag)))
    btn.addEventListener('click', () => {
      if (selectedRubricTags.has(tag)) selectedRubricTags.delete(tag)
      else selectedRubricTags.add(tag)
      btn.setAttribute('aria-pressed', String(selectedRubricTags.has(tag)))
    })
    pills.append(btn)
  }
  const noteInput = document.createElement('input')
  noteInput.type = 'text'
  noteInput.maxLength = 500
  noteInput.placeholder = 'Optional note on why this answer won (saved with vote)…'
  noteInput.value = draftNote
  noteInput.className = 'note-input'
  noteInput.setAttribute('aria-label', 'Judge note')
  noteInput.addEventListener('input', () => {
    draftNote = noteInput.value
  })
  box.append(header, pills, noteInput)
  return box
}

function battle() {
  el('remove').textContent = 'Delete'
  const m = current()
  if (draftMatchId !== m?.id) {
    draftMatchId = m?.id
    selectedRubricTags.clear()
    draftNote = ''
  }
  const root = el('battle')
  root.replaceChildren()
  el('remove').disabled = !m
  if (!m) {
    root.append(node('p', 'Open Prompt Suites & New Run to add your first comparison.'))
    return
  }
  const verdict = m.blind ? 'Blind matchup' : m.vote === 'tie' ? 'Draw' : 'Winner · ' + m.vote.toUpperCase()
  const grid = node('div', '', 'grid')
  root.append(node('small', verdict), node('h2', m.prompt))
  if (!m.blind && ((m.rubric_tags && m.rubric_tags.length) || m.note)) {
    const meta = node('div', '', 'judged-meta')
    if (m.rubric_tags && m.rubric_tags.length) {
      const chips = node('div', '', 'pill-row')
      for (const tag of m.rubric_tags) chips.append(node('span', tag, 'rubric-tag'))
      meta.append(chips)
    }
    if (m.note) meta.append(node('p', 'Note: ' + m.note, 'judge-note'))
    root.append(meta)
  }
  if (m.blind) root.append(buildRubricEditor())
  root.append(grid)
  const split = text => text.split(/(\s+)/u)
  for (const key of ['a', 'b']) {
    const side = m[key]
    const card = node('article', '', m.vote === key ? 'winner' : '')
    card.append(node('small', 'Response ' + key))
    if (!m.blind) card.append(node('h3', side.model), metrics(side))
    const answer = node('pre', side.response)
    if (el('diff').checked) {
      const other = new Set(split(m[key === 'a' ? 'b' : 'a'].response))
      answer.replaceChildren(...split(side.response).map(word =>
        !word.trim() || other.has(word) ? word : node('mark', word)))
    }
    card.append(answer)
    if (m.blind) card.append(voteButton(m, key, 'Vote ' + key.toUpperCase(), key === 'a' ? '1' : '2'))
    grid.append(card)
  }
  if (m.blind) root.append(voteButton(m, 'tie', 'Call a tie', 'T'))
}

function filteredSuites() {
  const q = (el('suite-filter')?.value || '').trim().toLowerCase()
  if (!q) return suites
  return suites.filter(s =>
    s.name.toLowerCase().includes(q) || s.prompt.toLowerCase().includes(q)
  )
}

function renderSuitesSelect(selectedId) {
  const visible = filteredSuites()
  const countBadge = el('suite-filter-count')
  if (countBadge) {
    countBadge.textContent = visible.length === suites.length
      ? suites.length + (suites.length === 1 ? ' suite' : ' suites')
      : visible.length + ' of ' + suites.length + ' suites'
  }
  options('suites', visible, s => s.name, selectedId)
  fillSuite()
}

function fillSuite() {
  const suite = suites.find(s => s.id === Number(el('suites').value))
  const fields = el('suite').elements
  fields.namedItem('name').value = suite?.name ?? ''
  fields.prompt.value = suite?.prompt ?? ''
}

async function refresh(mid, sid = Number(el('suites').value)) {
  const counts = await invoke('arena_overview')
  el('counts').textContent = counts.matchups + ' matchups   /   ' + counts.voted + ' judged   /   ' + counts.blind + ' blind'
  matches = await list('matchup_list', 'matchups')
  options('matches', matches, m => '#' + m.id + (m.blind ? ' · Blind · ' : ' · Judged · ') + m.prompt.slice(0, 48), mid)
  battle()
  suites = await list('suite_list', 'suites')
  renderSuitesSelect(sid)
}

async function board() {
  const rows = await list('leaderboard_get', 'leaderboard')
  const root = el('ranks')
  root.replaceChildren()
  if (!rows.length) {
    root.append(node('p', 'Vote to start ranking models.'))
    return
  }
  const maxSpan = Math.max(100, ...rows.map(r => Math.abs(r.elo - 1500) * 2))
  rows.forEach((item, index) => {
    const card = node('article', '', 'rank')
    const gauge = node('progress', '')
    gauge.max = maxSpan
    gauge.value = gauge.max / 2 + item.elo - 1500
    gauge.setAttribute('aria-label', 'Relative rating')
    const ciText = '95% Win CI: ' + (item.ci_low * 100).toFixed(1) + '%–' + (item.ci_high * 100).toFixed(1) + '%'
    const record = item.games + ' played · ' + item.wins + 'W–' + item.losses + 'L–' + item.ties + 'T · ' + ciText
    card.append(
      node('strong', '#' + (index + 1) + '   ' + item.model),
      node('b', item.elo + ' Elo', 'tabular'),
      gauge,
      metrics(item),
      node('span', record, 'tabular')
    )
    root.append(card)
  })
}

async function renderHeadToHead() {
  const rubricTag = el('h2h-rubric').value
  const extra = rubricTag ? {rubric_tag: rubricTag} : {}
  const pairs = []
  const modelNames = new Set()
  let totalMatchups = 0
  while (true) {
    const page = await invoke('head_to_head', {...extra, offset: pairs.length})
    for (const model of page.models) modelNames.add(model)
    totalMatchups = page.total_matchups ?? totalMatchups
    pairs.push(...page.pairs)
    if (pairs.length >= page.total || !page.pairs.length) break
  }

  const models = [...modelNames]
  const meta = el('h2h-meta')
  meta.textContent = rubricTag
    ? totalMatchups + ' judged matchups tagged "' + rubricTag + '" across ' + models.length + ' models.'
    : totalMatchups + ' judged matchups across ' + models.length + ' models.'

  const matrixWrap = el('h2h-matrix')
  const pairList = el('h2h-pairs')
  matrixWrap.replaceChildren()
  pairList.replaceChildren()

  if (!pairs.length || !models.length) {
    matrixWrap.append(node('p', rubricTag ? 'No judged matchups match this rubric criterion yet.' : 'Vote on matchups to populate the head-to-head matrix.'))
    return
  }

  const lookup = new Map()
  for (const p of pairs) {
    lookup.set(p.model_a + '\0' + p.model_b, {w: p.a_wins, l: p.b_wins, t: p.ties, g: p.games, rate: p.a_win_rate})
    lookup.set(p.model_b + '\0' + p.model_a, {
      w: p.b_wins,
      l: p.a_wins,
      t: p.ties,
      g: p.games,
      rate: Number(((p.b_wins + 0.5 * p.ties) / p.games).toFixed(4)),
    })
  }

  const table = node('table', '', 'h2h-table tabular')
  const thead = document.createElement('thead')
  const headRow = document.createElement('tr')
  headRow.append(node('th', 'Row vs Col'))
  for (const colModel of models) {
    const th = node('th', colModel)
    th.title = colModel
    headRow.append(th)
  }
  thead.append(headRow)
  table.append(thead)

  const tbody = document.createElement('tbody')
  for (const rowModel of models) {
    const tr = document.createElement('tr')
    const rowHead = node('th', rowModel)
    rowHead.scope = 'row'
    rowHead.title = rowModel
    tr.append(rowHead)
    for (const colModel of models) {
      if (rowModel === colModel) {
        tr.append(node('td', '—', 'h2h-diag'))
        continue
      }
      const rec = lookup.get(rowModel + '\0' + colModel)
      if (!rec) {
        tr.append(node('td', '·', 'h2h-empty'))
        continue
      }
      const pct = Math.round(rec.rate * 100)
      const cls = rec.rate > 0.5 ? 'h2h-win' : rec.rate < 0.5 ? 'h2h-loss' : 'h2h-even'
      const td = node('td', '', cls)
      td.title = rowModel + ' vs ' + colModel + ': ' + rec.w + 'W-' + rec.l + 'L-' + rec.t + 'T (' + pct + '%)'
      td.append(
        node('div', rec.w + '-' + rec.l + '-' + rec.t, 'h2h-score'),
        node('span', pct + '%', 'h2h-pct')
      )
      tr.append(td)
    }
    tbody.append(tr)
  }
  table.append(tbody)
  matrixWrap.append(table)

  for (const p of pairs) {
    const card = node('article', '', 'pair-card tabular')
    card.append(
      node('strong', p.model_a + '  vs  ' + p.model_b),
      node('span', p.a_wins + 'W – ' + p.b_wins + 'L – ' + p.ties + 'T  (' + (p.a_win_rate * 100).toFixed(1) + '% for first · ' + p.games + ' games)')
    )
    pairList.append(card)
  }
}

async function scorecard() {
  const format = el('format').value
  const link = el('download')
  URL.revokeObjectURL(link.href)
  link.removeAttribute('href')
  el('preview').value = ''
  let offset = 0
  const parts = []
  while (true) {
    const page = await invoke('scorecard_export', {format, offset})
    if (format === 'json') parts.push(...JSON.parse(page.content))
    else parts.push(offset ? page.content.split('\n').slice(4).join('\n') : page.content)
    offset += page.count
    if (offset >= page.total || !page.count) break
  }
  const text = format === 'json' ? JSON.stringify(parts, null, 2) : parts.join('')
  el('preview').value = text
  link.href = URL.createObjectURL(new Blob([text], {type: 'text/plain;charset=utf-8'}))
  link.download = format === 'json' ? 'arena.json' : 'arena.md'
}

for (const side of ['a', 'b']) {
  const panel = node('article', '')
  panel.append(node('small', side === 'a' ? 'First run' : 'Second run'))
  for (const [key, title, type, max, required] of [
    ['model', 'Model', 'text', 100, true],
    ['family', 'Model family (optional)', 'text', 60, false],
    ['response', 'Response', 'textarea', 7000, true],
    ['tps', 'Tokens / second', 'number', null, true],
    ['latency_ms', 'Latency (ms)', 'number', null, true],
    ['cost_per_1k_tok', 'Cost / 1k tok USD (optional)', 'number', null, false],
    ['local', 'Local inference', 'checkbox', null, false],
  ]) {
    const label = node('label', title)
    const input = document.createElement(type === 'textarea' ? type : 'input')
    if (type !== 'textarea') input.type = type
    input.name = side + key
    input.required = required
    if (max) input.maxLength = max
    if (type === 'number') {
      Object.assign(input, {
        min: 0,
        max: key === 'cost_per_1k_tok' ? 1000 : 10000000,
        step: 'any',
      })
    }
    label.append(input)
    panel.append(label)
  }
  el('inputs').append(panel)
}

el('suite-filter').addEventListener('input', () => {
  renderSuitesSelect(Number(el('suites').value))
})

el('suite').onsubmit = event => {
  event.preventDefault()
  action(async () => {
    const {suite} = await invoke('suite_save', Object.fromEntries(new FormData(el('suite'))))
    el('suite-filter').value = ''
    await refresh(current()?.id, suite.id)
    el('inputs').scrollIntoView()
  })
}

el('run').onsubmit = event => {
  event.preventDefault()
  action(async () => {
    const suite_id = Number(el('suites').value)
    const saved = suites.find(s => s.id === suite_id)
    const draft = new FormData(el('suite'))
    if (!saved || draft.get('prompt') !== saved.prompt || draft.get('name') !== saved.name)
      throw new Error('Save the prompt before recording.')
    const data = new FormData(el('run'))
    const side = k => {
      const obj = {
        model: data.get(k + 'model'),
        response: data.get(k + 'response'),
        local: data.has(k + 'local'),
        tps: Number(data.get(k + 'tps')),
        latency_ms: Number(data.get(k + 'latency_ms')),
      }
      const fam = String(data.get(k + 'family') || '').trim()
      if (fam) obj.family = fam
      const rawCost = String(data.get(k + 'cost_per_1k_tok') || '').trim()
      if (rawCost !== '') obj.cost_per_1k_tok = Number(rawCost)
      return obj
    }
    const {matchup} = await invoke('matchup_record', {suite_id, a: side('a'), b: side('b')})
    el('run').reset()
    await refresh(matchup.id)
    show('arena')
    window.scrollTo(0, 0)
  })
}

el('batch-form').onsubmit = event => {
  event.preventDefault()
  action(async () => {
    const raw = el('batch-json').value.trim()
    if (!raw) throw new Error('Paste a JSON object with suites and/or matchups.')
    let parsed
    try {
      parsed = JSON.parse(raw)
    } catch {
      throw new Error('Invalid JSON in batch payload.')
    }
    const res = await invoke('batch_import', parsed)
    el('batch-json').value = ''
    await refresh(res.matchup_ids?.length ? res.matchup_ids[res.matchup_ids.length - 1] : current()?.id)
    el('notice').textContent = 'Imported ' + res.suites_imported + ' suites and ' + res.matchups_imported + ' blind matchups.'
    if (res.matchups_imported > 0) show('arena')
  })
}

el('remove').onclick = () => action(async () => {
  const m = current()
  if (el('remove').textContent !== 'Confirm deletion') {
    el('remove').textContent = 'Confirm deletion'
    return
  }
  el('remove').textContent = 'Delete'
  await invoke('matchup_delete', {matchup_id: m.id})
  await refresh()
})

el('matches').onchange = battle
el('diff').onchange = battle
el('format').onchange = () => action(scorecard)
el('suites').onchange = fillSuite
el('h2h-rubric').onchange = () => action(renderHeadToHead)

for (const tab of tabs) {
  tab.onclick = () => navigateTo(tab.dataset.panel)
}

document.addEventListener('keydown', event => {
  if (busy || activePanel !== 'arena' || event.repeat || event.isComposing || event.defaultPrevented) return
  if (event.ctrlKey || event.metaKey || event.altKey) return
  const target = event.target
  if (target && (
    target.tagName === 'INPUT' ||
    target.tagName === 'TEXTAREA' ||
    target.tagName === 'SELECT' ||
    target.isContentEditable
  )) return
  const m = current()
  if (!m || !m.blind) return
  if (event.key === '1') {
    event.preventDefault()
    castVote(m, 'a')
  } else if (event.key === '2') {
    event.preventDefault()
    castVote(m, 'b')
  } else if (event.key === 't' || event.key === 'T') {
    event.preventDefault()
    castVote(m, 'tie')
  }
})

show('arena')
action(() => refresh())
