// End-to-end smoke test: the real app (main.js + window) against tests/fake_daemon.py, which runs the
// real Daemon with a throwaway config and no dial. Run with: electron test/smoke.js
// Checks state only: what the window shows, the saved config file, the fake Claude prompt and fake dial.
const { app, BrowserWindow } = require('electron')
const assert = require('node:assert/strict')
const fs = require('fs')
const os = require('os')
const path = require('path')

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'dial-smoke-'))
const CONFIG = path.join(tmp, 'bindings.json')
Object.assign(process.env, {
  DIAL_DAEMON: path.join(__dirname, '..', '..', 'tests', 'fake_daemon.py'),
  DIAL_CONFIG: CONFIG,
  DIAL_HIDDEN: '1'
})
app.setPath('userData', path.join(tmp, 'userData')) // fresh localStorage
require('../main.js')

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
async function until (fn, what, ms = 8000) {
  const end = Date.now() + ms
  for (;;) {
    const value = await fn()
    if (value) return value
    if (Date.now() > end) throw new Error(`timed out waiting for ${what}`)
    await sleep(50)
  }
}

let win
const js = code => win.webContents.executeJavaScript(code)
const press = index => js(`window.dial.command({ cmd: 'press', index: ${index} })`)
const activeTab = () => js("document.querySelector('.tab.active')?.textContent")
const savedConfig = () => fs.existsSync(CONFIG) ? JSON.parse(fs.readFileSync(CONFIG, 'utf8')) : null
const setRow = (index, value) => js(`(() => {
  const input = document.querySelector('#row-${index} input')
  input.value = ${JSON.stringify(value)}
  input.dispatchEvent(new Event('input'))
})()`)
// State of the fake daemon's Claude prompt and dial: {prompt: {...}, motor: n}
async function fakeState () {
  await js("window.__state = null; window.dial.onEvent(e => { if (e.event === 'state') window.__state = e }); window.dial.command({ cmd: 'state' })")
  return until(() => js('window.__state'), 'fake daemon state')
}

const steps = {
  async 'window shows the default layers on the dial picture' () {
    const tabs = await js("[...document.querySelectorAll('.tab:not(.add)')].map(t => t.textContent)")
    assert.deepEqual(tabs, ['Claude Code', 'Navigate'])
    assert.equal(await activeTab(), 'Claude Code')
    assert.equal(await js("document.querySelectorAll('#dial-photo .spot').length"), 10)
  },

  async 'dial input reaches the prompt through the active layer' () {
    await press(10) // down
    await press(7) // enter
    const { prompt } = await fakeState()
    assert.equal(prompt.chosen, 2)
  },

  async 'the layer button switches the active layer' () {
    await press(8)
    await until(async () => (await activeTab()) === 'Navigate', 'Navigate to become active')
  },

  async 'an edited binding is saved to the config file' () {
    await js("document.querySelectorAll('.tab')[0].click()")
    await setRow(7, 'cmd+k')
    await js("document.querySelector('#save').click()")
    await until(() => savedConfig()?.layers[0].bindings['7'] === 'cmd+k', 'config file to have cmd+k')
    await until(() => js("document.querySelector('#save').disabled"), 'save to settle')
  },

  async 'an unsendable binding blocks saving and can be reverted' () {
    await setRow(1, 'hyper+x')
    assert.equal(await js("document.querySelector('#save').disabled"), true)
    assert.match(await js("document.querySelector('#errors').textContent"), /hyper\+x/)
    await js("document.querySelector('#revert').click()")
    assert.equal(await js("document.querySelector('#row-1 input').value"), 'esc')
    assert.equal(savedConfig().layers[0].bindings['1'], 'esc')
  },

  async 'record captures a macro until Done' () {
    const row2 = () => js("document.querySelector('#row-2 input').value")
    await js("document.querySelector('#row-2 .record').click()")
    await sleep(100)
    for (const [keyCode, modifiers] of [['A', ['meta']], ['C', ['meta']], ['Escape', []]]) {
      win.webContents.sendInputEvent({ type: 'keyDown', keyCode, modifiers })
      win.webContents.sendInputEvent({ type: 'keyUp', keyCode, modifiers })
    }
    await until(async () => (await row2()) === 'cmd+a cmd+c esc', 'macro in row 2 (replacing shift+tab)')
    await js("document.querySelector('#row-2 .record').click()") // Done
    win.webContents.sendInputEvent({ type: 'keyDown', keyCode: 'Z', modifiers: [] })
    await sleep(200)
    assert.equal(await row2(), 'cmd+a cmd+c esc') // not recording any more
    assert.equal(await js("document.querySelector('#row-2 .record').textContent"), 'Record')
  },

  async 'the haptics slider sets the dial and is remembered' () {
    await until(() => js("!document.querySelector('#haptics').disabled"), 'haptics to be read from the dial')
    assert.equal(await js("document.querySelector('#haptics').value"), '255')
    await js(`(() => {
      const slider = document.querySelector('#haptics')
      slider.value = 64
      slider.dispatchEvent(new Event('input'))
      slider.dispatchEvent(new Event('change'))
    })()`)
    await until(async () => (await fakeState()).motor === 64, 'fake dial strength 64')
    assert.equal(savedConfig().haptics, 64)
    assert.equal(await js("document.querySelector('#haptics-value').textContent"), '25%')
  },

  async 'identify learns the button layout and restores the layer' () {
    await js("document.querySelector('#identify').click()")
    for (const index of [3, 2, 1, 8, 6, 5, 4]) await press(index) // 8 also switches layer meanwhile
    await until(async () => (await js("document.querySelector('#identify').textContent")) === 'Identify buttons',
      'identify to finish')
    assert.deepEqual(await js("JSON.parse(localStorage.getItem('dial-layout'))"), {
      'top-left': 3, 'top-middle': 2, 'top-right': 1, 'left-upper': 8, 'left-lower': 6, 'right-upper': 5, 'right-lower': 4
    })
    assert.equal(await js("document.querySelector('.spot.button').dataset.index"), '3')
    await until(async () => (await activeTab()) === 'Navigate', 'layer restored to Navigate')
  }
}

app.whenReady().then(async () => {
  let failed = 0
  try {
    win = await until(() => BrowserWindow.getAllWindows()[0], 'window')
    await until(() => js("document.querySelectorAll('.tab').length === 3"), 'config to load')
  } catch (e) {
    console.log(`not ok - app starts: ${e.message}`)
    app.exit(1)
    return
  }
  for (const [name, step] of Object.entries(steps)) {
    try {
      await step()
      console.log(`ok - ${name}`)
    } catch (e) {
      failed++
      console.log(`not ok - ${name}\n  ${e.message.split('\n').join('\n  ')}`)
    }
  }
  console.log(failed ? `${failed} failed` : 'all passed')
  fs.rmSync(tmp, { recursive: true, force: true })
  app.exit(failed ? 1 : 0)
})
