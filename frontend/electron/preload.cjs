const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("autolisting", {
  openExternal: (url) => ipcRenderer.send("open-external", url),
  platform: process.platform,
});
