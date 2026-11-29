$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    New-Item -ItemType Directory -Force -Path 'build' | Out-Null
    & g++ -std=c++17 -O2 -Wall -Wextra -Wpedantic -static -o build/philosophers.exe src/main.cpp
    if ($LASTEXITCODE -ne 0) { throw 'Compilation failed' }
    Write-Host 'Built build/philosophers.exe'
} finally { Pop-Location }
