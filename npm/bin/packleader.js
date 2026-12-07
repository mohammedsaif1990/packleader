#!/usr/bin/env node
"use strict";

const { spawnSync } = require("node:child_process");

const version = require("../package.json").version;
const args = process.argv.slice(2);
const spec = process.env.PACKLEADER_SPEC || `packleader==${version}`;

// Runs cmd; returns null only when the command is missing (ENOENT).
// A started child ends the launcher: its exit status is final.
function spawnOrMissing(cmd, cmdArgs) {
  let result;
  try {
    result = spawnSync(cmd, cmdArgs, { stdio: "inherit" });
  } catch (err) {
    if (err && err.code === "ENOENT") {
      return null;
    }
    console.error(
      `packleader: could not start: ${err && err.message ? err.message : err}`
    );
    process.exit(1);
  }
  if (result.error) {
    if (result.error.code === "ENOENT") {
      return null;
    }
    console.error(`packleader: could not start: ${result.error.message}`);
    process.exit(1);
  }
  process.exit(result.status === null ? 1 : result.status);
  return null;
}

function pythonHasPackleader(cmd) {
  const probe = spawnSync(cmd, ["-c", "import packleader"], {
    stdio: "ignore",
  });
  return !probe.error && probe.status === 0;
}

let missing = spawnOrMissing("uvx", ["--from", spec, "pl", ...args]);
if (missing === null) {
  missing = spawnOrMissing("pipx", ["run", "--spec", spec, "pl", ...args]);
}
if (missing === null) {
  for (const py of ["python3", "python"]) {
    if (pythonHasPackleader(py)) {
      const fallback = spawnSync(py, ["-m", "packleader", ...args], {
        stdio: "inherit",
      });
      if (fallback.error) {
        console.error(
          `packleader: could not start: ${fallback.error.message}`
        );
        process.exit(1);
      }
      process.exit(fallback.status === null ? 1 : fallback.status);
    }
  }
  console.error(
    "packleader: no packleader install found and neither uvx nor pipx is available."
  );
  console.error(
    "Install uv from https://docs.astral.sh/uv/ (uv tool) or install packleader with pipx or pip."
  );
  console.error("Then run: npx packleader --version");
  process.exit(1);
}
