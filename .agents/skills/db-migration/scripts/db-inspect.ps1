param(
    [string]$Query = "",
    [string]$User = "app",
    [string]$Database = "sales"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..\..")).Path

if ([string]::IsNullOrWhiteSpace($Query)) {
    $sql = @'
SET default_transaction_read_only = on;
\dt
SELECT 'products' AS table_name, COUNT(*) AS rows FROM products
UNION ALL SELECT 'faqs', COUNT(*) FROM faqs
UNION ALL SELECT 'kb_edges', COUNT(*) FROM kb_edges
UNION ALL SELECT 'customers', COUNT(*) FROM customers
UNION ALL SELECT 'chat_sessions', COUNT(*) FROM chat_sessions
UNION ALL SELECT 'chat_messages', COUNT(*) FROM chat_messages
UNION ALL SELECT 'orders', COUNT(*) FROM orders
UNION ALL SELECT 'payment_receipts', COUNT(*) FROM payment_receipts
UNION ALL SELECT 'tickets', COUNT(*) FROM tickets;
'@
} else {
    $sql = "SET default_transaction_read_only = on;`n$Query"
}

Push-Location $repoRoot
try {
    $sql | docker compose exec -T db psql -U $User -d $Database -v ON_ERROR_STOP=1
    if ($LASTEXITCODE -ne 0) {
        Write-Error "psql exited with code $LASTEXITCODE (is Docker db running?)"
        exit $LASTEXITCODE
    }
} finally {
    Pop-Location
}
