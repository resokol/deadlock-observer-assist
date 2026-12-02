const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('pov', {
  load: () => ipcRenderer.invoke('pov:load'),
  save: settings => ipcRenderer.invoke('pov:save', settings),
  inputs: endpoint => ipcRenderer.invoke('pov:inputs', endpoint),
  switch: (endpoint, action, source, destination) => ipcRenderer.invoke('pov:switch', endpoint, action, source, destination)
});
