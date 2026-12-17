const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('klangfeld', {
  rpc: (method, params = {}) => ipcRenderer.invoke('klangfeld:rpc', method, params),
  setBackgroundMode: (enabled) => ipcRenderer.invoke('klangfeld:setBackgroundMode', enabled),
  openFile: (filters) => ipcRenderer.invoke('klangfeld:openFile', filters),
  saveFile: (defaultName, content) => ipcRenderer.invoke('klangfeld:saveFile', defaultName, content),
  onEvent: (cb) => {
    const listener = (_, msg) => cb(msg);
    ipcRenderer.on('klangfeld:event', listener);
    return () => ipcRenderer.removeListener('klangfeld:event', listener);
  }
});
