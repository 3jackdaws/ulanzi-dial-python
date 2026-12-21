// Electron shell for scripts/dial_daemon.py: the daemon owns the dial and sends the keys,
// this process relays its JSON events to the window and commands back to it.
const { app, BrowserWindow, ipcMain, Menu, Tray, nativeImage, shell } = require('electron')
const { spawn } = require('child_process')
const fs = require('fs')
const path = require('path')
const readline = require('readline')

// `make dist` builds a standalone app: the Python scripts are copied into its Resources, and build.json
// says which Python to use and where the repo is (voice input's 1.3 GB environment stays there).
const BUILD = app.isPackaged ? JSON.parse(fs.readFileSync(path.join(process.resourcesPath, 'build.json'), 'utf8')) : {}
const ROOT = app.isPackaged ? process.resourcesPath : path.join(__dirname, '..')
const PYTHON = process.env.PYTHON || BUILD.python || '/opt/homebrew/bin/python3'
// The daemon never types into this app, so recording a binding can't be hijacked by the dial.
// (com.github.Electron is the bundle ID when run via `npm start`.)
const SELF_BUNDLE_ID = BUILD.bundleId || 'com.github.Electron'
// don't write __pycache__ into the signed app bundle
const PY_ENV = { ...process.env, ...(app.isPackaged ? { PYTHONDONTWRITEBYTECODE: '1' } : {}) }
// Overridable so the smoke test can run a fake daemon against a throwaway config.
const DAEMON = process.env.DIAL_DAEMON || path.join(ROOT, 'scripts', 'dial_daemon.py')
const DAEMON_ARGS = ['--ignore-app', SELF_BUNDLE_ID, ...(process.env.DIAL_CONFIG ? ['--config', process.env.DIAL_CONFIG] : [])]
// Voice input runs in its own Python environment (make voice-setup); DIAL_VOICE swaps in a fake for the smoke test.
const VOICE_PYTHON = process.env.DIAL_VOICE ? PYTHON : path.join(BUILD.repo || ROOT, 'voice', '.venv', 'bin', 'python')
const VOICE = process.env.DIAL_VOICE || path.join(ROOT, 'voice', 'voice.py')

let win, tray, daemon, quitting = false, recording = false
let voice = null, voiceSettings = null // the running voice process and the settings it runs with
const last = {} // latest event of each kind, replayed to the window when it (re)loads

function startDaemon () {
  const started = Date.now()
  daemon = spawn(PYTHON, [DAEMON, ...DAEMON_ARGS], { cwd: ROOT, env: PY_ENV })
  readline.createInterface({ input: daemon.stdout }).on('line', line => {
    try { onEvent(JSON.parse(line)) } catch { onEvent({ event: 'log', message: line }) }
  })
  readline.createInterface({ input: daemon.stderr }).on('line', line => onEvent({ event: 'log', message: line }))
  daemon.on('error', e => onEvent({ event: 'error', message: `can't start ${PYTHON}: ${e.message}` }))
  daemon.on('exit', code => {
    daemon = null
    if (quitting) return
    const crashedEarly = Date.now() - started < 5000 // e.g. no SDK: don't spin, wait for Restart
    onEvent({ event: 'exit', code, restarting: !crashedEarly })
    if (!crashedEarly) setTimeout(startDaemon, 2000)
  })
}

function send (cmd) {
  if (daemon) daemon.stdin.write(JSON.stringify(cmd) + '\n')
}

// Run voice input while the config enables it, restarting it when its settings change.
function syncVoice (settings) {
  // only these need a restart (and a model reload); the rest is handled by the daemon or sent as commands
  const want = settings && settings.enabled
    ? JSON.stringify({ wake_word: settings.wake_word, submit_word: settings.submit_word }) : null
  if (want === voiceSettings) return sendVoice({ cmd: 'wake', on: settings.wake })
  voiceSettings = want
  if (voice) { voice.stdin.end(); voice = null }
  if (!want) return onVoiceEvent({ event: 'voice', state: 'off' })
  if (!fs.existsSync(VOICE_PYTHON)) {
    return onVoiceEvent({ event: 'voice', state: 'missing', reason: 'run make voice-setup, then restart the app' })
  }
  const proc = voice = spawn(VOICE_PYTHON, [VOICE, '--json', '--wake-word', settings.wake_word,
    '--submit-word', settings.submit_word], { cwd: ROOT, env: PY_ENV })
  const stderr = [] // the model libraries are chatty: only show the end, if it fails
  readline.createInterface({ input: proc.stdout }).on('line', line => {
    try { onVoiceEvent(JSON.parse(line)) } catch { onEvent({ event: 'log', message: `voice: ${line}` }) }
  })
  readline.createInterface({ input: proc.stderr }).on('line', line => { stderr.push(line); stderr.splice(0, stderr.length - 8) })
  sendVoice({ cmd: 'wake', on: settings.wake })
  proc.on('error', e => onVoiceEvent({ event: 'error', message: `can't start voice input: ${e.message}` }))
  proc.on('exit', code => {
    if (proc !== voice) return // replaced or turned off
    voice = null
    voiceSettings = null // a settings change (or Restart) starts it again
    for (const line of stderr) onEvent({ event: 'log', message: `voice: ${line}` })
    onVoiceEvent({ event: 'voice', state: 'stopped', reason: `exited with code ${code}` })
  })
}

function sendVoice (cmd) {
  if (voice) voice.stdin.write(JSON.stringify(cmd) + '\n')
}

function onVoiceEvent (ev) {
  if (ev.event === 'voice') {
    last.voice = ev
    if (ev.state !== 'listening') delete last.transcript
    updateTray()
  }
  if (ev.event === 'transcript') last.transcript = ev
  if (ev.event === 'error') ev = { event: 'voice-error', message: ev.message }
  if (win && !win.isDestroyed()) win.webContents.send('daemon', ev)
}

function onEvent (ev) {
  if (['config', 'layer', 'haptics', 'accessibility', 'exit', 'front'].includes(ev.event)) last[ev.event] = ev
  if (ev.event === 'connected' || ev.event === 'disconnected') last.connection = ev
  if (ev.event === 'connected' || ev.event === 'config') delete last.exit
  if (ev.event === 'layer' || ev.event === 'config') updateTray()
  if (ev.event === 'config' && !ev.errors.length) syncVoice(ev.config.voice)
  if (ev.event === 'voice-settings') {
    if (last.config) last.config.config.voice = ev.voice
    syncVoice(ev.voice)
  }
  if (ev.event === 'voice-cmd') return sendVoice({ cmd: ev.cmd })
  if (win && !win.isDestroyed()) win.webContents.send('daemon', ev)
}

function updateTray () {
  if (!tray) return
  const layers = last.config ? last.config.config.layers : []
  const current = last.layer ? last.layer.index : 0
  const listening = last.voice && last.voice.state === 'listening'
  tray.setTitle(`◉ ${layers[current] ? layers[current].name : 'Dial'}${listening ? ' 🎙' : ''}`)
  tray.setContextMenu(Menu.buildFromTemplate([
    ...layers.map((l, i) => ({ label: l.name, type: 'radio', checked: i === current, click: () => send({ cmd: 'layer', index: i }) })),
    { type: 'separator' },
    { label: 'Settings…', click: showWindow },
    ...(app.isPackaged ? [{ // from source, this would register the bare Electron binary
      label: 'Open at Login',
      type: 'checkbox',
      checked: app.getLoginItemSettings().openAtLogin,
      click: item => app.setLoginItemSettings({ openAtLogin: item.checked })
    }] : []),
    { label: 'Quit', role: 'quit' }
  ]))
}

function showWindow () {
  if (win && !win.isDestroyed()) return win.show()
  win = new BrowserWindow({
    width: 1020,
    height: 760,
    minWidth: 760,
    minHeight: 560,
    title: 'Ulanzi Dial',
    show: !process.env.DIAL_HIDDEN,
    titleBarStyle: 'hiddenInset',
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false }
  })
  win.loadFile(path.join(__dirname, 'index.html'))
  // While recording, the daemon's event tap takes keys before macOS does (⌘Tab, ⌃←, …) and reports
  // them as "recorded" events. Without Accessibility it can't, so as a fallback take every key combo
  // that reaches the window before the page or the menu (⌘C, ⌘Q, …) sees it.
  win.webContents.on('before-input-event', (event, input) => {
    if (!recording || input.type !== 'keyDown') return
    event.preventDefault()
    if (input.isAutoRepeat || /^(Shift|Control|Alt|Meta)/.test(input.code)) return
    win.webContents.send('recorded', { code: input.code, shift: input.shift, ctrl: input.control, alt: input.alt, cmd: input.meta })
  })
  // The tap swallows keys system-wide: never leave it on once the user is elsewhere.
  win.on('blur', () => { if (recording) win.webContents.send('stop-recording') })
  win.on('close', e => { if (!quitting) { e.preventDefault(); win.hide() } }) // keep running in the menu bar
}

ipcMain.handle('state', () => Object.values(last))
ipcMain.on('command', (_, cmd) => send(cmd))
ipcMain.on('record', (_, on) => { recording = on; send({ cmd: 'record', on }) })
ipcMain.on('restart', () => { if (!daemon) startDaemon() })
ipcMain.on('voice', (_, cmd) => {
  if (cmd.cmd === 'restart') return last.config && syncVoice(last.config.config.voice)
  sendVoice(cmd)
})
ipcMain.on('open-accessibility', () =>
  shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility'))
ipcMain.on('open-microphone', () =>
  shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone'))

app.whenReady().then(() => {
  tray = new Tray(nativeImage.createEmpty())
  startDaemon()
  showWindow()
  updateTray()
  app.on('activate', showWindow)
})
app.on('before-quit', () => { quitting = true; if (daemon) daemon.stdin.end(); if (voice) voice.stdin.end() })
app.on('window-all-closed', () => {}) // stay in the menu bar
