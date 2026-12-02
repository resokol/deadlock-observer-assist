const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('pov', {
  load: () => ipcRenderer.invoke('pov:load'),
  save: settings => ipcRenderer.invoke('pov:save', settings),
  storePhoto: bytes => ipcRenderer.invoke('pov:store-photo', bytes),
  previewPhoto: id => ipcRenderer.invoke('pov:photo-preview', id),
  addPhoto: (endpoint, id) => ipcRenderer.invoke('pov:add-photo', endpoint, id),
  deadlock: () => ipcRenderer.invoke('pov:deadlock'),
  inputs: endpoint => ipcRenderer.invoke('pov:inputs', endpoint),
  switch: (endpoint, action, source, destination) => ipcRenderer.invoke('pov:switch', endpoint, action, source, destination)
});
