const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("autolisting", {
  openExternal: (url) => ipcRenderer.send("open-external", url),
  saveDownload: (apiPath, name) => ipcRenderer.invoke("save-download", apiPath, name),
  showInFolder: (filePath) => ipcRenderer.send("show-in-folder", filePath),
  /** Ad links opened as autolisting:<link> (e.g. from a browser extension). Returns an unsubscribe function. */
  onOpenLinks: (callback) => {
    const handler = (_event, links) => callback(links);
    ipcRenderer.on("open-links", handler);
    ipcRenderer.send("links-ready");
    return () => ipcRenderer.removeListener("open-links", handler);
  },
  platform: process.platform,
});
