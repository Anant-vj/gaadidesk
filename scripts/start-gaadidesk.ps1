param(
    [int] $FrontendPort = 3000,
    [int] $BackendPort = 8011
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$preview = Join-Path $root 'workspace\.preview'
if (-not (Test-Path -LiteralPath (Join-Path $root 'web\node_modules\next\package.json'))) {
    throw 'Install frontend dependencies with npm.cmd --prefix web ci.'
}
New-Item -ItemType Directory -Path $preview -Force | Out-Null

$bytes = New-Object byte[] 32
$random = [Security.Cryptography.RandomNumberGenerator]::Create()
try { $random.GetBytes($bytes) } finally { $random.Dispose() }
$secret = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
$env:PYTHONPATH = "$(Join-Path $root 'agent');$root"
$env:GAADIDESK_BROKER_SECRET = $secret
$env:GAADIDESK_SECURE_COOKIE = 'false'
$env:GAADIDESK_DATABASE_URL = 'sqlite:///' + ((Join-Path $preview 'desk.db') -replace '\\','/')
$env:GAADIDESK_PROVIDER_REQUEST_CAP = '0'
$env:GAADIDESK_GEMINI_KEY = ''
$env:WORKSPACE_BROKER_SECRET = $secret
$env:WORKSPACE_API_URL = "http://127.0.0.1:$BackendPort"
$env:WORKSPACE_ALLOWED_ORIGIN = "http://127.0.0.1:$FrontendPort"
$env:NEXT_TELEMETRY_DISABLED = '1'

$backend = @{
    FilePath = $python
    ArgumentList = @('-m', 'uvicorn', 'workspace.api:app', '--host', '127.0.0.1', '--port', "$BackendPort")
    WorkingDirectory = $root
    PassThru = $true
    WindowStyle = 'Hidden'
    RedirectStandardOutput = Join-Path $preview 'api.log'
    RedirectStandardError = Join-Path $preview 'api-errors.log'
}
$child = Start-Process @backend
Push-Location $root
try {
    Write-Output "GaadiDesk preview: http://127.0.0.1:$FrontendPort and http://127.0.0.1:$FrontendPort/app"
    Write-Output "Demo API: http://127.0.0.1:$BackendPort/health"
    npm.cmd --prefix web run dev -- --port $FrontendPort
} finally {
    Pop-Location
    if (-not $child.HasExited) { Stop-Process -Id $child.Id -ErrorAction SilentlyContinue }
}
