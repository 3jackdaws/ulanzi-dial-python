// Pure settings logic shared by the window (window.logic) and the tests (require).
(function (exports) {
  const ORDER = [9, 10, 7, 1, 2, 3, 4, 5, 6, 8] // knob first, then buttons
  const BUTTONS = [1, 2, 3, 4, 5, 6, 8]
  // Clickable areas on img/Dial.png, in % of the picture (left, top, width, height).
  // Buttons are placed by spot; which input index sits where is learned with "Identify buttons".
  const BUTTON_SPOTS = [
    { id: 'top-left', box: [13.5, 8, 23.6, 17], label: 'Top left' },
    { id: 'top-middle', box: [37.6, 8, 24.8, 17], label: 'Top middle' },
    { id: 'top-right', box: [62.9, 8, 25.6, 17], label: 'Top right' },
    { id: 'left-upper', box: [8.5, 30.5, 5.5, 20.5], label: 'Left side, upper', side: 'left' },
    { id: 'left-lower', box: [8.5, 51.5, 5.5, 19], label: 'Left side, lower', side: 'left' },
    { id: 'right-upper', box: [88, 30.5, 5.5, 20.5], label: 'Right side, upper', side: 'right' },
    { id: 'right-lower', box: [88, 51.5, 5.5, 19], label: 'Right side, lower', side: 'right' }
  ]
  const KNOB_SPOTS = [
    { index: 7, box: [26.9, 37.7, 47.6, 47], cls: 'knob' },
    { index: 9, box: [14, 74, 11, 11], cls: 'turn', arrow: '↺' },
    { index: 10, box: [76, 74, 11, 11], cls: 'turn', arrow: '↻' }
  ]
  const GUESS = { 'top-left': 1, 'top-middle': 2, 'top-right': 3, 'left-upper': 4, 'left-lower': 5, 'right-upper': 6, 'right-lower': 8 }
  const PUNCT = {
    Enter: 'enter', NumpadEnter: 'enter', Tab: 'tab', Space: 'space', Backspace: 'backspace', Escape: 'esc',
    Delete: 'delete', ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down', Home: 'home',
    End: 'end', PageUp: 'pageup', PageDown: 'pagedown', Minus: '-', Equal: '=', BracketLeft: '[',
    BracketRight: ']', Semicolon: ';', Quote: "'", Backslash: '\\', Comma: ',', Period: '.', Slash: '/', Backquote: '`'
  }

  // Combos in a binding spec ("cmd+z esc") that the daemon can't send (voice actions are fine).
  function badCombos (spec, meta) {
    return spec.split(/\s+/).filter(Boolean).filter(combo => {
      if ((meta.actions || []).includes(combo.toLowerCase())) return false
      const parts = combo.toLowerCase().split('+')
      const key = parts.pop()
      return !meta.keys.includes(key) || parts.some(m => !meta.modifiers.includes(m))
    })
  }

  // Every unsendable combo in a config, as messages.
  function problems (config, meta) {
    const out = []
    for (const c of badCombos(Object.values(config.default.bindings).join(' '), meta)) out.push(`Default: can't send '${c}'`)
    for (const l of config.layers) {
      for (const spec of Object.values(l.bindings)) {
        for (const c of badCombos(spec, meta)) out.push(`${l.name}: can't send '${c}'`)
      }
    }
    return out
  }

  // A recorded keypress ({code, shift, ctrl, alt, cmd}) as a combo, or null if it can't be bound.
  function comboFrom ({ code, shift, ctrl, alt, cmd }, meta) {
    let key = PUNCT[code]
    const m = /^(?:Key|Digit)(.)$/.exec(code) || /^(F\d{1,2})$/.exec(code)
    if (!key && m) key = m[1].toLowerCase()
    if (!key || !meta.keys.includes(key)) return null
    return [cmd && 'cmd', ctrl && 'ctrl', alt && 'alt', shift && 'shift', key].filter(Boolean).join('+')
  }

  function setBinding (layer, index, spec) {
    if (spec.trim()) layer.bindings[index] = spec
    else delete layer.bindings[index]
  }

  function appendCombo (layer, index, combo) {
    const spec = (layer.bindings[index] || '').trim()
    setBinding(layer, index, spec ? `${spec} ${combo}` : combo)
  }

  // While recording a macro: the first key replaces the binding, later keys are appended.
  function recordKey (layer, index, combo, first) {
    if (first) setBinding(layer, index, combo)
    else appendCombo(layer, index, combo)
  }

  // Haptic strength 0..255 for display.
  function hapticsLabel (value) {
    if (value == null) return '…'
    return value === 0 ? 'off' : `${Math.round(value / 255 * 100)}%`
  }

  // The voice pill for a {event: 'voice', state, reason} event: [text, class, tooltip].
  function voiceStatus (ev, wakeWord) {
    const state = ev ? ev.state : 'off'
    const reason = (ev && ev.reason) || ''
    switch (state) {
      case 'loading': return ['loading model…', '', 'The speech model takes about half a minute to load']
      case 'idle': return wakeWord ? [`say “${wakeWord}”`, 'ok', reason] : ['ready', 'ok', reason || 'Wake phrase off']
      case 'listening': return ['listening', 'bad', reason]
      case 'missing': return ['not installed', 'bad', reason]
      case 'stopped': return ['stopped', 'bad', reason]
      default: return ['off', '', '']
    }
  }

  function addLayer (config) {
    config.layers.push({ name: `Layer ${config.layers.length + 1}`, apps: null, auto: false, bindings: {} })
    return config.layers.length - 1
  }

  function setApps (layer, text) {
    const ids = text.split(/[\s,]+/).filter(Boolean)
    layer.apps = ids.length ? ids : null
  }

  // The collapsed "Only type into…" box's summary.
  function appsSummary (layer) {
    if (!layer.apps || !layer.apps.length) return 'any app'
    return `${layer.apps.length} apps` + (layer.auto ? ', switches here' : '')
  }

  // A complete spot -> input layout, or null.
  function validLayout (layout) {
    const used = layout && BUTTON_SPOTS.map(sp => layout[sp.id])
    return used && used.every(i => BUTTONS.includes(i)) && new Set(used).size === used.length ? layout : null
  }

  // "Identify buttons": the user presses the button at each spot in turn.
  function startIdentify (activeLayer) {
    return { step: 0, layout: {}, layer: activeLayer }
  }

  // Record a press for the current spot; returns true once every spot has a button.
  function identifyPress (identify, index) {
    if (!BUTTONS.includes(index) || identify.step >= BUTTON_SPOTS.length) return false
    for (const k in identify.layout) if (identify.layout[k] === index) delete identify.layout[k]
    identify.layout[BUTTON_SPOTS[identify.step].id] = index
    identify.step += 1
    return identify.step === BUTTON_SPOTS.length
  }

  Object.assign(exports, {
    ORDER, BUTTONS, BUTTON_SPOTS, KNOB_SPOTS, GUESS, badCombos, problems, comboFrom, setBinding,
    appendCombo, recordKey, hapticsLabel, voiceStatus, addLayer, setApps, appsSummary, validLayout, startIdentify, identifyPress
  })
})(typeof module !== 'undefined' ? module.exports : (window.logic = {}))
