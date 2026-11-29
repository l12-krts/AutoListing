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
  /** Buyer requests opened as autorequest:details?… / autorequest:freeform?text=… ({kind, params}). */
  onOpenRequests: (callback) => {
    const handler = (_event, requests) => callback(requests);
    ipcRenderer.on("open-requests", handler);
    ipcRenderer.send("requests-ready");
    return () => ipcRenderer.removeListener("open-requests", handler);
  },
  platform: process.platform,
});
