const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("autolisting", {
  openExternal: (url) => ipcRenderer.send("open-external", url),
  saveDownload: (apiPath, name) => ipcRenderer.invoke("save-download", apiPath, name),
  showInFolder: (filePath) => ipcRenderer.send("show-in-folder", filePath),
  platform: process.platform,
});
