const test = require('node:test')
const assert = require('node:assert/strict')
const L = require('../logic.js')

const META = { keys: ['a', 'z', 'k', 'esc', 'enter', '1', 'f5', '/', 'space'], modifiers: ['shift', 'ctrl', 'alt', 'cmd'] }
const config = () => ({
  layer_button: 8,
  default: { bindings: {} },
  layers: [{ name: 'One', apps: null, bindings: { 7: 'enter' } }]
})

test('valid specs have no bad combos', () => {
  assert.deepEqual(L.badCombos('cmd+shift+z esc  enter', META), [])
})

test('unknown keys and modifiers are bad combos', () => {
  assert.deepEqual(L.badCombos('hyper+a cmd+nope esc', META), ['hyper+a', 'cmd+nope'])
})

test('voice actions are not bad combos', () => {
  const meta = { ...META, actions: ['voice:toggle', 'voice:submit'] }
  assert.deepEqual(L.badCombos('voice:toggle esc voice:nope', meta), ['voice:nope'])
  assert.deepEqual(L.badCombos('voice:toggle', META), ['voice:toggle']) // a daemon without voice
})

test('voiceStatus names the wake phrase while idle', () => {
  assert.deepEqual(L.voiceStatus(null, 'hey claude'), ['off', '', ''])
  assert.deepEqual(L.voiceStatus({ state: 'idle' }, 'hey claude'), ['say “hey claude”', 'ok', ''])
  assert.equal(L.voiceStatus({ state: 'idle' }, false)[0], 'ready') // wake phrase off
  assert.equal(L.voiceStatus({ state: 'missing', reason: 'run make voice-setup' }, 'x')[2], 'run make voice-setup')
})

test('problems lists every unsendable combo by layer', () => {
  const c = config()
  c.layers.push({ name: 'Two', apps: null, bindings: { 1: 'esc', 2: 'cmd+q' } })
  assert.deepEqual(L.problems(c, META), ["Two: can't send 'cmd+q'"])
  c.default.bindings[3] = 'hyper+k'
  assert.deepEqual(L.problems(c, META), ["Default: can't send 'hyper+k'", "Two: can't send 'cmd+q'"])
})

test('appsSummary mentions auto-switching only when there are apps', () => {
  assert.equal(L.appsSummary({ apps: null, auto: true }), 'any app')
  assert.equal(L.appsSummary({ apps: ['a', 'b'], auto: false }), '2 apps')
  assert.equal(L.appsSummary({ apps: ['a', 'b'], auto: true }), '2 apps, switches here')
})

test('recorded keys become combos with modifiers in a fixed order', () => {
  assert.equal(L.comboFrom({ code: 'KeyZ', shift: true, cmd: true }, META), 'cmd+shift+z')
  assert.equal(L.comboFrom({ code: 'Digit1', ctrl: true, alt: true }, META), 'ctrl+alt+1')
  assert.equal(L.comboFrom({ code: 'F5' }, META), 'f5')
  assert.equal(L.comboFrom({ code: 'Slash' }, META), '/')
  assert.equal(L.comboFrom({ code: 'Escape' }, META), 'esc')
})

test('keys the daemon cannot send are not recorded', () => {
  assert.equal(L.comboFrom({ code: 'KeyQ' }, META), null) // not in META.keys
  assert.equal(L.comboFrom({ code: 'AudioVolumeUp' }, META), null)
})

test('setBinding sets and clears', () => {
  const layer = config().layers[0]
  L.setBinding(layer, 1, 'esc')
  L.setBinding(layer, 7, '  ')
  assert.deepEqual(layer.bindings, { 1: 'esc' })
})

test('appendCombo chains recorded combos', () => {
  const layer = config().layers[0]
  L.appendCombo(layer, 7, 'esc')
  L.appendCombo(layer, 2, 'cmd+k')
  assert.deepEqual(layer.bindings, { 7: 'enter esc', 2: 'cmd+k' })
})

test('recording a macro replaces the old binding, then appends', () => {
  const layer = config().layers[0]
  for (const [i, combo] of ['cmd+a', 'cmd+c', 'esc'].entries()) L.recordKey(layer, 7, combo, i === 0)
  assert.deepEqual(layer.bindings, { 7: 'cmd+a cmd+c esc' })
})

test('haptics label', () => {
  assert.equal(L.hapticsLabel(null), '…')
  assert.equal(L.hapticsLabel(0), 'off')
  assert.equal(L.hapticsLabel(128), '50%')
  assert.equal(L.hapticsLabel(255), '100%')
})

test('addLayer appends an empty, numbered layer', () => {
  const c = config()
  const index = L.addLayer(c)
  assert.equal(index, 1)
  assert.deepEqual(c.layers[1], { name: 'Layer 2', apps: null, auto: false, bindings: {} })
})

test('setApps parses bundle IDs, empty means any app', () => {
  const layer = config().layers[0]
  L.setApps(layer, 'com.apple.Terminal\n com.mitchellh.ghostty, ')
  assert.deepEqual(layer.apps, ['com.apple.Terminal', 'com.mitchellh.ghostty'])
  L.setApps(layer, '  \n')
  assert.equal(layer.apps, null)
})

test('validLayout needs every spot, each with a distinct button', () => {
  assert.deepEqual(L.validLayout({ ...L.GUESS }), L.GUESS)
  assert.equal(L.validLayout({ ...L.GUESS, 'top-left': 2 }), null) // 2 used twice
  assert.equal(L.validLayout({ ...L.GUESS, 'top-left': 7 }), null) // knob press isn't a button
  assert.equal(L.validLayout(null), null)
})

test('identify walks every spot and builds a layout', () => {
  const id = L.startIdentify(0)
  const presses = [3, 2, 1, 8, 6, 5, 4]
  const done = presses.map(i => L.identifyPress(id, i))
  assert.deepEqual(done, [false, false, false, false, false, false, true])
  assert.deepEqual(id.layout, {
    'top-left': 3, 'top-middle': 2, 'top-right': 1, 'left-upper': 8, 'left-lower': 6, 'right-upper': 5, 'right-lower': 4
  })
  assert.ok(L.validLayout(id.layout))
})

test('identify ignores knob input and moves a re-pressed button', () => {
  const id = L.startIdentify(0)
  L.identifyPress(id, 9) // turning the knob doesn't count
  L.identifyPress(id, 1)
  L.identifyPress(id, 1) // same button again: it moves to the second spot
  assert.deepEqual({ step: id.step, layout: id.layout }, { step: 2, layout: { 'top-middle': 1 } })
})
