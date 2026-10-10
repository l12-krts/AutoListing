// Freezes the Python backend with PyInstaller (backend/autolisting-backend.spec) so the packaged
// app does not need Python. Uses backend/.venv; installs PyInstaller into it if missing.
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const backend = path.resolve(__dirname, "..", "..", "backend");
const isWin = process.platform === "win32";
const python = isWin ? path.join(backend, ".venv", "Scripts", "python.exe") : path.join(backend, ".venv", "bin", "python");

if (!fs.existsSync(python)) {
  console.error(`Python environment not found at ${python}.\nRun the setup script first (scripts/setup.sh or scripts\\setup.ps1).`);
  process.exit(1);
}

const run = (args) => execFileSync(python, args, { cwd: backend, stdio: "inherit" });

try {
  execFileSync(python, ["-c", "import PyInstaller"], { cwd: backend, stdio: "ignore" });
} catch {
  console.log("Installing PyInstaller…");
  run(["-m", "pip", "install", "pyinstaller>=6.10"]);
}

console.log("Freezing the backend…");
run(["-m", "PyInstaller", "autolisting-backend.spec", "--noconfirm", "--clean"]);
const exe = path.join(backend, "dist", "autolisting-backend", isWin ? "autolisting-backend.exe" : "autolisting-backend");
if (!fs.existsSync(exe)) {
  console.error(`The frozen backend was not created (${exe}).`);
  process.exit(1);
}
console.log(`Backend ready: ${exe}`);
