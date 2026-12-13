// Settings window: edits a draft of the daemon's config and sends it back with "save".
const {
  ORDER, BUTTON_SPOTS, KNOB_SPOTS, GUESS, badCombos: badCombosFor, problems, comboFrom, setBinding, recordKey,
  hapticsLabel,
  addLayer, setApps, validLayout, startIdentify, identifyPress: recordIdentify
} = window.logic
const LAYOUT_KEY = 'dial-layout'

const S = {
  meta: { keys: [], modifiers: [], inputs: {}, presets: {} },
  saved: null, // config as the daemon has it
  draft: null, // config being edited
  errors: [],
  view: 0, // layer shown in the editor
  active: 0, // layer the daemon is using
  recordingFor: null,
  recordedAny: false, // has the current recording replaced the old binding yet
  haptics: null, // strength on the dial, 0..255
  layout: loadLayout(), // spot id -> input index
  identify: null // { step, layout, layer } while identifying buttons
}

function loadLayout () {
  try {
    return validLayout(JSON.parse(localStorage.getItem(LAYOUT_KEY))) || { ...GUESS }
  } catch {
    return { ...GUESS }
  }
}

const $ = sel => document.querySelector(sel)
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props)
  e.append(...kids)
  return e
}
const clone = x => JSON.parse(JSON.stringify(x))
const inputName = i => S.meta.inputs[i] || `input ${i}`
const layer = () => S.draft.layers[S.view]
const dirty = () => JSON.stringify(S.draft) !== JSON.stringify(S.saved)

const badCombos = spec => badCombosFor(spec, S.meta)

// ---- rendering

function render () {
  if (!S.draft) return
  S.view = Math.min(S.view, S.draft.layers.length - 1)
  renderTabs()
  renderDevice()
  renderBindings()
  renderLayerSettings()
  renderFooter()
}

function renderTabs () {
  const tabs = S.draft.layers.map((l, i) => el('button', {
    className: 'tab' + (i === S.view ? ' selected' : '') + (i === S.active ? ' active' : ''),
    title: i === S.active ? 'Active layer' : '',
    onclick: () => { S.view = i; render() }
  }, l.name || `Layer ${i + 1}`))
  const add = el('button', {
    className: 'tab add',
    title: 'Add a layer',
    onclick: () => {
      S.view = addLayer(S.draft)
      render()
      $('#layer-name').select()
    }
  }, '+')
  $('#tabs').replaceChildren(...tabs, add)
}

function renderDevice () {
  const label = i => S.draft.layer_button === i ? '⇄ layer' : (layer().bindings[i] || '—')
  const place = (node, [left, top, width, height]) => {
    Object.assign(node.style, { left: `${left}%`, top: `${top}%`, width: `${width}%`, height: `${height}%` })
    return node
  }
  const target = S.identify && BUTTON_SPOTS[S.identify.step]

  const knob = KNOB_SPOTS.map(sp => {
    const node = el('button', {
      className: `spot ${sp.cls}`,
      title: `${inputName(sp.index)}: ${label(sp.index)}`,
      onclick: e => { e.stopPropagation(); focusRow(sp.index) }
    }, ...(sp.arrow ? [el('span', { className: 'arrow' }, sp.arrow)] : []),
    el('span', { className: 'chip' }, label(sp.index)))
    node.dataset.index = sp.index
    return place(node, sp.box)
  })
  const buttons = BUTTON_SPOTS.map(sp => {
    const i = S.layout[sp.id]
    const node = el('button', {
      className: ['spot', 'button', sp.side && `side ${sp.side}`, S.draft.layer_button === i && 'layer-button',
        target === sp && 'identify-target'].filter(Boolean).join(' '),
      title: `${sp.label} — ${inputName(i)}: ${label(i)}`,
      onclick: () => focusRow(i)
    }, el('span', { className: 'chip' }, el('b', {}, String(i)), ' ', label(i)))
    node.dataset.index = i
    return place(node, sp.box)
  })
  $('#dial-photo').replaceChildren($('#dial-photo img'), ...knob, ...buttons)

  $('#device-hint').textContent = S.identify
    ? `Press the highlighted button on your dial (${S.identify.step + 1} of ${BUTTON_SPOTS.length}): ${target.label.toLowerCase()}.`
    : 'Click an input to edit it. Inputs light up when you use the dial.'
  $('#identify').textContent = S.identify ? 'Cancel' : 'Identify buttons'
}

function identifyPress (index) {
  if (recordIdentify(S.identify, index)) stopIdentify(true)
  else renderDevice()
}

function stopIdentify (done) {
  const id = S.identify
  S.identify = null
  if (done && validLayout(id.layout)) {
    S.layout = id.layout
    try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(S.layout)) } catch {}
    log('button layout saved')
  }
  if (S.active !== id.layer) window.dial.command({ cmd: 'layer', index: id.layer }) // undo layer-button presses
  render()
}

function renderBindings () {
  const rows = ORDER.map(i => {
    const tr = el('tr', { id: `row-${i}` })
    tr.append(el('th', {}, inputName(i)))
    if (S.draft.layer_button === i) {
      tr.append(el('td', { className: 'muted', colSpan: 2 }, 'switches to the next layer'))
      return tr
    }
    const spec = layer().bindings[i] || ''
    const bad = badCombos(spec)
    const input = el('input', {
      value: spec,
      spellcheck: false,
      placeholder: 'unbound',
      className: bad.length ? 'invalid' : '',
      title: bad.length ? `Can't send: ${bad.join(', ')}` : '',
      oninput: () => {
        setBinding(layer(), i, input.value)
        const nowBad = badCombos(input.value)
        input.className = nowBad.length ? 'invalid' : ''
        input.title = nowBad.length ? `Can't send: ${nowBad.join(', ')}` : ''
        renderDevice()
        renderFooter()
      }
    })
    const recording = S.recordingFor === i
    const rec = el('button', {
      className: 'record' + (recording ? ' on' : ''),
      title: recording ? 'Stop recording' : 'Record a key or a sequence of keys',
      onclick: () => setRecording(recording ? null : i)
    }, recording ? 'Done' : 'Record')
    if (recording) input.placeholder = 'press keys…'
    const clear = el('button', {
      className: 'clear',
      title: 'Unbind',
      onclick: () => { setBinding(layer(), i, ''); render() }
    }, '✕')
    tr.append(el('td', {}, input), el('td', { className: 'row-actions' }, rec, clear))
    return tr
  })
  $('#bindings tbody').replaceChildren(...rows)
}

function renderLayerSettings () {
  const l = layer()
  const name = $('#layer-name')
  if (document.activeElement !== name) name.value = l.name
  $('#activate').disabled = S.view === S.active || dirty()
  $('#activate').title = dirty() ? 'Save first' : 'Make this the active layer'
  $('#delete-layer').disabled = S.draft.layers.length < 2

  const apps = $('#apps')
  if (document.activeElement !== apps) apps.value = (l.apps || []).join('\n')
  $('#apps-summary').textContent = l.apps && l.apps.length ? `${l.apps.length} apps` : 'any app'
  $('#presets').replaceChildren(
    ...Object.entries(S.meta.presets).map(([label, ids]) => el('button', {
      onclick: () => { l.apps = [...ids]; render() }
    }, label)),
    el('button', { onclick: () => { l.apps = null; render() } }, 'Any app'))

  const select = $('#layer-button')
  select.replaceChildren(el('option', { value: '' }, 'none'),
    ...ORDER.map(i => el('option', { value: String(i), selected: S.draft.layer_button === i }, inputName(i))))
  if (S.draft.layer_button == null) select.value = ''
}

function renderFooter () {
  const local = problems(S.draft, S.meta)
  const msgs = dirty() ? local : S.errors
  $('#errors').replaceChildren(...msgs.map(m => el('li', {}, m)))
  $('#save').disabled = !dirty() || local.length > 0
  $('#revert').disabled = !dirty()
  document.title = 'Ulanzi Dial' + (dirty() ? ' — edited' : '')
}

function focusRow (i) {
  const row = $(`#row-${i}`)
  if (!row) return
  row.scrollIntoView({ block: 'nearest' })
  const input = row.querySelector('input')
  if (input) input.focus()
}

function flash (i) {
  const nodes = [...document.querySelectorAll(`[data-index="${i}"]`), $(`#row-${i}`)].filter(Boolean)
  for (const n of nodes) {
    n.classList.remove('hit')
    void n.offsetWidth // restart the animation
    n.classList.add('hit')
  }
}

function banner (id, text, button) {
  let b = document.getElementById(id)
  if (!text) return b && b.remove()
  if (!b) {
    b = el('div', { id, className: 'banner' })
    $('#banners').append(b)
  }
  b.replaceChildren(el('span', {}, text), ...(button ? [button] : []))
}

function log (text) {
  const list = $('#log')
  list.prepend(el('li', {}, `${new Date().toLocaleTimeString()}  ${text}`))
  while (list.children.length > 100) list.lastChild.remove()
}

// ---- editing

function setRecording (i) {
  S.recordingFor = i
  S.recordedAny = false
  window.dial.record(i !== null)
  renderBindings()
}

window.dial.onRecorded(key => {
  const i = S.recordingFor
  if (i === null) return
  const combo = comboFrom(key, S.meta)
  if (!combo) return log(`can't bind that key (${key.code})`)
  recordKey(layer(), i, combo, !S.recordedAny)
  S.recordedAny = true
  render()
})

$('#layer-name').oninput = e => { layer().name = e.target.value; renderTabs(); renderFooter() }
$('#apps').oninput = e => {
  setApps(layer(), e.target.value)
  $('#apps-summary').textContent = layer().apps ? `${layer().apps.length} apps` : 'any app'
  renderFooter()
}
$('#layer-button').onchange = e => {
  S.draft.layer_button = e.target.value === '' ? null : Number(e.target.value)
  render()
}
function renderHaptics () {
  const slider = $('#haptics')
  slider.disabled = S.haptics == null
  if (S.haptics != null && document.activeElement !== slider) slider.value = S.haptics
  $('#haptics-value').textContent = hapticsLabel(S.haptics == null ? null : Number(slider.value))
}
$('#haptics').oninput = e => { $('#haptics-value').textContent = hapticsLabel(Number(e.target.value)) }
$('#haptics').onchange = e => window.dial.command({ cmd: 'haptics', value: Number(e.target.value) })
$('#haptics').onblur = renderHaptics

$('#identify').onclick = () => {
  if (S.identify) return stopIdentify(false)
  S.identify = startIdentify(S.active)
  renderDevice()
}
$('#activate').onclick = () => window.dial.command({ cmd: 'layer', index: S.view })
$('#delete-layer').onclick = () => {
  if (!confirm(`Delete layer "${layer().name}"?`)) return
  S.draft.layers.splice(S.view, 1)
  render()
}
$('#save').onclick = () => window.dial.command({ cmd: 'save', config: S.draft })
$('#revert').onclick = () => { S.draft = clone(S.saved); render() }
document.addEventListener('mousedown', e => {
  if (S.recordingFor !== null && !e.target.closest('.record')) setRecording(null)
})

// ---- daemon events

function onEvent (ev) {
  switch (ev.event) {
    case 'config':
      S.meta = { keys: ev.keys, modifiers: ev.modifiers, inputs: ev.inputs, presets: ev.presets || {} }
      S.saved = ev.config
      S.errors = ev.errors
      if (!S.draft || !ev.errors.length) S.draft = clone(ev.config) // keep a rejected draft for fixing
      if (ev.errors.length) log(`config not applied: ${ev.errors.join('; ')}`)
      render()
      break
    case 'layer':
      S.active = ev.index
      render()
      break
    case 'haptics':
      S.haptics = ev.value
      renderHaptics()
      break
    case 'connected':
      $('#connection').textContent = 'connected'
      $('#connection').className = 'pill ok'
      banner('exit-banner', null)
      break
    case 'disconnected':
      $('#connection').textContent = 'no dial'
      $('#connection').className = 'pill'
      break
    case 'input':
      if (ev.status === 1 && S.identify) identifyPress(ev.index)
      if (ev.status === 1) flash(ev.index)
      if (ev.action) log(`${inputName(ev.index)}: ${ev.action}`)
      break
    case 'accessibility':
      banner('ax-banner', ev.trusted ? null
        : 'macOS is blocking keypresses: give this app Accessibility permission, then restart it.',
        el('button', { onclick: () => window.dial.openAccessibility() }, 'Open Settings'))
      break
    case 'exit':
      $('#connection').textContent = 'stopped'
      $('#connection').className = 'pill bad'
      banner('exit-banner', ev.restarting ? 'The dial helper stopped; restarting…' : 'The dial helper stopped.',
        ev.restarting ? null : el('button', { onclick: () => window.dial.restart() }, 'Restart'))
      break
    case 'error':
      banner('error-banner', ev.message)
      log(`error: ${ev.message}`)
      break
    case 'log':
      log(ev.message)
      break
  }
}

window.dial.onEvent(onEvent)
window.dial.state().then(events => events.forEach(onEvent))
if (!$('#connection').classList.contains('ok')) $('#connection').textContent = 'no dial'
