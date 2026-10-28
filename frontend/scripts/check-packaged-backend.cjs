// After `npm run dist`: starts the backend bundled in the unpacked app (release/*-unpacked/resources/
// backend-bin) and waits for /api/health, so a broken freeze fails the build instead of the user.
// Also requires `captcha_solver: true` (the xe.gr reCAPTCHA solver and its FLAC encoder were bundled) and
// `name_model_runtime: true` (llama.cpp, which runs the owner-name model, imports with its libraries).
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");

const release = path.resolve(__dirname, "..", "release");
const name = process.platform === "win32" ? "autolisting-backend.exe" : "autolisting-backend";
const exe = fs
  .readdirSync(release)
  .filter((d) => d.endsWith("-unpacked"))
  .map((d) => path.join(release, d, "resources", "backend-bin", name))
  .find((p) => fs.existsSync(p));
if (!exe) {
  console.error(`No bundled backend found under ${release}/*-unpacked/resources/backend-bin.`);
  process.exit(1);
}

const port = 8799;
const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "autolisting-check-"));
const child = spawn(exe, ["--port", String(port)], {
  env: { ...process.env, AUTOLISTING_DATA_DIR: dataDir },
  stdio: "inherit",
  windowsHide: true,
});

const health = () =>
  new Promise((resolve) => {
    const req = http.get(`http://127.0.0.1:${port}/api/health`, (res) => {
      let body = "";
      res.on("data", (c) => (body += c));
      res.on("end", () => {
        try {
          resolve(res.statusCode === 200 ? JSON.parse(body) : null);
        } catch {
          resolve(null);
        }
      });
    });
    req.on("error", () => resolve(null));
    req.setTimeout(2000, () => req.destroy());
  });

(async () => {
  for (let i = 0; i < 90; i++) {
    if (child.exitCode !== null) break;
    const info = await health();
    if (info?.ok) {
      child.kill();
      if (!info.captcha_solver) {
        console.error(`Bundled backend runs, but the reCAPTCHA solver is missing or broken: ${exe}`);
        process.exit(1);
      }
      if (!info.name_model_runtime) {
        console.error(`Bundled backend runs, but llama.cpp (owner-name model) is missing or broken: ${exe}`);
        process.exit(1);
      }
      console.log(`Bundled backend answered /api/health (reCAPTCHA solver and name model runtime ready): ${exe}`);
      process.exit(0);
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  console.error(`Bundled backend did not answer /api/health: ${exe}`);
  child.kill();
  process.exit(1);
})();
