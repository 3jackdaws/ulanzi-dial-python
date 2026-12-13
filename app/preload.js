const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('dial', {
  state: () => ipcRenderer.invoke('state'),
  onEvent: fn => ipcRenderer.on('daemon', (_, ev) => fn(ev)),
  onRecorded: fn => ipcRenderer.on('recorded', (_, key) => fn(key)),
  command: cmd => ipcRenderer.send('command', cmd),
  record: on => ipcRenderer.send('record', on),
  restart: () => ipcRenderer.send('restart'),
  openAccessibility: () => ipcRenderer.send('open-accessibility')
})
