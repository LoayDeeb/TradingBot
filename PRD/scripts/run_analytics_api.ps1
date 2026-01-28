param(
    [int]$Port = 8001,
    [string]$Host = "127.0.0.1"
)

$ErrorActionPreference = "Stop"

Write-Host "Starting analytics API on http://$Host`:$Port"
python -m uvicorn analytics_api:app --host $Host --port $Port --reload
