// AutoListing desktop shell: starts the Python backend on a free local port,
// waits for it to answer, then opens the React UI pointed at it.
const { app, BrowserWindow, Menu, dialog, ipcMain, shell } = require("electron");
const { spawn, execFileSync } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const net = require("node:net");
const path = require("node:path");

const isWin = process.platform === "win32";
const isMac = process.platform === "darwin";
let backend = null;
let backendLog = "";
let mainWindow = null;

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

function backendDir() {
  // Development: ../backend next to the frontend folder.
  return path.resolve(__dirname, "..", "..", "backend");
}

// The installed app ships the backend frozen by PyInstaller (resources/backend-bin), so it needs no Python.
function bundledBackend() {
  if (!app.isPackaged) return null;
  const exe = path.join(process.resourcesPath, "backend-bin", isWin ? "autolisting-backend.exe" : "autolisting-backend");
  return fs.existsSync(exe) ? exe : null;
}

function findPython(dir) {
  const venv = isWin ? path.join(dir, ".venv", "Scripts", "python.exe") : path.join(dir, ".venv", "bin", "python");
  const candidates = [process.env.AUTOLISTING_PYTHON, venv, isWin ? "py" : "python3", "python"].filter(Boolean);
  for (const candidate of candidates) {
    if (candidate.includes(path.sep) && !fs.existsSync(candidate)) continue;
    try {
      execFileSync(candidate, ["-c", "import fastapi, undetected_chromedriver, psutil"], { stdio: "ignore", timeout: 20000 });
      return candidate;
    } catch {
      /* try the next one */
    }
  }
  return null;
}

function waitForHealth(base, timeoutMs = 90000) {
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve, reject) => {
    const attempt = () => {
      const req = http.get(`${base}/api/health`, (res) => {
        res.resume();
        if (res.statusCode === 200) return resolve();
        retry();
      });
      req.on("error", retry);
      req.setTimeout(2000, () => req.destroy());
    };
    const retry = () => {
      if (backend && backend.exitCode !== null) return reject(new Error("The backend stopped while starting."));
      if (Date.now() > deadline) return reject(new Error("The backend did not start in time."));
      setTimeout(attempt, 400);
    };
    attempt();
  });
}

async function startBackend() {
  const port = await freePort();
  const options = { env: { ...process.env, PYTHONUNBUFFERED: "1" }, windowsHide: true };
  const exe = bundledBackend();
  if (exe) {
    backend = spawn(exe, ["--port", String(port)], { ...options, cwd: path.dirname(exe) });
  } else {
    const dir = backendDir();
    const python = app.isPackaged ? null : findPython(dir);
    if (!python) {
      throw new Error(
        app.isPackaged
          ? "The app's background service is missing from this installation. Reinstall AutoListing."
          : `Python with the AutoListing requirements was not found.\n\nRun the setup script once:\n  ${isWin ? "scripts\\setup.ps1" : "scripts/setup.sh"}\n\nBackend folder: ${dir}`,
      );
    }
    backend = spawn(python, ["run.py", "--port", String(port)], { ...options, cwd: dir });
  }
  const keep = (chunk) => {
    backendLog = (backendLog + chunk.toString()).slice(-20000);
  };
  backend.stdout.on("data", keep);
  backend.stderr.on("data", keep);
  const base = `http://127.0.0.1:${port}`;
  await waitForHealth(base);
  return base;
}

function stopBackend() {
  if (!backend || backend.exitCode !== null) return;
  try {
    if (isWin) execFileSync("taskkill", ["/pid", String(backend.pid), "/T", "/F"], { stdio: "ignore" });
    else backend.kill("SIGTERM");
  } catch {
    /* already gone */
  }
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1320,
    height: 900,
    minWidth: 960,
    minHeight: 640,
    title: "AutoListing",
    show: false,
    backgroundColor: "#f5f5f5",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow.once("ready-to-show", () => mainWindow.show());
  // A reload starts a new page: it asks for the waiting links again (links-ready / requests-ready).
  mainWindow.webContents.on("did-start-loading", () => {
    linksReady = false;
    requestsReady = false;
  });
  // Links open in the user's normal browser, never inside the app.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });

  let api;
  try {
    api = await startBackend();
    apiBase = api;
  } catch (err) {
    const greek = app.getLocale().toLowerCase().startsWith("el");
    dialog.showMessageBoxSync({
      type: "error",
      title: greek ? "Το AutoListing δεν ξεκίνησε" : "AutoListing could not start",
      message: greek
        ? "Το AutoListing δεν μπόρεσε να ξεκινήσει την υπηρεσία παρασκηνίου."
        : "AutoListing could not start its background service.",
      detail: `${err.message}\n\n${backendLog.slice(-3000)}`,
    });
    app.quit();
    return;
  }

  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) await mainWindow.loadURL(`${devUrl}?api=${encodeURIComponent(api)}`);
  else await mainWindow.loadFile(path.join(__dirname, "..", "dist", "index.html"), { query: { api } });
}

let apiBase = null;

// Saves a file the backend serves (a full export, possibly gigabytes) where the user picks, streaming it
// straight to disk instead of through the page's memory. → {path} or {cancelled: true}.
ipcMain.handle("save-download", async (_e, apiPath, suggestedName) => {
  if (!apiBase || typeof apiPath !== "string" || !apiPath.startsWith("/api/")) throw new Error("Bad download path");
  const name = String(suggestedName || "download").replace(/[\\/:*?"<>|]/g, "_");
  const ext = path.extname(name).slice(1);
  const { canceled, filePath } = await dialog.showSaveDialog(mainWindow, {
    defaultPath: path.join(app.getPath("downloads"), name),
    filters: ext ? [{ name: ext.toUpperCase(), extensions: [ext] }] : [],
  });
  if (canceled || !filePath) return { cancelled: true };
  const partPath = `${filePath}.part`;
  await new Promise((resolve, reject) => {
    const req = http.get(`${apiBase}${apiPath}`, (res) => {
      if (res.statusCode !== 200) {
        let body = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => (body += chunk));
        res.on("end", () => reject(new Error(`HTTP ${res.statusCode}: ${body.slice(0, 500)}`)));
        return;
      }
      const out = fs.createWriteStream(partPath);
      res.pipe(out);
      out.on("finish", resolve);
      out.on("error", reject);
      res.on("error", reject);
    });
    req.on("error", reject);
  }).catch((err) => {
    fs.rmSync(partPath, { force: true });
    throw err;
  });
  fs.renameSync(partPath, filePath);
  return { path: filePath };
});

ipcMain.on("show-in-folder", (_e, filePath) => {
  if (typeof filePath === "string" && fs.existsSync(filePath)) shell.showItemInFolder(filePath);
});

ipcMain.on("open-external", (_e, url) => {
  if (typeof url === "string" && /^https?:\/\//.test(url)) shell.openExternal(url);
});

// --- autolisting:<ad link> (e.g. a browser extension's "Add with AutoListing" button) ---------------------
// The link is handed to the window, which starts a manual upload for it (App.tsx). Any web page can open an
// autolisting: link, so only xe.gr / spitogatos.gr addresses are accepted.
const SCHEME = "autolisting";
const pendingLinks = [];
let linksReady = false;

/** "autolisting:https://www.xe.gr/…", "autolisting://https://…", "autolisting:https%3A%2F%2F…" or
 * "autolisting://open?url=…" → the ad's address, or null when it is not an xe.gr / spitogatos.gr link. */
function adLinkFrom(raw) {
  if (typeof raw !== "string" || !raw.toLowerCase().startsWith(`${SCHEME}:`)) return null;
  let rest = raw.slice(SCHEME.length + 1).trim().replace(/^\/\/(?=https?)/i, "");
  const query = rest.match(/^(?:\/\/)?[\w-]*\/?\?(?:.*&)?url=([^&]+)/i);
  if (query) rest = query[1];
  if (/^https?%3A/i.test(rest)) {
    try {
      rest = decodeURIComponent(rest);
    } catch {
      return null;
    }
  }
  // Some browsers and Windows drop a slash or the colon of "https://" inside a custom-scheme link.
  rest = rest.replace(/^(https?):?\/*/i, "$1://");
  let url;
  try {
    url = new URL(rest);
  } catch {
    return null;
  }
  if (!/^https?:$/.test(url.protocol) || !/(^|\.)(xe\.gr|spitogatos\.gr)$/i.test(url.hostname)) return null;
  return url.toString();
}

// --- autorequest:details?<fields> / autorequest:freeform?text=<text> (a buyer's request, AutoRequest) -------
// Handed to the window as {kind, params}; the backend reads them (POST /api/autorequest/link,
// docs/AUTOREQUEST_LINKS.md). Nothing is opened or fetched from them here.
const REQUEST_SCHEME = "autorequest";
const REQUEST_KINDS = ["details", "freeform"];
const MAX_REQUEST_LINK = 32000; // characters: a long pasted e-mail fits, a runaway link does not
const pendingRequests = [];
let requestsReady = false;

/** "autorequest:details?name=…&phone=…", "autorequest://details/?…", "autorequest:freeform?text=…" →
 * {kind, params: {name: [values]}}, or null. */
function requestLinkFrom(raw) {
  if (typeof raw !== "string" || raw.length > MAX_REQUEST_LINK || !raw.toLowerCase().startsWith(`${REQUEST_SCHEME}:`)) return null;
  const rest = raw.slice(REQUEST_SCHEME.length + 1).trim().replace(/^\/\//, "");
  const m = rest.match(/^([a-z]+)\/?\??([\s\S]*)$/i);
  if (!m || !REQUEST_KINDS.includes(m[1].toLowerCase())) return null;
  const kind = m[1].toLowerCase();
  const params = {};
  try {
    for (const [key, value] of new URLSearchParams(m[2])) (params[key.toLowerCase()] ??= []).push(value);
  } catch {
    return null;
  }
  if (kind === "freeform" && !(params.text || []).join("").trim()) return null;
  if (kind === "details" && !Object.keys(params).length) return null;
  return { kind, params };
}

function flushRequests() {
  if (!requestsReady || !mainWindow || mainWindow.isDestroyed() || !pendingRequests.length) return;
  mainWindow.webContents.send("open-requests", pendingRequests.splice(0));
}

ipcMain.on("requests-ready", () => {
  requestsReady = true;
  flushRequests();
});

function flushLinks() {
  if (!linksReady || !mainWindow || mainWindow.isDestroyed() || !pendingLinks.length) return;
  mainWindow.webContents.send("open-links", pendingLinks.splice(0));
}

function receiveLinks(args) {
  const links = args.map(adLinkFrom).filter(Boolean);
  const requests = args.map(requestLinkFrom).filter(Boolean);
  const ignored = args.filter((a) => typeof a === "string" && a.toLowerCase().startsWith(`${SCHEME}:`) && !adLinkFrom(a));
  if (ignored.length) console.warn("Ignored autolisting: links that are not xe.gr / spitogatos.gr ads:", ignored);
  const badRequests = args.filter((a) => typeof a === "string" && a.toLowerCase().startsWith(`${REQUEST_SCHEME}:`) && !requestLinkFrom(a));
  if (badRequests.length) console.warn("Ignored autorequest: links that are not details?… / freeform?text=…:", badRequests.length);
  if (!links.length && !requests.length) return;
  pendingLinks.push(...links);
  pendingRequests.push(...requests);
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  }
  flushLinks();
  flushRequests();
}

ipcMain.on("links-ready", () => {
  linksReady = true;
  flushLinks();
});

/** Make autolisting: / autorequest: links open this app. The installer registers them too (package.json
 * "protocols"); a copy run from the repo does not, so it never takes the links away from the installed app. */
const SCHEMES = [SCHEME, REQUEST_SCHEME];
function registerScheme() {
  if (!app.isPackaged) return;
  try {
    if (process.platform === "linux") registerLinuxScheme();
    else for (const scheme of SCHEMES) app.setAsDefaultProtocolClient(scheme);
  } catch (err) {
    console.warn("Could not register the autolisting: / autorequest: link handlers:", err);
  }
}

// An AppImage is not installed, so nothing tells the desktop it handles autolisting: links: a .desktop file
// in the user's applications folder does (pointing at this AppImage, wherever it is now).
function registerLinuxScheme() {
  const appImage = process.env.APPIMAGE;
  if (!appImage) return SCHEMES.forEach((scheme) => app.setAsDefaultProtocolClient(scheme));
  const dir = path.join(app.getPath("home"), ".local", "share", "applications");
  const file = path.join(dir, "autolisting-links.desktop");
  const entry = [
    "[Desktop Entry]",
    "Type=Application",
    "Name=AutoListing",
    `Exec="${appImage.replace(/"/g, '\\"')}" %u`,
    "Terminal=false",
    "NoDisplay=true",
    `MimeType=${SCHEMES.map((scheme) => `x-scheme-handler/${scheme};`).join("")}`,
    "",
  ].join("\n");
  fs.mkdirSync(dir, { recursive: true });
  if (!fs.existsSync(file) || fs.readFileSync(file, "utf8") !== entry) fs.writeFileSync(file, entry);
  try {
    execFileSync("xdg-mime", ["default", "autolisting-links.desktop", ...SCHEMES.map((scheme) => `x-scheme-handler/${scheme}`)], {
      stdio: "ignore",
      timeout: 10000,
    });
  } catch {
    /* xdg-utils missing: the browser asks which program to use */
  }
}

// One AutoListing at a time: a link clicked while it runs reaches this window (Windows / Linux start a second
// copy with the link in its command line, which hands it over and quits).
const isPrimary = app.requestSingleInstanceLock();
if (!isPrimary) {
  app.quit();
} else {
  app.on("second-instance", (_event, argv) => receiveLinks(argv));
  // macOS hands links over with an event, also before the app is ready.
  app.on("open-url", (event, url) => {
    event.preventDefault();
    receiveLinks([url]);
  });
  receiveLinks(process.argv.slice(1));
}

// No File/Edit/View/Window bar in the window. macOS keeps a minimal app + Edit menu in the system
// bar, because there copy/paste and Quit shortcuts only work through the menu.
function setMenu() {
  Menu.setApplicationMenu(isMac ? Menu.buildFromTemplate([{ role: "appMenu" }, { role: "editMenu" }]) : null);
}

app.whenReady().then(() => {
  if (!isPrimary) return;
  setMenu();
  registerScheme();
  return createWindow();
});
app.on("window-all-closed", () => app.quit());
app.on("before-quit", stopBackend);
process.on("exit", stopBackend);
