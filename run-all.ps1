<#
  One command: run every test in order, then launch the console signed in as LEAD with all 20 claims triaged.

      .\run-all.ps1               tests, then launch
      .\run-all.ps1 -SkipTests    launch only
      .\run-all.ps1 -SkipE2E      skip the browser tests (the slow step)
      .\run-all.ps1 -OnlyE2E      run only the browser tests (step 7), no launch
      .\run-all.ps1 -WithPromptfoo  also run the promptfoo grader, the second evaluator (first use installs about 650 MB)
      .\run-all.ps1 -Stop         stop the API and console started by this script

  If PowerShell blocks the script:  powershell -ExecutionPolicy Bypass -File .\run-all.ps1
  Needs Python 3.10+ and Node 20+ (22.22.2, 24.15 or newer for -WithPromptfoo). Uses the offline mock brain: no accounts or keys needed.
  State (keys, audit log, triage results) lives in .run/ (git-ignored) and is rebuilt on every launch.
#>
param([switch]$SkipTests, [switch]$SkipE2E, [switch]$OnlyE2E, [switch]$WithPromptfoo, [switch]$Stop)

$ErrorActionPreference = "Stop"
$root   = $PSScriptRoot
$run    = Join-Path $root ".run"
$pidf   = Join-Path $run "pids.txt"
$apiUrl = "http://localhost:3200/api/v1"
$webUrl = "http://localhost:3100"

function Stop-Stack {
  if (Test-Path $pidf) {
    foreach ($p in Get-Content $pidf) { if ($p) { & cmd /c "taskkill /T /F /PID $p >nul 2>&1" } }
    Remove-Item $pidf -Force
  }
}

function Step([string]$title, [scriptblock]$body) {
  Write-Host "`n=== $title ===" -ForegroundColor Cyan
  & $body
  if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: $title (exit $LASTEXITCODE). Stopping before launch." -ForegroundColor Red; exit 1 }
}

function Wait-Url([string]$url, [string]$what) {
  for ($i = 0; $i -lt 90; $i++) {
    try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3 | Out-Null; return } catch {
      if ($_.Exception.Response) { return }   # any HTTP answer (e.g. 401) means it is up
      Start-Sleep 1
    }
  }
  throw "$what did not start. See the logs in $run"
}

if ($Stop) { Stop-Stack; Write-Host "Stopped."; exit 0 }

if ($OnlyE2E -and ($SkipE2E -or $SkipTests)) { throw "-OnlyE2E cannot be combined with -SkipE2E or -SkipTests." }
if ($WithPromptfoo -and ($OnlyE2E -or $SkipTests)) { throw "-WithPromptfoo adds a test step, so it cannot be combined with -OnlyE2E or -SkipTests." }

# ---------------------------------------------------------------- browser tests only
if ($OnlyE2E) {
  Push-Location "$root\platform\web"
  Step "Console browser tests" {
    npm install --no-audit --no-fund
    if ($LASTEXITCODE -eq 0) { npx playwright install chromium }
    if ($LASTEXITCODE -eq 0) { npm run test:e2e }
  }
  Pop-Location
  Write-Host "`nBrowser tests passed." -ForegroundColor Green
  exit 0
}

# ---------------------------------------------------------------- tests, in order
if (-not $SkipTests) {
  Push-Location "$root\agent"
  Step "1/7 Agent unit tests"   { python -m unittest discover -s tests }
  Pop-Location

  Push-Location "$root\platform\api"
  Step "2/7 API unit tests"     { python -m unittest discover -s tests }
  Pop-Location

  Step "3/7 Two-user access test (same claim, two users)" { python "$root\labs\two_user_access_test.py" --no-write }

  Push-Location "$root\agent"
  $env:PYTHONPATH = "src"
  Step "4/7 Golden evaluation gate" { python -m claimsense_agent eval --suite golden --min-pass 0.9 --mock }
  Step "5/7 Narrative evaluator (rule checks and negative controls)" { python -m claimsense_agent evaluate --mock --suite golden }
  if ($WithPromptfoo) {
    Step "5b Promptfoo grader, the second evaluator (installs promptfoo on first use)" { python "$root\evals\promptfoo\gate.py" --install }
  }
  Pop-Location

  Step "6/7 Success-criteria report (A1-A6)" { python "$root\agent\tools\report.py" }

  if ($SkipE2E) { Write-Host "`n=== 7/7 Console browser tests: skipped (-SkipE2E) ===" -ForegroundColor Yellow }
  else {
    Push-Location "$root\platform\web"
    Step "7/7 Console browser tests" {
      npm install --no-audit --no-fund
      if ($LASTEXITCODE -eq 0) { npx playwright install chromium }
      if ($LASTEXITCODE -eq 0) { npm run test:e2e }
    }
    Pop-Location
  }
  Write-Host "`nAll tests passed." -ForegroundColor Green
}

# ---------------------------------------------------------------- launch
Stop-Stack
foreach ($port in 3200, 3100) {
  if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
    throw "Port $port is already in use by something this script did not start. Free it and rerun."
  }
}
if (Test-Path $run) { Remove-Item $run -Recurse -Force }
New-Item -ItemType Directory $run | Out-Null
$keysFile = Join-Path $run "keys.json"

Write-Host "`n=== Launching ===" -ForegroundColor Cyan

# Keys: one lead, plus one agent key per adjuster so the agent can triage all 20 claims.
# (The README's --demo set has agent keys only for alice and bob, which covers 9 of 20.)
$env:PYTHONPATH = "$root\platform\api;$root\agent\src"
$keys = @{}
Push-Location "$root\platform\api"
$seats = @(,@("lead", "lead")) + (@("alice", "bob", "carol", "david", "eve") | ForEach-Object { , @($_, "agent") })
foreach ($s in $seats) {
  $out = python -m claimsense_api.keys --adjuster $s[0] --role $s[1] --keys-file $keysFile | Out-String
  $keys["$($s[0]):$($s[1])"] = [regex]::Match($out, "=(clmsn_\S+)").Groups[1].Value
}
Pop-Location
$leadKey = $keys["lead:lead"]
if (-not $leadKey) { throw "Could not mint the LEAD key" }

$pids = @()
$api = Start-Process python -PassThru -WindowStyle Hidden -WorkingDirectory "$root\platform\api" `
  -RedirectStandardOutput "$run\api.log" -RedirectStandardError "$run\api.err.log" `
  -ArgumentList "-m", "claimsense_api", "--port", "3200", "--keys-file", $keysFile, `
                "--audit-file", "$run\audit.jsonl", "--state-file", "$run\state.jsonl"
$pids += $api.Id
$pids | Set-Content $pidf
Wait-Url "$apiUrl/me" "The API"

# Triage every claim through the API, using each adjuster's agent key.
$env:CLAIMSENSE_BASE_URL = $apiUrl
$total = 0
Push-Location "$root\agent"
$env:PYTHONPATH = "src"
foreach ($name in "alice", "bob", "carol", "david", "eve") {
  $env:CLAIMSENSE_API_KEY = $keys["${name}:agent"]
  $ids = @(python -m claimsense_agent list --api)
  foreach ($id in $ids) {
    python -m claimsense_agent run --claim $id --api --write | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Triage failed for $id" }
  }
  $total += $ids.Count
  Write-Host ("  {0,-5} agent triaged {1} claims" -f $name, $ids.Count)
}
Pop-Location
Remove-Item Env:CLAIMSENSE_API_KEY
if ($total -ne 20) { throw "Expected 20 claims triaged, got $total" }

# Every triage above is in the agent audit log (who, what, result, tokens). Check its hash chain.
Push-Location "$root\agent"
$env:PYTHONPATH = "src"
python -m claimsense_agent audit verify
Pop-Location

# Console. CLAIMSENSE_ALLOW_PREFILL turns on the login page's ?key= prefill (off unless set).
if (-not (Test-Path "$root\platform\web\node_modules")) {
  Push-Location "$root\platform\web"; npm install --no-audit --no-fund; Pop-Location
}
# Production build, not `next dev`: the dev server compiles pages on demand and can reload the browser
# mid-sign-in ("Failed to fetch"), and it shows a dev-only banner.
Write-Host "  building the console..."
Push-Location "$root\platform\web"
npm run build *> "$run\web-build.log"
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "Console build failed. See $run\web-build.log" }
Pop-Location
$env:CLAIMSENSE_API_URL = $apiUrl
$env:CLAIMSENSE_ALLOW_PREFILL = "1"
$web = Start-Process npm.cmd -PassThru -WindowStyle Hidden -WorkingDirectory "$root\platform\web" `
  -RedirectStandardOutput "$run\web.log" -RedirectStandardError "$run\web.err.log" -ArgumentList "run", "start"
$pids += $web.Id
$pids | Set-Content $pidf
Wait-Url "$webUrl/login" "The console"

# Verify as LEAD before opening the browser.
$me = Invoke-RestMethod "$apiUrl/me" -Headers @{ Authorization = "Bearer $leadKey" }
$claims = Invoke-RestMethod "$apiUrl/claims" -Headers @{ Authorization = "Bearer $leadKey" }
$n = $claims.count
Write-Host ("`nSigned-in identity: {0} / role {1}; claims visible: {2}" -f $me.adjuster, $me.role, $n) -ForegroundColor Green

Start-Process "$webUrl/login?key=$leadKey"
Write-Host "Console: $webUrl   (LEAD key is prefilled; click Sign in)" -ForegroundColor Green
Write-Host "Stop everything with:  .\run-all.ps1 -Stop"
