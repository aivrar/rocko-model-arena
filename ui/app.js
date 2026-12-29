import {connect} from './bridge.js'

const {invoke} = connect()
const el = id => document.getElementById(id)
const tabs = document.querySelectorAll('nav button')
let matches = [], suites = [], busy = false

function node(tag, text, cls = '') {
  const item = document.createElement(tag)
  item.textContent = text
  item.className = cls
  return item
}

function show(panel) {
  for (const tab of tabs) {
    const active = panel === tab.dataset.panel
    tab.setAttribute('aria-pressed', String(active))
    el(tab.dataset.panel).hidden = !active
  }
}

async function action(work) {
  if (busy) return
  busy = true
  document.querySelector('main').inert = true
  el('error').textContent = ''
  try {
    await work()
  } catch (err) {
    el('error').textContent = err.message
  } finally {
    document.querySelector('main').inert = false
    busy = false
  }
}

async function list(tool, key) {
  const rows = []
  while (true) {
    const page = await invoke(tool, {offset: rows.length})
    rows.push(...page[key])
    if (rows.length >= page.total || !page[key].length) return rows
  }
}

function options(id, rows, label, selected) {
  const select = el(id)
  select.replaceChildren(...rows.map(row => new Option(label(row), row.id)))
  if (rows.some(row => row.id === selected)) select.value = selected
}

function metrics(item) {
  const row = node('div', '', 'metrics')
  row.append(node('span', item.local ? '$0.00 Local' : 'Remote / mixed', item.local ? 'local' : ''),
    node('span', item.tps + ' tok/s'), node('span', item.latency_ms + ' ms'))
  return row
}

function current() {
  return matches.find(m => m.id === Number(el('matches').value))
}

function voteButton(m, choice, label) {
  const button = node('button', label, 'primary')
  button.onclick = () => action(async () => {
    const {matchup} = await invoke('matchup_vote', {matchup_id: m.id, vote: choice})
    Object.assign(m, matchup)
    battle()
    await refresh(m.id)
  })
  return button
}

function battle() {
  el("remove").textContent = "Delete"
  const m = current()
  const root = el('battle')
  root.replaceChildren()
  el('remove').disabled = !m
  if (!m) {
    root.append(node('p', 'Open Prompt Suites & New Run to add your first comparison.'))
    return
  }
  const verdict = m.blind ? 'Blind matchup' : m.vote === 'tie' ? 'Draw' : 'Winner · ' + m.vote.toUpperCase()
  const grid = node('div', '', 'grid')
  root.append(node('small', verdict), node('h2', m.prompt), grid)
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
    if (m.blind) card.append(voteButton(m, key, 'Vote ' + key.toUpperCase()))
    grid.append(card)
  }
  if (m.blind) root.append(voteButton(m, 'tie', 'Call a tie'))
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
  options('suites', suites, s => s.name, sid)
  fillSuite()
}

async function board() {
  const rows = await list('leaderboard_get', 'leaderboard')
  const root = el('ranks')
  root.replaceChildren()
  if (!rows.length) root.append('Vote to start ranking models.')
  rows.forEach((item, index) => {
    const card = node('article', '', 'rank')
    const gauge = node('progress', '')
    gauge.max = Math.max(100, ...rows.map(r => Math.abs(r.elo - 1500) * 2))
    gauge.value = gauge.max / 2 + item.elo - 1500
    gauge.setAttribute('aria-label', 'Relative rating')
    card.append(node('strong', '#' + (index + 1) + '   ' + item.model),
      node('b', item.elo + ' Elo'), gauge, metrics(item),
      node('span', item.games + ' played · ' + item.wins + ' wins · ' + item.ties + ' ties'))
    root.append(card)
  })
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
  for (const [key, title, type, max] of [
    ['model', 'Model', 'text', 100], ['response', 'Response', 'textarea', 7000],
    ['tps', 'Tokens / second', 'number'], ['latency_ms', 'Latency (ms)', 'number'],
    ['local', 'Local inference', 'checkbox']
  ]) {
    const label = node('label', title)
    const input = document.createElement(type === 'textarea' ? type : 'input')
    if (type !== 'textarea') input.type = type
    input.name = side + key
    input.required = type !== 'checkbox'
    if (max) input.maxLength = max
    if (type === 'number') Object.assign(input, {min: 0, max: 10000000, step: 'any'})
    label.append(input)
    panel.append(label)
  }
  el('inputs').append(panel)
}

el('suite').onsubmit = event => {
  event.preventDefault()
  action(async () => {
    const {suite} = await invoke('suite_save', Object.fromEntries(new FormData(el('suite'))))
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
    const side = k => ({
      model: data.get(k+'model'), response: data.get(k+'response'), local: data.has(k+'local'),
      tps: Number(data.get(k+'tps')), latency_ms: Number(data.get(k+'latency_ms'))
    })
    const {matchup} = await invoke('matchup_record', {suite_id, a: side('a'), b: side('b')})
    el('run').reset()
    await refresh(matchup.id)
    show('arena')
    window.scrollTo(0, 0)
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
el('matches').onchange = () => {
  el('remove').textContent = 'Delete'
  battle()
}
el('diff').onchange = battle
el('format').onchange = () => action(scorecard)
el('suites').onchange = fillSuite
for (const tab of tabs) tab.onclick = () => action(async () => {
  const panel = tab.dataset.panel
  show(panel)
  el('remove').textContent = 'Delete'
  if (panel === 'board') await board()
  if (panel === 'export') await scorecard()
  if (panel === 'arena' && !suites.length) await refresh()
})
show('arena')
action(() => refresh())
