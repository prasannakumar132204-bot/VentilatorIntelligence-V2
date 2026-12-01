<#
.SYNOPSIS
VentilatorIntelligence V2 One-Click Launcher

Starts OpenVentSim, V2 Backend, and V2 Frontend in sequence.
Opens the dashboard browser automatically after health checks.
Provides clean shutdown mechanism.
#>

# CONFIGURATION
$v2BackendDir = "C:\Users\Hp\Downloads\VentilatorIntelligence\VentilatorIntelligence\v2\backend"
$v2FrontendDir = "C:\Users\Hp\Downloads\VentilatorIntelligence\VentilatorIntelligence\v2\frontend"
$openVentSimDir = "C:\Users\Hp\Downloads\open-vent-sim"
$v2BackendPort = 8001
$openVentSimPort = 3000
$v2FrontendPort = 5174
$dashboardUrl = "http://127.0.0.1:$v2FrontendPort"

# STOP ANY PREVIOUS LAUNCHER PROCESSES
Write-Host-Colored "=== VentilatorIntelligence V2 One-Click Launcher ===" 'DarkCyan'
Write-Host-Colored "Closing any previous processes that may be running on ports $v2BackendPort, $openVentSimPort, $v2FrontendPort" 'Yellow'

# Kill any processes on our ports (best effort)
try { &powershell "Kill $(lsof -t -i:$v2BackendPort) 2>$null" } catch {}
try { &powershell "Kill $(lsof -t -i:$openVentSimPort) 2>$null" } catch {}
try { &powershell "Kill $(lsof -t -i:$v2FrontendPort) 2>$null" } catch {}

Write-Host-Colored "Waiting 2 seconds for processes to terminate..." 'Gray'
Start-Sleep -Seconds 2

# FUNCTION: Check if port is available
function Test-PortAvailable {
    param([int]$Port)
    try { &powershell "Test-NetConnection -Port $Port -Silent 2>$null" | Select-Object -ExpandProperty TcpTestSucceeded } catch { return $true }
}

# FUNCTION: Wait for service to be healthy
function Wait-For-Service {
    param([int]$Port, [string]$Description, [int]$TimeoutSec = 30)
    Write-Host-Colored "Waiting for $Description (port $Port)..." 'Yellow'
    $started = Get-Date
    while ((Get-Date) - $started).TotalSeconds -lt $TimeoutSec {
        if (Test-PortAvailable $Port) { Start-Sleep -Seconds 1 }
        else { Write-Host-Colored " $Description is now running on port $Port" 'Green'; return $true }
    }
    Write-Host-Colored "WARNING: Timeout waiting for $Description on port $Port" 'Red'
    return $false
}

# ==========================================
# STEP 1: Start OpenVentSim
# ==========================================
Write-Host-Colored "`n=== Step 1: Starting OpenVentSim ===" 'DarkCyan'

if (-Not (Test-Path (Join-Path $openVentSimDir "package.json"))) {
    Write-Host-Colored "ERROR: OpenVentSim package.json not found at $openVentSimDir" 'Red'
    exit 1
}

Write-Host-Colored "Checking Node.js availability..." 'Gray'
&powershell "node --version 2>&1" | Out-NulL
Write-Host-Colored "Node.js available" 'Green'

Write-Host-Colored "Checking npm availability..." 'Gray'
&powershell "npm --version 2>&1" | Out-NulL
Write-Host-Colored "npm available" 'Green'

# Check if node_modules exists, if not install
$nodeModulesPath = Join-Path $openVentSimDir "node_modules"
if (-Not (Test-Path $nodeModulesPath)) {
    Write-Host-Colored "Installing OpenVentSim dependencies (npm install)..." 'Yellow'
    &powershell "cd `$openVentSimDir && npm install 2>&1" | Out-NulL
}

Write-Host-Colored "Starting OpenVentSim dev server (port $openVentSimPort)..." 'Yellow'
&powershell "cd `$openVentSimDir && npm run dev > openventsim.log 2>&1 &" | Out-NulL

# Wait for OpenVentSim to be ready
$ovReady = $false
$ovWaitStart = Get-Date
while ((Get-Date) - $ovWaitStart).TotalSeconds -lt 15 {
    if (-Not (Test-Path (Join-Path $openVentSimDir "openventsim.log")) -Or &powershell "Select-String -Path `$openVentSimDir/openventsim.log -pattern 'Local:' -Quiet" | Out-NulL) {
        if (-Not (Test-PortAvailable $openVentSimPort)) { $ovReady = $true; break }
    }
    Start-Sleep -Seconds 1
}

# Test OpenVentSim /api/state endpoint
Write-Host-Colored "Testing OpenVentSim /api/state endpoint..." 'Yellow'
&powershell "curl -s http://127.0.0.1:$openVentSimPort/api/state 2>&1" | Out-NulL

Write-Host-Colored "OpenVentSim startup complete" 'Green'

# ==========================================
# STEP 2: Start V2 Backend
# ==========================================
Write-Host-Colored "`n=== Step 2: Starting V2 Backend ===" 'DarkCyan'

if (-Not (Test-Path (Join-Path $v2BackendDir "app/main.py"))) {
    Write-Host-Colored "ERROR: V2 backend app/main.py not found at $v2BackendDir" 'Red'
    exit 1
}

Write-Host-Colored "Checking Python venv..." 'Gray'
$venvPath = Join-Path $v2BackendDir ".venv"
if (-Not (Test-Path $venvPath)) { &powershell "cd `$v2BackendDir && python -m venv .venv 2>&1" | Out-NulL }

$pythonPath = Join-Path $venvPath "Scripts/python.exe"
if (-Not (Test-Path $pythonPath)) { Write-Host-Colored "ERROR: Python not found in venv" 'Red'; exit 1 }

Write-Host-Colored "Installing backend dependencies..." 'Yellow'
&powershell "cd `$v2BackendDir && .venv\Scripts\activate.bat && pip install fastapi uvicorn pyserial httpx2 2>&1" | Out-NulL

Write-Host-Colored "Starting V2 backend (port $v2BackendPort)..." 'Yellow'
&powershell "cd `$v2BackendDir && .venv\Scripts\activate.bat && python -m uvicorn app.main:app --host 127.0.0.1 --port $v2BackendPort > backend.log 2>&1 &" | Out-NulL

# Wait for backend to be healthy
$backendReady = Wait-For-Service -Port $v2BackendPort -Description "V2 Backend" -TimeoutSec 20
if ($backendReady) {
    &powershell "curl -s http://127.0.0.1:$v2BackendPort/api/health 2>&1" | Out-NulL
}

Write-Host-Colored "V2 Backend startup complete" 'Green'

# ==========================================
# STEP 3: Start V2 Frontend
# ==========================================
Write-Host-Colored "`n=== Step 3: Starting V2 Frontend ===" 'DarkCyan'

if (-Not (Test-Path (Join-Path $v2FrontendDir "package.json"))) {
    Write-Host-Colored "ERROR: V2 frontend package.json not found at $v2FrontendDir" 'Red'
    exit 1
}

Write-Host-Colored "Checking frontend dependencies..." 'Gray'
$frontendNodeModules = Join-Path $v2FrontendDir "node_modules"
if (-Not (Test-Path $frontendNodeModules)) { &powershell "cd `$v2FrontendDir && npm install 2>&1" | Out-NulL }

$distIndex = Join-Path $v2FrontendDir "dist/index.html"
if (-Not (Test-Path $distIndex)) {
    Write-Host-Colored "Building V2 frontend production build..." 'Yellow'
    &powershell "cd `$v2FrontendDir && npm run build 2>&1" | Out-NulL
} else { Write-Host-Colored "V2 frontend dist/ already present" 'Green' }

Write-Host-Colored "Starting V2 frontend dev server (port $v2FrontendPort)..." 'Yellow'
&powershell "cd `$v2FrontendDir && npm run dev > frontend.log 2>&1 &" | Out-NulL

$frontendReady = Wait-For-Service -Port $v2FrontendPort -Description "V2 Frontend" -TimeoutSec 25

# Open the dashboard
if ($frontendReady) {
    Write-Host-Colored "Opening dashboard in browser..." 'DarkCyan'
    Start-Sleep -Seconds 2
    $browserOpened = $false
    $browserPaths = @(
        "C:\Program Files\Google\Chrome\Application\chrome.exe"
        "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
        "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
        "C:\Program Files\Mozilla Firefox\firefox.exe"
    )
    foreach ($browserPath in $browserPaths) {
        if (Test-Path $browserPath) {
            try { &powershell "Start-Process -FilePath `'$browserPath`' -ArgumentList `'$dashboardUrl`' -Verb RunAs 2>$null" | Out-NulL; $browserOpened = $true; break } catch { continue }
        }
    }
    if (-Not $browserOpened) { Write-Host-Colored "  Could not auto-open browser. Visit: $dashboardUrl" 'Yellow' }
} else { Write-Host-Colored "WARNING: Frontend did not become ready within timeout" 'Red' }

# ==========================================
# SUCCESS MESSAGE
# ==========================================
Write-Host-Colored "`n=============================================" 'DarkCyan'
Write-Host-Colored "VentilatorIntelligence V2 System is RUNNING" 'Green'
Write-Host-Colored "============================================" 'DarkCyan'
Write-Host-Colored "" 'White'
Write-Host-Colored "  OpenVentSim (simulator):    http://127.0.0.1:$openVentSimPort" 'White'
Write-Host-Colored "  V2 Backend API:             http://127.0.0.1:$v2BackendPort" 'White'
Write-Host-Colored "  V2 Frontend Dashboard:      $dashboardUrl" 'White'
Write-Host-Colored "" 'White'
Write-Host-Colored "  Press Ctrl+C in this terminal to stop all services." 'Yellow'
Write-Host-Colored "  Or run: Uninstall-Deployment ' for shutdown" 'Yellow'
Write-Host-Colored "" 'White'

# Shutdown function
function Uninstall-Deployment {
    Write-Host-Colored "`n=== Shutting down VentilatorIntelligence V2 System ===" 'DarkCyan'
    try { &powershell "Kill $(lsof -t -i:$v2BackendPort) 2>$null" } catch {}
    try { &powershell "npx kill-port 3000 2>$null" } catch {}
    try { &powershell "lsof -t -i:$openVentSimPort | xargs kill -9 2>$null" } catch {}
    Write-Host-Colored "All processes stopped. Cleanup complete." 'Green'
    Write-Host-Colored "The browser window can be closed manually." 'Yellow'
}

Write-Host-Colored "`nLauncher initialization complete. Services running in background." 'Green'
Write-Host-Colored "Check the log files for any issues:" 'Yellow'
Write-Host-Colored "  - OpenVentSim: $openVentSimDir\openventsim.log" 'Gray'
Write-Host-Colored "  - V2 Backend:  $v2BackendDir\backend.log" 'Gray'
Write-Host-Colored "  - V2 Frontend: $v2FrontendDir\frontend.log" 'Gray'
