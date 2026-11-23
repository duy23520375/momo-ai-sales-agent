param(
    [switch]$SkipBe,
    [switch]$SkipFe
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..\..")).Path

function Invoke-Checked {
    param(
        [string]$Label,
        [scriptblock]$Action
    )
    Write-Host "==> $Label"
    & $Action
    if ($LASTEXITCODE -ne 0) {
        Write-Error "$Label failed with exit code $LASTEXITCODE"
        exit $LASTEXITCODE
    }
}

Push-Location $repoRoot
try {
    Write-Host "==> Checking staged files for forbidden .env files"
    $staged = git diff --cached --name-only
    if ($LASTEXITCODE -ne 0) {
        Write-Error "git diff --cached failed"
        exit $LASTEXITCODE
    }
    $forbidden = $staged | Where-Object { $_ -match '(^|/)(\.env|\.env\.local)$' }
    if ($forbidden) {
        Write-Error "Forbidden env file(s) staged: $($forbidden -join ', ')"
        exit 1
    }

    if (-not $SkipBe) {
        Push-Location (Join-Path $repoRoot "be")
        try {
            Invoke-Checked "be: uv run ruff check ." { uv run ruff check . }
            Invoke-Checked "be: uv run pytest -q" { uv run pytest -q }
        } finally {
            Pop-Location
        }
    }

    if (-not $SkipFe) {
        Push-Location (Join-Path $repoRoot "fe")
        try {
            Invoke-Checked "fe: pnpm exec next typegen" { pnpm exec next typegen }
            Invoke-Checked "fe: pnpm lint" { pnpm lint }
            Invoke-Checked "fe: pnpm exec tsc --noEmit" { pnpm exec tsc --noEmit }
            Invoke-Checked "fe: pnpm build" { pnpm build }
        } finally {
            Pop-Location
        }
    }
} finally {
    Pop-Location
}

Write-Host "ALL LOCAL CI CHECKS PASSED"
exit 0
