param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^(https://github\.com/[^/\s]+/ViceCam\.git|git@github\.com:[^/\s]+/ViceCam\.git)$')]
    [string]$RepositoryUrl
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

function Invoke-CheckedGit {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$GitArgs)
    & git @GitArgs
    if ($LASTEXITCODE -ne 0) { throw "GIT_COMMAND_FAILED: git $($GitArgs -join ' ')" }
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw 'GIT_NOT_INSTALLED: instala Git for Windows y vuelve a ejecutar.'
}
if (Test-Path -LiteralPath (Join-Path $Root '.git')) {
    throw 'GIT_DIRECTORY_ALREADY_EXISTS: no se reutiliza ni sobrescribe un historial Git existente.'
}
$GitName = (& git config user.name 2>$null)
$GitEmail = (& git config user.email 2>$null)
if ([string]::IsNullOrWhiteSpace(($GitName -join '').Trim()) -or [string]::IsNullOrWhiteSpace(($GitEmail -join '').Trim())) {
    throw 'GIT_IDENTITY_NOT_CONFIGURED: configura git config --global user.name y user.email antes de continuar.'
}

$Python = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 --version *> $null
    if ($LASTEXITCODE -eq 0) { $Python = 'py' }
}
if (-not $Python -and (Get-Command python -ErrorAction SilentlyContinue)) {
    & python --version *> $null
    if ($LASTEXITCODE -eq 0) { $Python = 'python' }
}
if (-not $Python) {
    throw 'PYTHON3_NOT_FOUND: instala Python 3 y el Python Launcher (py) para ejecutar las comprobaciones.'
}

Write-Host 'Ejecutando pruebas offline...'
if ($Python -eq 'py') { & py -3 -m unittest discover -s tests -v } else { & python -m unittest discover -s tests -v }
if ($LASTEXITCODE -ne 0) { throw 'UNIT_TESTS_FAILED' }
if ($Python -eq 'py') { & py -3 -m compileall -q server mobile ssh install tests tools } else { & python -m compileall -q server mobile ssh install tests tools }
if ($LASTEXITCODE -ne 0) { throw 'PYTHON_COMPILE_FAILED' }
if ($Python -eq 'py') { & py -3 tools/verify_manifest.py } else { & python tools/verify_manifest.py }
if ($LASTEXITCODE -ne 0) { throw 'SHA256_MANIFEST_FAILED' }

Write-Host 'Inicializando Git...'
Invoke-CheckedGit init
Invoke-CheckedGit branch -M main
Invoke-CheckedGit add --all
Invoke-CheckedGit diff --cached --check

$Staged = @(& git diff --cached --name-only)
if ($LASTEXITCODE -ne 0) { throw 'GIT_STAGED_FILE_LIST_FAILED' }
$Forbidden = @($Staged | Where-Object { $_ -match '(^|/)(site\.json|auth\.json|\.env|id_ed25519|known_hosts)(\.|$)|(^|/)secrets/' })
if ($Forbidden.Count -gt 0) {
    throw ('POTENTIAL_PRIVATE_FILES_STAGED: ' + ($Forbidden -join ', '))
}
if ($Staged.Count -eq 0) { throw 'EMPTY_REPOSITORY' }

Invoke-CheckedGit commit -m 'Initial private validation candidate 0.1.0-alpha.1'
Invoke-CheckedGit remote add origin $RepositoryUrl
Invoke-CheckedGit push -u origin main

Write-Host ''
Write-Host 'PRIVATE_REPOSITORY_PUSH_COMPLETED' -ForegroundColor Green
Write-Host 'Comprueba en GitHub que el repositorio continúa siendo Private.'
Write-Host 'Este script no cambia la visibilidad ni crea releases.'
