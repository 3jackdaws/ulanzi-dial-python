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
  DIAL_VOICE: path.join(__dirname, '..', '..', 'tests', 'fake_voice.py'),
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
    const tabs = await js("[...document.querySelectorAll('.tab:not(.add):not(.default)')].map(t => t.textContent)")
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
    await js("document.querySelector('.tab:not(.default)').click()")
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

  async 'record takes system shortcuts from the daemon tap' () {
    const row3 = () => js("document.querySelector('#row-3 input').value")
    const type = (keycode, flags) => js(`window.dial.command({ cmd: 'type', keycode: ${keycode}, flags: ${flags} })`)
    await js("document.querySelector('#row-3 .record').click()")
    await sleep(100)
    await type(48, 0x100000) // cmd+tab, which macOS never lets reach the window
    await type(123, 0x40000 | 0x800000) // ctrl+left
    await until(async () => (await row3()) === 'cmd+tab ctrl+left', 'cmd+tab ctrl+left in row 3')
    await js("document.querySelector('#row-3 .record').click()") // Done
    await type(0, 0) // a: the tap is gone, so nothing is recorded
    await sleep(200)
    assert.equal(await row3(), 'cmd+tab ctrl+left')
  },

  async 'the default bindings fill inputs a layer leaves empty' () {
    await js("[...document.querySelectorAll('.tab')].find(t => t.textContent === 'Navigate').click()")
    await setRow(7, '') // Navigate's knob press, unbound
    await js("document.querySelector('.tab.default').click()")
    assert.equal(await js("getComputedStyle(document.querySelector('.layer-head')).display"), 'none')
    await setRow(7, '3')
    await js("[...document.querySelectorAll('.tab')].find(t => t.textContent === 'Navigate').click()")
    assert.match(await js("document.querySelector('#row-7 input').placeholder"), /3.*Default/)
    await js("document.querySelector('#save').click()")
    await until(() => savedConfig()?.default?.bindings['7'] === '3', 'default binding saved')
    await js("window.dial.command({ cmd: 'layer', index: 1 })")
    await until(async () => (await activeTab()) === 'Navigate', 'Navigate active')
    await press(7) // inherited from Default: choose option 3
    assert.equal((await fakeState()).prompt.chosen, 3) // leaves Navigate active, as later steps expect
  },

  async 'auto layers can only be set with apps listed' () {
    await js("[...document.querySelectorAll('.tab')].find(t => t.textContent === 'Navigate').click()")
    assert.equal(await js("document.querySelector('#auto').disabled"), true) // any app
    await js("document.querySelector('.tab:not(.default)').click()") // Claude Code: terminals
    assert.equal(await js("document.querySelector('#auto').disabled"), false)
    await js("document.querySelector('#auto').click()")
    await js("document.querySelector('#save').click()")
    await until(() => savedConfig()?.layers[0].auto === true, 'auto saved')
    assert.match(await js("document.querySelector('#apps-summary').textContent"), /switches here/)
  },

  async 'the last app in front can be added to the apps list' () {
    await js("[...document.querySelectorAll('.tab')].find(t => t.textContent === 'Navigate').click()")
    const button = "document.querySelector('#presets .front-app')"
    await until(() => js(`${button}?.textContent === '+ Terminal'`), 'button naming Terminal')
    await js(`${button}.click()`)
    assert.equal(await js("document.querySelector('#apps').value"), 'com.apple.Terminal')
    assert.equal(await js(`${button}.disabled`), true) // already listed
    await js("document.querySelector('#revert').click()")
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
  },

  async 'voice input starts as soon as it is turned on, without Save' () {
    const pill = () => js("document.querySelector('#voice-state').textContent")
    assert.equal(await pill(), 'off')
    await js("document.querySelector('#voice-enabled').click()")
    await until(() => js("!document.querySelector('#voice-progress').hidden"), 'a loading progress bar')
    await until(() => js("document.querySelector('#voice-text').textContent.startsWith('Loading NeMo…')"),
      'the loading stage')
    await until(async () => (await pill()) === 'say “hey claude”', 'voice to be ready')
    assert.equal(await js("document.querySelector('#voice-progress').hidden"), true)
    await js(`(() => {
      const wake = document.querySelector('#voice-wake')
      wake.value = 'hey dial'
      wake.dispatchEvent(new Event('change'))
    })()`)
    await until(async () => (await pill()) === 'say “hey dial”', 'voice to restart with the new wake phrase')
    assert.deepEqual(savedConfig().voice, { enabled: true, wake: true, wake_word: 'hey dial', submit_word: 'submit',
      talk_button: null, wake_button: null })
    assert.equal(await js("document.querySelector('#save').disabled"), true) // nothing left unsaved
  },

  async 'a dial input bound to voice:toggle starts listening' () {
    await js("[...document.querySelectorAll('.tab')].find(t => t.textContent === 'Navigate').click()")
    await setRow(5, 'voice:toggle')
    assert.equal(await js("document.querySelector('#save').disabled"), false) // a voice action is sendable
    await js("document.querySelector('#save').click()")
    await until(() => savedConfig()?.layers[1].bindings['5'] === 'voice:toggle', 'voice binding saved')
    await press(5)
    await until(async () => (await js("document.querySelector('#voice-state').textContent")) === 'listening', 'listening')
    assert.equal(await js("document.querySelector('#voice-text').textContent"), 'Run the tests')
    await js("document.querySelector('#voice-listen').click()") // Stop
    await until(async () => (await js("document.querySelector('#voice-state').textContent")) === 'say “hey dial”', 'idle again')
  },

  async 'the talk button listens and the wake phrase button turns the wake phrase off' () {
    const pill = () => js("document.querySelector('#voice-state').textContent")
    const pick = (index, role) => js(`(() => {
      const select = document.querySelector('#row-${index} select.role')
      select.value = '${role}'
      select.dispatchEvent(new Event('change'))
    })()`)
    await pick(3, 'talk')
    await until(async () => (await js("document.querySelector('#row-3').textContent")).includes('hold to dictate'), 'talk row')
    await press(3)
    await until(async () => (await pill()) === 'listening', 'listening from the talk button')
    await press(3)
    await until(async () => (await pill()) === 'say “hey dial”', 'tapped off')
    await pick(2, 'wake')
    await until(() => savedConfig().voice.wake_button === 2, 'wake button saved')
    await press(2)
    await until(async () => (await pill()) === 'ready', 'wake phrase off')
    assert.equal(await js("document.querySelector('#voice-wake-on').checked"), false)
    assert.equal(savedConfig().voice.wake, false)
    await js("document.querySelector('#voice-wake-on').click()")
    await until(async () => (await pill()) === 'say “hey dial”', 'wake phrase back on')
    await pick(3, 'keys') // back to its binding
    await until(() => savedConfig().voice.talk_button === null, 'talk button cleared')
    assert.equal(await js("document.querySelector('#row-3 input') !== null"), true)
  },

  async 'the Does menu binds a media key' () {
    await js(`(() => {
      const select = document.querySelector('#row-4 select.role')
      select.value = 'volumeup'
      select.dispatchEvent(new Event('change'))
    })()`)
    assert.match(await js("document.querySelector('#row-4').textContent"), /turns the volume up/)
    assert.equal(await js("document.querySelector('#save').disabled"), false) // sendable
    await js("document.querySelector('#save').click()")
    await until(() => savedConfig()?.layers[1].bindings['4'] === 'volumeup', 'media binding saved')
  },

  async 'turning voice input off stops it' () {
    await js("document.querySelector('#voice-enabled').click()")
    await until(async () => (await js("document.querySelector('#voice-state').textContent")) === 'off', 'voice off')
    assert.equal(await js("document.querySelector('#voice-listen').disabled"), true)
  }
}

app.whenReady().then(async () => {
  let failed = 0
  try {
    win = await until(() => BrowserWindow.getAllWindows()[0], 'window')
    await until(() => js("document.querySelectorAll('.tab').length === 4"), 'config to load') // Default, 2 layers, +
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
