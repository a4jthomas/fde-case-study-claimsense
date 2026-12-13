import { spawn, spawnSync, ChildProcess } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const ROOT = path.resolve(__dirname, "..", "..", "..");
const API_PORT = 3210;
const STATE = path.join(os.tmpdir(), "claimsense-e2e.json");

export type E2E = { keys: Record<string, string>; claims: Record<string, string[]>; apiPid: number; dir: string };

async function waitFor(url: string, ms = 20_000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {}
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`timed out waiting for ${url}`);
}

export default async function globalSetup() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "claimsense-e2e-"));
  const keysFile = path.join(dir, "keys.json");

  // Mint a fresh key set into the temp file. Keys are printed once; capture them, never log them.
  const mint = spawnSync("python", ["-m", "claimsense_api.keys", "--demo", "--keys-file", keysFile], {
    cwd: path.join(ROOT, "platform", "api"),
    encoding: "utf8",
  });
  if (mint.status !== 0) throw new Error("could not mint keys: " + mint.stderr);
  const keys: Record<string, string> = {};
  for (const m of mint.stdout.matchAll(/CLAIMSENSE_API_KEY_([A-Z_]+)=(clmsn_\S+)/g)) keys[m[1]] = m[2];

  const api: ChildProcess = spawn(
    "python",
    ["-m", "claimsense_api", "--port", String(API_PORT), "--keys-file", keysFile, "--audit-file", path.join(dir, "audit.jsonl"), "--state-file", path.join(dir, "state.jsonl")],
    { cwd: path.join(ROOT, "platform", "api"), stdio: "ignore", detached: false },
  );
  await waitFor(`http://localhost:${API_PORT}/api/v1/health`);

  const base = `http://localhost:${API_PORT}/api/v1`;
  const list = async (key: string): Promise<string[]> =>
    ((await (await fetch(`${base}/claims`, { headers: { Authorization: `Bearer ${key}` } })).json()) as { claims: { claim_id: string }[] }).claims.map((c) => c.claim_id).sort();
  const claims = { ALICE: await list(keys.ALICE), BOB: await list(keys.BOB) };

  // Seed some agent results through the real CLI, with an AGENT key (people cannot write results).
  const agent = (key: string, claim: string) =>
    spawnSync("python", ["-m", "claimsense_agent", "run", "--claim", claim, "--api", "--write", "--mock"], {
      cwd: path.join(ROOT, "agent"),
      encoding: "utf8",
      env: { ...process.env, PYTHONPATH: path.join(ROOT, "agent", "src"), CLAIMSENSE_BASE_URL: base, CLAIMSENSE_API_KEY: key, CLAIMSENSE_AUDIT_LOG: path.join(dir, "agent-audit.jsonl") },
    });
  for (const c of ["CLM-2024-1800", "CLM-2024-2092"]) {
    const r = agent(keys.ALICE_AGENT, c);
    if (r.status !== 0) throw new Error(`agent could not triage ${c}: ${r.stdout.slice(-300)}${r.stderr.slice(-300)}`);
  }
  agent(keys.BOB_AGENT, claims.BOB[0]);

  const state: E2E = { keys, claims, apiPid: api.pid!, dir };
  fs.writeFileSync(STATE, JSON.stringify(state));
}
