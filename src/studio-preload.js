const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('studio', {
  info: game => ipcRenderer.invoke('studio:info', game),
  discipline: (game, target) => ipcRenderer.invoke('studio:discipline', game, target),
  launchGame: game => ipcRenderer.invoke('studio:launchGame', game),
  install: game => ipcRenderer.invoke('studio:install', game),
  overlay: game => ipcRenderer.invoke('studio:overlay', game),
  copyURL: game => ipcRenderer.invoke('studio:copyURL', game),
  layout: game => ipcRenderer.invoke('studio:layout', game),
  saveLayout: (game, layout) => ipcRenderer.invoke('studio:saveLayout', game, layout),
});
