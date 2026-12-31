const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')

// Run the actual UI handlers against a minimal DOM and a paged bridge.
function element() {
  return {
    children: [], value: '',
    append(...items) { this.children.push(...items) },
    replaceChildren(...items) { this.children = items },
    setAttribute() {}, addEventListener() {},
  }
}
const elements = new Map()
function getElementById(id) {
  if (!elements.has(id)) elements.set(id, element())
  return elements.get(id)
}
let keydown
const document = {
  getElementById, createElement: element, createTextNode: String,
  querySelectorAll: () => [],
  addEventListener(type, fn) { if (type === 'keydown') keydown = fn },
}
const invoke = async (tool, {offset}) => ({
  models: ['A', offset ? 'C' : 'B'], total: 2, total_matchups: 2,
  pairs: [{model_a: 'A', model_b: offset ? 'C' : 'B', games: 1,
    a_wins: 0, b_wins: 0, ties: 1, a_win_rate: 0.5}],
})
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
  vm.runInContext(`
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
