const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('voxa', {
  rpc: (method, params = {}) => ipcRenderer.invoke('voxa:rpc', method, params),
  onEvent: (cb) => {
    const listener = (_, msg) => cb(msg);
    ipcRenderer.on('voxa:event', listener);
    return () => ipcRenderer.removeListener('voxa:event', listener);
  }
});
