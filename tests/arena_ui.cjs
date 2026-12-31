const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')

// Run the actual UI handlers against a minimal DOM and a paged bridge.
function element(extra = {}) {
  const attrs = new Map()
  return {
    children: [], value: '', dataset: {}, hidden: false, inert: false,
    append(...items) { this.children.push(...items) },
    replaceChildren(...items) { this.children = items },
    setAttribute(k, v) { attrs.set(k, String(v)) },
    getAttribute(k) { return attrs.get(k) ?? null },
    addEventListener() {},
    ...extra,
  }
}
const elements = new Map()
function getElementById(id) {
  if (!elements.has(id)) elements.set(id, element())
  return elements.get(id)
}
const mainEl = element()
const navTabs = ['arena', 'board', 'h2h', 'runs', 'export'].map(panel => element({dataset: {panel}}))
let keydown
const document = {
  getElementById, createElement: () => element(), createTextNode: String,
  querySelector: sel => sel === 'main' ? mainEl : null,
  querySelectorAll: sel => sel === 'nav button' ? navTabs : [],
  addEventListener(type, fn) { if (type === 'keydown') keydown = fn },
}

let releasePending = null
const invokedTools = []
const invoke = async (tool, args = {}) => {
  invokedTools.push(tool)
  if (tool === 'leaderboard_get') {
    await new Promise(resolve => { releasePending = resolve })
    return {leaderboard: [], total: 0}
  }
  const offset = args.offset || 0
  return {
    models: ['A', offset ? 'C' : 'B'], total: 2, total_matchups: 2,
    pairs: [{model_a: 'A', model_b: offset ? 'C' : 'B', games: 1,
      a_wins: 0, b_wins: 0, ties: 1, a_win_rate: 0.5}],
  }
}
const source = fs.readFileSync('ui/app.js', 'utf8')
  .replace(/^import .*$/m, '').replace('action(() => refresh())', '')
const votes = []
const context = vm.createContext({document, connect: () => ({invoke}), votes})
vm.runInContext(source, context)

async function test() {
  await context.renderHeadToHead()
  const table = getElementById('h2h-matrix').children[0]
  assert.equal(table.children[1].children.length, 3)
  assert.equal(table.children[1].children[2].children[1].className, 'h2h-even')

  // Verify busy tab navigation queues & coalesces pendingView and manages aria-busy + inert
  invokedTools.length = 0
  const boardTab = navTabs.find(t => t.dataset.panel === 'board')
  const runsTab = navTabs.find(t => t.dataset.panel === 'runs')
  const h2hTab = navTabs.find(t => t.dataset.panel === 'h2h')

  const firstNav = boardTab.onclick()
  assert.equal(mainEl.inert, true)
  assert.equal(mainEl.getAttribute('aria-busy'), 'true')

  // Click two tabs while busy: first 'runs', then 'h2h' -> must coalesce to 'h2h' (no dropped click!)
  runsTab.onclick()
  h2hTab.onclick()
  assert.equal(vm.runInContext('pendingView', context), 'h2h')

  // Release the in-flight leaderboard fetch and wait for queued h2h navigation to settle
  releasePending()
  await firstNav
  await new Promise(resolve => setTimeout(resolve, 20))
  assert.equal(vm.runInContext('activePanel', context), 'h2h')
  assert.equal(vm.runInContext('pendingView', context), null)
  assert.equal(mainEl.inert, false)
  assert.equal(mainEl.getAttribute('aria-busy'), 'false')
  assert.deepEqual(invokedTools, ['leaderboard_get', 'head_to_head', 'head_to_head'])

  // Switch back to arena before testing keyboard voting shortcuts
  vm.runInContext(`
    show('arena')
    matches = [1, 2].map(id => ({id, blind: true, a: {}, b: {}}))
    el('matches').value = '1'
    battle()
    draftNote = 'first only'
    selectedRubricTags.add('code')
    battle()
    castVote = (m, choice) => votes.push([m.id, choice, draftNote, selectedRubricTags.size].join('/'))
  `, context)
  const press = (key, extra) => keydown({key, preventDefault() {}, ...extra})
  for (const extra of [{repeat: true}, {isComposing: true}, {defaultPrevented: true},
    {ctrlKey: true}, {target: {tagName: 'INPUT'}}]) press('1', extra)
  press('1')
  getElementById('matches').value = '2'
  context.battle()
  press('2')
  press('T')
  assert.deepEqual(votes, ['1/a/first only/1', '2/b//0', '2/tie//0'])
}
test().catch(err => { console.error(err); process.exitCode = 1 })
