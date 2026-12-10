param([string] $Python312)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$priorPythonPath = $env:PYTHONPATH
$priorTestDatabase = $env:GAADIDESK_TEST_POSTGRES_URL
if (-not $Python312) {
    $uvVersions = Join-Path $env:APPDATA 'uv\python'
    $Python312 = Get-ChildItem -LiteralPath $uvVersions -Directory -Filter 'cpython-3.12.*-windows-*' `
        -ErrorAction SilentlyContinue | Sort-Object Name -Descending | ForEach-Object {
            Join-Path $_.FullName 'python.exe'
        } | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}

Push-Location $root
try {
    Remove-Item Env:GAADIDESK_TEST_POSTGRES_URL -ErrorAction SilentlyContinue
    $verifyEnv = Join-Path $root '.venv\verify-gaadidesk-312'
    $verifyPython = Join-Path $verifyEnv 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $verifyPython)) {
        if ($Python312) { & $Python312 -m venv $verifyEnv }
        else { py.exe -3.12 -m venv $verifyEnv }
        if ($LASTEXITCODE -ne 0) { throw 'Provide a Python 3.12 executable with -Python312.' }
    }
    & $verifyPython -c 'import sys; assert sys.version_info[:2] == (3, 12)'
    if ($LASTEXITCODE -ne 0) { throw 'The verification environment requires Python 3.12.' }
    & $verifyPython -m pip install -r agent/requirements.txt pytest pytest-asyncio
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 dependency installation failed.' }

    $env:PYTHONPATH = "$root\agent;$root"
    & $verifyPython -m pytest workspace/tests agent/tests -q
    if ($LASTEXITCODE -ne 0) { throw 'Workspace or agent regression failed.' }
    Remove-Item Env:PYTHONPATH
    & $verifyPython -m pytest mock-tools/tests -q
    if ($LASTEXITCODE -ne 0) { throw 'Mock-tools regression failed.' }

    $name = 'gaadidesk-verify-' + [Guid]::NewGuid().ToString('N').Substring(0, 10)
    $password = [Guid]::NewGuid().ToString('N')
    docker.exe run --detach --rm --name $name -p 127.0.0.1::5432 `
        -e POSTGRES_DB=gaadidesk_test -e "POSTGRES_PASSWORD=$password" postgres:18-alpine
    if ($LASTEXITCODE -ne 0) { throw 'The disposable PostgreSQL container did not start. Check Docker Desktop.' }

    try {
        $address = (docker.exe port $name 5432/tcp).Trim()
        if ($LASTEXITCODE -ne 0 -or $address -notmatch '^127\.0\.0\.1:(\d+)$') {
            throw 'The PostgreSQL container did not publish a loopback port.'
        }
        $port = $Matches[1]
        $ready = $false
        foreach ($attempt in 1..30) {
            docker.exe exec $name pg_isready -h 127.0.0.1 -d gaadidesk_test -U postgres | Out-Null
            if ($LASTEXITCODE -eq 0) { $ready = $true; break }
            Start-Sleep -Seconds 1
        }
        if (-not $ready) { throw 'The PostgreSQL container did not become ready.' }
        $env:PYTHONPATH = "$root\agent;$root"
        $env:GAADIDESK_TEST_POSTGRES_URL = "postgresql+psycopg://postgres:$password@127.0.0.1:$port/gaadidesk_test"
        & $verifyPython -m pytest workspace/tests -q
        if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL workspace verification failed.' }
    } finally {
        docker.exe stop $name | Out-Null
    }
} finally {
    $env:GAADIDESK_TEST_POSTGRES_URL = $priorTestDatabase
    $env:PYTHONPATH = $priorPythonPath
    Pop-Location
}
