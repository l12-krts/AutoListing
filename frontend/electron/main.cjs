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

// No File/Edit/View/Window bar in the window. macOS keeps a minimal app + Edit menu in the system
// bar, because there copy/paste and Quit shortcuts only work through the menu.
function setMenu() {
  Menu.setApplicationMenu(isMac ? Menu.buildFromTemplate([{ role: "appMenu" }, { role: "editMenu" }]) : null);
}

app.whenReady().then(() => {
  setMenu();
  return createWindow();
});
app.on("window-all-closed", () => app.quit());
app.on("before-quit", stopBackend);
process.on("exit", stopBackend);
