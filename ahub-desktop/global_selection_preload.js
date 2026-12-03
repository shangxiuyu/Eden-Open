const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('ahubGlobalSelection', {
  onPayload: (callback) => {
    const handler = (_event, payload) => callback(payload);
    ipcRenderer.on('global-selection:payload', handler);
    return () => ipcRenderer.removeListener('global-selection:payload', handler);
  },
  action: (action) => ipcRenderer.send('global-selection:action', action),
});
