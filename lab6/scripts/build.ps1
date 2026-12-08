$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    New-Item -ItemType Directory -Force build | Out-Null
    $sources = @(Get-ChildItem -LiteralPath src -Filter '*.cpp' | ForEach-Object { 'src/' + $_.Name })
    g++ -std=c++17 -O2 -Wall -Wextra -Wpedantic -Werror -municode @sources -ladvapi32 -o build/lab06.exe
    if ($LASTEXITCODE -ne 0) { throw "g++ exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
