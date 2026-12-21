// Settings window: edits a draft of the daemon's config and sends it back with "save".
const {
  ORDER, BUTTON_SPOTS, KNOB_SPOTS, GUESS, badCombos: badCombosFor, problems, comboFrom, setBinding, recordKey,
  hapticsLabel, voiceStatus,
  addLayer, setApps, appsSummary, validLayout, startIdentify, identifyPress: recordIdentify
} = window.logic
const LAYOUT_KEY = 'dial-layout'

const S = {
  meta: { keys: [], modifiers: [], actions: [], inputs: {}, presets: {} },
  saved: null, // config as the daemon has it
  draft: null, // config being edited
  errors: [],
  view: 0, // layer shown in the editor, -1 for the default bindings
  active: 0, // layer the daemon is using
  recordingFor: null,
  recordedAny: false, // has the current recording replaced the old binding yet
  haptics: null, // strength on the dial, 0..255
  voice: null, // last {event: 'voice', state, reason} from voice input
  transcript: null, // { text, partial } being dictated
  front: null, // { app, name } of the last app in front other than this one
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
const layer = () => S.view < 0 ? S.draft.default : S.draft.layers[S.view]
// What an input the shown layer leaves unbound falls back to.
const inherited = i => S.view < 0 ? null : S.draft.default.bindings[i] || null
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
  renderVoice()
  renderFooter()
}

function renderTabs () {
  const tabs = S.draft.layers.map((l, i) => el('button', {
    className: 'tab' + (i === S.view ? ' selected' : '') + (i === S.active ? ' active' : ''),
    title: i === S.active ? 'Active layer' : '',
    onclick: () => { S.view = i; render() }
  }, l.name || `Layer ${i + 1}`))
  const def = el('button', {
    className: 'tab default' + (S.view < 0 ? ' selected' : ''),
    title: 'Bindings every layer uses for the inputs it leaves empty',
    onclick: () => { S.view = -1; render() }
  }, 'Default')
  const add = el('button', {
    className: 'tab add',
    title: 'Add a layer',
    onclick: () => {
      S.view = addLayer(S.draft)
      render()
      $('#layer-name').select()
    }
  }, '+')
  $('#tabs').replaceChildren(def, ...tabs, add)
}

// the dial picture's label for a button that does the same on every layer, instead of its binding
const SPECIAL_LABELS = { talk: '🎙 talk', wake: '🎙 wake', layer: '⇄ layer' }
const special = i => SPECIAL_LABELS[roleOf(i)]

function renderDevice () {
  const label = i => special(i) || (layer().bindings[i] || inherited(i) || '—')
  const chip = (i, ...kids) => el('span', {
    className: 'chip' + (!special(i) && !layer().bindings[i] && inherited(i) ? ' inherited' : '')
  }, ...kids)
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
    chip(sp.index, label(sp.index)))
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
    }, chip(i, el('b', {}, String(i)), ' ', label(i)))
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

// what an input can do besides typing keys: [value, menu label, description]
const MEDIA = [
  ['playpause', 'Play/pause', 'plays or pauses media'],
  ['nexttrack', 'Next track', 'skips to the next track'],
  ['prevtrack', 'Previous track', 'goes back a track'],
  ['volumeup', 'Volume up', 'turns the volume up'],
  ['volumedown', 'Volume down', 'turns the volume down'],
  ['mute', 'Mute', 'mutes or unmutes'],
  ['brightnessup', 'Brightness up', 'brightens the screen'],
  ['brightnessdown', 'Brightness down', 'dims the screen']
]
const VOICE_ACTIONS = [
  ['voice:toggle', 'Listen on/off', 'starts or stops listening'],
  ['voice:submit', 'Submit', 'presses Enter on what was dictated'],
  ['voice:cancel', 'Cancel', 'deletes what was dictated']
]
const BINDING_ROLES = [...MEDIA, ...VOICE_ACTIONS] // set as this layer's binding
const EVERY_LAYER = [
  ['talk', 'Talk', 'hold to dictate, tap to toggle'],
  ['wake', 'Wake phrase on/off', 'toggles the wake phrase'],
  ['layer', 'Next layer', 'cycles layers']
]
const KNOB_TURNS = [9, 10] // no release, so no holding them to talk

function roleOf (i) {
  const v = S.saved.voice
  if (v.enabled && v.talk_button === i) return 'talk'
  if (v.enabled && v.wake_button === i) return 'wake'
  if (S.draft.layer_button === i) return 'layer'
  const spec = (layer().bindings[i] || '').toLowerCase()
  return BINDING_ROLES.some(([a]) => a === spec) ? spec : 'keys'
}

function setRole (i, role) {
  const v = S.saved.voice
  const voice = {}
  if (v.talk_button === i || role === 'talk') voice.talk_button = role === 'talk' ? i : null
  if (v.wake_button === i || role === 'wake') voice.wake_button = role === 'wake' ? i : null
  if (Object.keys(voice).length) setVoice(voice) // applies at once, on every layer
  if (S.draft.layer_button === i || role === 'layer') S.draft.layer_button = role === 'layer' ? i : null
  const spec = (layer().bindings[i] || '').toLowerCase()
  if (BINDING_ROLES.some(([a]) => a === role)) setBinding(layer(), i, role)
  else if (BINDING_ROLES.some(([a]) => a === spec)) setBinding(layer(), i, '')
  render()
  if (role === 'keys') $(`#row-${i} input`)?.focus()
}

function roleMenu (i, role) {
  const option = ([value, label], disabled) => el('option', { value, disabled }, label)
  const voiceOff = !S.saved.voice.enabled
  const select = el('select', {
    className: 'role',
    title: 'What this input does',
    onchange: () => setRole(i, select.value)
  },
  option(['keys', 'Keys']),
  el('optgroup', { label: 'Media, this layer' }, ...MEDIA.map(a => option(a))),
  el('optgroup', { label: voiceOff ? 'Voice (turn on Voice input below)' : 'Voice, this layer' },
    ...VOICE_ACTIONS.map(a => option(a, voiceOff))),
  el('optgroup', { label: 'Every layer' },
    ...EVERY_LAYER.map(a => option(a, a[0] !== 'layer' && (voiceOff || (a[0] === 'talk' && KNOB_TURNS.includes(i)))))))
  select.value = role
  return select
}

function renderBindings () {
  const rows = ORDER.map(i => {
    const tr = el('tr', { id: `row-${i}` })
    const role = roleOf(i)
    tr.append(el('th', {}, inputName(i)), el('td', {}, roleMenu(i, role)))
    if (role !== 'keys') {
      const [, , what] = [...BINDING_ROLES, ...EVERY_LAYER].find(([r]) => r === role)
      const clear = el('button', { className: 'clear', title: 'Back to keys', onclick: () => setRole(i, 'keys') }, '✕')
      const tag = EVERY_LAYER.some(([r]) => r === role) ? [' ', el('span', { className: 'tag' }, 'all layers')] : []
      tr.append(el('td', { className: 'muted' }, what, ...tag),
        el('td', { className: 'row-actions' }, clear))
      return tr
    }
    const spec = layer().bindings[i] || ''
    const bad = badCombos(spec)
    const input = el('input', {
      value: spec,
      spellcheck: false,
      placeholder: inherited(i) ? `${inherited(i)}  (from Default)` : 'unbound',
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
  $('.editor').classList.toggle('default-view', S.view < 0)
  if (S.view >= 0) renderLayerHead()
  const select = $('#layer-button')
  select.replaceChildren(el('option', { value: '' }, 'none'),
    ...ORDER.map(i => el('option', { value: String(i), selected: S.draft.layer_button === i }, inputName(i))))
  if (S.draft.layer_button == null) select.value = ''
}

function renderLayerHead () {
  const l = layer()
  const name = $('#layer-name')
  if (document.activeElement !== name) name.value = l.name
  $('#activate').disabled = S.view === S.active || dirty()
  $('#activate').title = dirty() ? 'Save first' : 'Make this the active layer'
  $('#delete-layer').disabled = S.draft.layers.length < 2

  const apps = $('#apps')
  if (document.activeElement !== apps) apps.value = (l.apps || []).join('\n')
  $('#apps-summary').textContent = appsSummary(l)
  renderAuto()
  const f = S.front
  const listed = f && (l.apps || []).includes(f.app)
  $('#presets').replaceChildren(
    ...(f ? [el('button', {
      className: 'front-app',
      disabled: listed,
      title: listed ? `${f.app} is already listed` : `Add ${f.app}, the last app you used`,
      onclick: () => { l.apps = [...(l.apps || []), f.app]; render() }
    }, '+ ', el('b', {}, f.name))] : []),
    ...Object.entries(S.meta.presets).map(([label, ids]) => el('button', {
      onclick: () => { l.apps = [...ids]; render() }
    }, label)),
    el('button', { onclick: () => { l.apps = null; render() } }, 'Any app'))
}

// While voice input loads: each stage's event says where the bar starts and ends and how long the stage
// should take, so the bar slides across it and waits at the end if the stage runs long.
function renderProgress (ev) {
  const bar = $('#voice-progress')
  bar.hidden = !(ev && ev.state === 'loading')
  if (bar.hidden || bar.ev === ev) return
  bar.ev = ev
  const fill = bar.firstChild
  bar.classList.toggle('unknown', ev.progress == null) // e.g. downloading the model
  fill.style.transition = 'none'
  fill.style.width = ev.progress == null ? '' : `${ev.progress * 100}%`
  if (ev.progress == null || ev.next == null) return
  void fill.offsetWidth // start the transition from here
  fill.style.transition = `width ${ev.eta}s linear`
  fill.style.width = `${ev.next * 100}%`
}

function renderVoice () {
  const v = S.saved.voice // applied at once, not part of the draft
  $('#voice-enabled').checked = v.enabled
  $('#voice').classList.toggle('on', v.enabled)
  $('#voice-wake-on').checked = v.wake
  $('#voice-wake').disabled = !v.wake
  for (const [id, key] of [['#voice-wake', 'wake_word'], ['#voice-submit', 'submit_word']]) {
    if (document.activeElement !== $(id)) $(id).value = v[key]
  }
  const [text, cls, tip] = voiceStatus(S.voice, v.wake && v.wake_word)
  const pill = $('#voice-state')
  pill.textContent = text
  pill.className = `pill ${cls}`
  pill.title = tip
  renderProgress(S.voice)
  const state = S.voice && S.voice.state
  const listen = $('#voice-listen')
  listen.disabled = !['idle', 'listening', 'stopped'].includes(state)
  listen.textContent = state === 'listening' ? 'Stop' : state === 'stopped' ? 'Restart' : 'Listen'
  listen.classList.toggle('on', state === 'listening')

  const out = $('#voice-text')
  const t = S.transcript
  out.classList.toggle('live', !!(t && (t.text || t.partial)))
  if (t && (t.text || t.partial)) {
    out.replaceChildren(t.text + (t.text && t.partial ? ' ' : ''), el('span', { className: 'partial' }, t.partial))
  } else if (state === 'missing' || state === 'stopped') {
    out.textContent = S.voice.reason
  } else if (state === 'loading' && S.voice.reason) {
    out.textContent = S.voice.reason[0].toUpperCase() + S.voice.reason.slice(1) + '…' +
      (S.voice.left ? ` About ${S.voice.left} s to go.` : '')
  } else {
    const start = [v.wake && `say “${v.wake_word}”`, v.talk_button != null && `hold ${inputName(v.talk_button)}`]
      .filter(Boolean).join(' or ')
    const intro = start ? start[0].toUpperCase() + start.slice(1) : 'Click Listen'
    out.textContent = v.enabled
      ? `${intro}, talk, then say “${v.submit_word}”. Text goes into the terminal in front. ` +
        '“Scratch that” undoes a phrase, “cancel” all of it.'
      : 'Dictate to Claude Code, transcribed on this Mac with NVIDIA Canary-Qwen 2.5B.'
  }
}

const setVoice = settings => window.dial.command({ cmd: 'voice', settings })
$('#voice-enabled').onchange = e => setVoice({ enabled: e.target.checked })
$('#voice-wake').onchange = e => setVoice({ wake_word: e.target.value }) // on Enter or leaving the field
$('#voice-wake-on').onchange = e => setVoice({ wake: e.target.checked })
$('#voice-submit').onchange = e => setVoice({ submit_word: e.target.value })
$('#voice-listen').onclick = () =>
  window.dial.voice({ cmd: S.voice && S.voice.state === 'stopped' ? 'restart' : 'toggle' })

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

// A key pressed while recording: from the daemon's event tap, or (without one) from the window.
function addRecorded (combo, what) {
  const i = S.recordingFor
  if (i === null) return
  if (!combo) return log(`can't bind that key (${what})`)
  recordKey(layer(), i, combo, !S.recordedAny)
  S.recordedAny = true
  render()
}
window.dial.onRecorded(key => addRecorded(comboFrom(key, S.meta), key.code))
window.dial.onStopRecording(() => { if (S.recordingFor !== null) setRecording(null) })

$('#layer-name').oninput = e => { layer().name = e.target.value; renderTabs(); renderFooter() }
$('#apps').oninput = e => {
  setApps(layer(), e.target.value)
  $('#apps-summary').textContent = appsSummary(layer())
  renderAuto()
  renderFooter()
}
function renderAuto () {
  const auto = $('#auto')
  auto.checked = !!layer().auto
  auto.disabled = !layer().apps // "any app" would grab every app
  auto.parentElement.title = auto.disabled ? 'List some apps first' : ''
}
$('#auto').onchange = e => {
  layer().auto = e.target.checked
  $('#apps-summary').textContent = appsSummary(layer())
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
      S.meta = { keys: ev.keys, modifiers: ev.modifiers, actions: ev.actions || [], inputs: ev.inputs, presets: ev.presets || {} }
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
    case 'recorded':
      addRecorded(ev.combo, `keycode ${ev.keycode}`)
      break
    case 'front':
      S.front = { app: ev.app, name: ev.name }
      if (S.draft && S.view >= 0) renderLayerHead()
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
    case 'voice-settings':
      S.saved.voice = ev.voice
      if (S.draft) S.draft.voice = clone(ev.voice) // not an unsaved edit
      render() // buttons on the dial picture may have changed
      break
    case 'voice':
      S.voice = ev
      if (ev.state !== 'listening') S.transcript = null
      if (S.draft) renderVoice()
      break
    case 'transcript':
      S.transcript = ev
      if (S.draft) renderVoice()
      break
    case 'submitted':
      log(`voice sent: ${ev.text}`)
      break
    case 'blocked':
      log(`voice: not typing into ${ev.app || 'that app'}; bring the terminal with Claude Code to the front`)
      break
    case 'voice-error':
      log(`voice: ${ev.message}`)
      banner('voice-banner', /microphone/.test(ev.message) ? ev.message : null,
        el('button', { onclick: () => window.dial.openMicrophone() }, 'Open Settings'))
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
