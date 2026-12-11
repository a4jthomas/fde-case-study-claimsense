import { login } from "./actions";

const MESSAGES: Record<string, string> = {
  missing: "Paste your API key.",
  invalid: "That key was not recognised.",
  expired: "Your key is no longer valid. Sign in again.",
  API_UNREACHABLE: "Cannot reach the ClaimSense API. Is it running on port 3200?",
};

export default function LoginPage({ searchParams }: { searchParams: { error?: string; key?: string } }) {
  const error = searchParams.error ? MESSAGES[searchParams.error] ?? `Sign-in failed (${searchParams.error}).` : null;
  // Demo launcher only: run-all.ps1 sets CLAIMSENSE_ALLOW_PREFILL=1 so ?key= fills the field. Off by default.
  const prefill = process.env.CLAIMSENSE_ALLOW_PREFILL === "1" ? searchParams.key : undefined;
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <form action={login} className="w-full max-w-sm rounded-xl bg-white p-8 shadow-card ring-1 ring-cs-line">
        <div className="mb-6">
          <div className="text-xl font-semibold tracking-tight text-cs-deep">ClaimSense</div>
          <div className="text-sm text-cs-muted">Adjuster console</div>
        </div>
        <label htmlFor="key" className="mb-1 block text-xs font-medium uppercase tracking-wide text-cs-muted">
          API key
        </label>
        <input
          id="key"
          name="key"
          type="text"
          spellCheck={false}
          autoCapitalize="off"
          data-lpignore="true"
          data-1p-ignore="true"
          style={{ WebkitTextSecurity: "disc" } as React.CSSProperties}
          autoComplete="off"
          autoFocus
          defaultValue={prefill}
          placeholder="clmsn_…"
          className="w-full rounded-md border border-cs-line px-3 py-2 font-mono text-sm outline-none focus:border-cs focus:ring-2 focus:ring-cs/20"
        />
        {error && <p className="mt-3 rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-rose-200">{error}</p>}
        <button type="submit" className="mt-5 w-full rounded-md bg-cs px-3 py-2 text-sm font-semibold text-white hover:bg-cs-deep">
          Sign in
        </button>
        <p className="mt-4 text-xs text-cs-muted">
          Your key is your adjuster seat. You will only see the claims assigned to you unless it is a lead key. Mint demo keys with{" "}
          <code className="font-mono">make keys</code>.
        </p>
      </form>
    </main>
  );
}
