const { spawnSync } = require("node:child_process");
const { existsSync, readFileSync, writeFileSync } = require("node:fs");
const { homedir } = require("node:os");
const { join } = require("node:path");
const { randomBytes } = require("node:crypto");

process.chdir(__dirname);
const windows = process.platform === "win32";
const python = windows ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const env = {
  ...process.env,
  APP_DEMO: process.env.APP_DEMO || "1",
  SECRET_KEY: process.env.SECRET_KEY || randomBytes(32).toString("hex"),
  PYTHONUTF8: "1",
};

function run(command, args) {
  const result = spawnSync(command, args, { stdio: "inherit", env });
  if (result.error) console.error(result.error.message);
  if (result.status !== 0) process.exit(result.status ?? 1);
}

const marker = ".venv/ritm-requirements.txt";
const requirements = readFileSync("requirements.txt", "utf8");
const fresh = !existsSync(python);
if (fresh) {
  const candidates = windows
    ? ["py", join(homedir(), "miniconda3", "python.exe"), "python"]
    : ["python3", "python"];
  const check = "import sys, sqlite3; sys.exit(sys.version_info < (3, 10) or sqlite3.sqlite_version_info < (3, 37))";
  const base = candidates.find(cmd => spawnSync(cmd, ["-c", check], { stdio: "ignore" }).status === 0);
  if (!base) {
    console.error("Установите Python 3.14 и перезапустите VS Code.");
    process.exit(1);
  }
  run(base, ["-m", "venv", ".venv"]);
}
if (fresh || !existsSync(marker) || readFileSync(marker, "utf8") !== requirements) {
  run(python, ["-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements.txt"]);
  writeFileSync(marker, requirements);
}
const args = process.argv[2] === "seed-demo"
  ? ["seed-demo"]
  : ["run", "--host", "127.0.0.1", "--port", process.env.PORT || "5000"];
run(python, ["-m", "flask", "--app", "app", ...args]);
