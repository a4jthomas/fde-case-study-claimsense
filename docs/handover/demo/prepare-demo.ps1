<#
  Gets the full demo stack ready, so the live demonstration starts with everything already populated.

    powershell -ExecutionPolicy Bypass -File .\docs\handover\demo\prepare-demo.ps1

  What it does (about 5 minutes after the first image build; the first build is longer):
    1. docker compose up -d --build        the API and the console
    2. python observability/setup.py       a fresh Prometheus key (every run) and the Grafana password; then starts Prometheus,
                                           Grafana and the agent exporter
    3. mints demo keys                     lead, alice and bob (people) and an agent key for each of the five adjusters
    4. triages all 20 claims               with the offline brain (no model, nothing leaves this machine)
    5. runs the golden gate and the wording evaluator once, so the gate panels have data

  The keys are written to .run\demo-keys.txt (git-ignored) and never printed. Open that file only off-screen, and copy a key
  when you need it. Grafana's password is in observability\secrets\grafana\admin-password.

  Each run adds a new set of keys; the older ones keep working. After the demo, revoke them (runbook, "Revoke a user") or run
  `docker compose down -v` to throw the demo data away.
  Needs Docker Desktop running, Python 3.10+ on PATH, and free ports 3100, 3200, 3300 and 9090.
#>
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
Set-Location $root
$run = Join-Path $root ".run"
New-Item -ItemType Directory -Force $run | Out-Null

function Step($t) { Write-Host "`n=== $t" -ForegroundColor Cyan }
function Fail($t) { Write-Host "FAILED: $t" -ForegroundColor Red; exit 1 }

# The base compose file has no container health check, so ask the API itself (GET /health needs no key).
function Wait-ApiHealthy($tries) {
  for ($i = 0; $i -lt $tries; $i++) {
    try {
      $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:3200/api/v1/health" -TimeoutSec 3
      if ($r.StatusCode -eq 200) { return $true }
    } catch { }
    Start-Sleep -Seconds 3
  }
  return $false
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Fail "Docker is not installed or not on PATH." }
docker info *> $null
if ($LASTEXITCODE -ne 0) { Fail "Docker is not running. Start Docker Desktop and rerun." }

Step "1. Start the API and the console"
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { Fail "docker compose up failed" }
if (-not (Wait-ApiHealthy 60)) { Fail "the API did not become healthy (docker compose logs api)" }

Step "2. Observability: Prometheus, Grafana and the agent exporter"
# Step 1 recreates the API container, which forgets any observer key made before. Always mint a fresh one (setup.py also
# restarts the API so it knows it), otherwise Prometheus is refused with a 401 and the API dashboards show "No data".
python observability/setup.py --rotate-key
if ($LASTEXITCODE -ne 0) { Fail "observability/setup.py failed" }
docker compose --profile observability up -d
if ($LASTEXITCODE -ne 0) { Fail "starting the observability profile failed" }
docker compose --profile observability restart prometheus | Out-Null
if (-not (Wait-ApiHealthy 40)) { Fail "the API did not come back after minting the observer key" }

Step "3. Mint the demo keys"
$env:MSYS_NO_PATHCONV = "1"
$keys = [ordered]@{}
$seats = @(@("lead", "lead"), @("alice", "adjuster"), @("bob", "adjuster")) + (@("alice", "bob", "carol", "david", "eve") | ForEach-Object { , @($_, "agent") })
foreach ($s in $seats) {
  $out = docker compose exec -T api python -m claimsense_api.keys add-user --adjuster $s[0] --role $s[1] --keys-file /data/keys.json | Out-String
  $m = [regex]::Match($out, "=(clmsn_\S+)")
  if (-not $m.Success) { Fail "could not mint a key for $($s[0]) ($($s[1]))" }
  $keys["$($s[0]):$($s[1])"] = $m.Groups[1].Value
}
docker compose restart api | Out-Null
if (-not (Wait-ApiHealthy 40)) { Fail "the API did not come back after the restart" }
$lines = @("# ClaimSense demo keys, made $(Get-Date -Format s). Keep this file off screen. Console http://localhost:3100")
foreach ($k in $keys.Keys) { $lines += "$k = $($keys[$k])" }
Set-Content -Path (Join-Path $run "demo-keys.txt") -Value $lines -Encoding ascii
Write-Host "keys written to .run\demo-keys.txt ($($keys.Count) keys; not shown here)"

Step "4. Triage all 20 claims with the offline brain"
$env:PYTHONPATH = Join-Path $root "agent\src"
$env:CLAIMSENSE_BASE_URL = "http://127.0.0.1:3200/api/v1"
$ok = 0; $bad = 0
foreach ($a in "alice", "bob", "carol", "david", "eve") {
  $env:CLAIMSENSE_API_KEY = $keys["${a}:agent"]
  $claims = python -m claimsense_agent list --api | Where-Object { $_ -match "^CLM-" }
  foreach ($c in $claims) {
    python -m claimsense_agent run --claim $c --brain mock --api --write *> $null
    if ($LASTEXITCODE -eq 0) { $ok++ } else { $bad++; Write-Host "  failed: $c ($a)" -ForegroundColor Red }
  }
}
Remove-Item Env:CLAIMSENSE_API_KEY -ErrorAction SilentlyContinue
Write-Host "triaged: $ok ok, $bad failed"
if ($ok -ne 20 -or $bad -ne 0) { Fail "expected all 20 claims to triage" }

Step "5. Record one run of the gate and the evaluator, for the dashboards"
python -m claimsense_agent eval --suite golden --min-pass 0.9 --mock | Select-Object -Last 3
python -m claimsense_agent evaluate --mock --suite golden | Select-Object -Last 2

Step "6. Check Prometheus can read the API"
$apiUp = $false
for ($i = 0; $i -lt 30 -and -not $apiUp; $i++) {
  try {
    $t = (Invoke-RestMethod -Uri "http://localhost:9090/api/v1/targets" -TimeoutSec 5).data.activeTargets | Where-Object { $_.labels.job -eq "api" }
    if ($t -and $t.health -eq "up") { $apiUp = $true }
  } catch { }
  if (-not $apiUp) { Start-Sleep -Seconds 3 }
}
if ($apiUp) { Write-Host "Prometheus is scraping the API." }
else { Write-Host "WARNING: Prometheus cannot scrape the API yet; the API dashboards will show No data (docker compose logs prometheus)." -ForegroundColor Yellow }

Write-Host "`nReady." -ForegroundColor Green
Write-Host "  Console     http://localhost:3100   (sign in with a key from .run\demo-keys.txt)"
Write-Host "  Grafana     http://localhost:3300   (user admin, password in observability\secrets\grafana\admin-password)"
Write-Host "  Prometheus  http://localhost:9090"
Write-Host "The API counters start from zero after this run: click through a few claims in the console for a minute or two, then open the dashboards and check every panel shows data."
