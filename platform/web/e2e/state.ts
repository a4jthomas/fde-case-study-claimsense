import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import type { E2E } from "./global-setup";

export const e2e = (): E2E => JSON.parse(fs.readFileSync(path.join(os.tmpdir(), "claimsense-e2e.json"), "utf8"));
