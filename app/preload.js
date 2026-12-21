const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('dial', {
  state: () => ipcRenderer.invoke('state'),
  onEvent: fn => ipcRenderer.on('daemon', (_, ev) => fn(ev)),
  onRecorded: fn => ipcRenderer.on('recorded', (_, key) => fn(key)),
  onStopRecording: fn => ipcRenderer.on('stop-recording', () => fn()),
  command: cmd => ipcRenderer.send('command', cmd),
  record: on => ipcRenderer.send('record', on),
  restart: () => ipcRenderer.send('restart'),
  voice: cmd => ipcRenderer.send('voice', cmd),
  openMicrophone: () => ipcRenderer.send('open-microphone'),
  openAccessibility: () => ipcRenderer.send('open-accessibility')
})
