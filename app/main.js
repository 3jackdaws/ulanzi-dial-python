// Electron shell for scripts/dial_daemon.py: the daemon owns the dial and sends the keys,
// this process relays its JSON events to the window and commands back to it.
const { app, BrowserWindow, ipcMain, Menu, Tray, nativeImage, shell } = require('electron')
const { spawn } = require('child_process')
const path = require('path')
const readline = require('readline')

const ROOT = path.join(__dirname, '..')
const PYTHON = process.env.PYTHON || '/opt/homebrew/bin/python3'
// The daemon never types into this app, so recording a binding can't be hijacked by the dial.
// (com.github.Electron is the bundle ID when run via `npm start`.)
const SELF_BUNDLE_ID = 'com.github.Electron'
// Overridable so the smoke test can run a fake daemon against a throwaway config.
const DAEMON = process.env.DIAL_DAEMON || path.join(ROOT, 'scripts', 'dial_daemon.py')
const DAEMON_ARGS = ['--ignore-app', SELF_BUNDLE_ID, ...(process.env.DIAL_CONFIG ? ['--config', process.env.DIAL_CONFIG] : [])]

let win, tray, daemon, quitting = false, recording = false
const last = {} // latest event of each kind, replayed to the window when it (re)loads

function startDaemon () {
  const started = Date.now()
  daemon = spawn(PYTHON, [DAEMON, ...DAEMON_ARGS], { cwd: ROOT })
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

function onEvent (ev) {
  if (['config', 'layer', 'haptics', 'accessibility', 'exit'].includes(ev.event)) last[ev.event] = ev
  if (ev.event === 'connected' || ev.event === 'disconnected') last.connection = ev
  if (ev.event === 'connected' || ev.event === 'config') delete last.exit
  if (ev.event === 'layer' || ev.event === 'config') updateTray()
  if (win && !win.isDestroyed()) win.webContents.send('daemon', ev)
}

function updateTray () {
  if (!tray) return
  const layers = last.config ? last.config.config.layers : []
  const current = last.layer ? last.layer.index : 0
  tray.setTitle(`◉ ${layers[current] ? layers[current].name : 'Dial'}`)
  tray.setContextMenu(Menu.buildFromTemplate([
    ...layers.map((l, i) => ({ label: l.name, type: 'radio', checked: i === current, click: () => send({ cmd: 'layer', index: i }) })),
    { type: 'separator' },
    { label: 'Settings…', click: showWindow },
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
  // While recording, take every key combo before the page or the menu (⌘C, ⌘Q, …) sees it,
  // until the window turns recording off.
  win.webContents.on('before-input-event', (event, input) => {
    if (!recording || input.type !== 'keyDown') return
    event.preventDefault()
    if (input.isAutoRepeat || /^(Shift|Control|Alt|Meta)/.test(input.code)) return
    win.webContents.send('recorded', { code: input.code, shift: input.shift, ctrl: input.control, alt: input.alt, cmd: input.meta })
  })
  win.on('close', e => { if (!quitting) { e.preventDefault(); win.hide() } }) // keep running in the menu bar
}

ipcMain.handle('state', () => Object.values(last))
ipcMain.on('command', (_, cmd) => send(cmd))
ipcMain.on('record', (_, on) => { recording = on })
ipcMain.on('restart', () => { if (!daemon) startDaemon() })
ipcMain.on('open-accessibility', () =>
  shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility'))

app.whenReady().then(() => {
  tray = new Tray(nativeImage.createEmpty())
  startDaemon()
  showWindow()
  updateTray()
  app.on('activate', showWindow)
})
app.on('before-quit', () => { quitting = true; if (daemon) daemon.stdin.end() })
app.on('window-all-closed', () => {}) // stay in the menu bar
