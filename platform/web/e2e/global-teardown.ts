import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";

export default async function globalTeardown() {
  const f = path.join(os.tmpdir(), "claimsense-e2e.json");
  if (!fs.existsSync(f)) return;
  const s = JSON.parse(fs.readFileSync(f, "utf8"));
  if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(s.apiPid), "/T", "/F"]);
  else try { process.kill(s.apiPid); } catch {}
  fs.rmSync(s.dir, { recursive: true, force: true });
  fs.rmSync(f, { force: true });
}
