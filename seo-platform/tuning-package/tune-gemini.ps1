# Fine-tune Gemini on the exported approved examples (Windows version).
#
# Run from the platform folder (seo-platform), in PowerShell:
#   .\tune-gemini.ps1
#
# The key is read from backend\.env (AI_API_KEY), never typed in chat and
# never printed. The script creates a tuned model from gemini-3.6-flash
# and prints the tuned model name; put that name in backend\.env as
# AI_API_MODEL and restart the API. Same call as scripts/fine-tune-gemini.sh.
# First run: check the printed response. If it shows an error, send the
# error text back instead of retrying.
$ErrorActionPreference = 'Stop'

$envLine = Get-Content backend\.env -ErrorAction Stop | Where-Object { $_ -match '^AI_API_KEY=' } | Select-Object -First 1
if (-not $envLine) { Write-Error 'AI_API_KEY not found in backend\.env'; exit 1 }
$key = ($envLine -split '=', 2)[1].Trim()
if (-not $key) { Write-Error 'AI_API_KEY is empty in backend\.env'; exit 1 }

$dataFile = 'storage\app\ai\tuning-data.jsonl'
if (-not (Test-Path $dataFile)) { Write-Error "File not found: $dataFile. Copy tuning-dataset-2026-12-03.jsonl there first."; exit 1 }
$examples = Get-Content $dataFile | Where-Object { $_.Trim() } | Select-Object -First 200 | ForEach-Object { $_ | ConvertFrom-Json }
Write-Host "Tuning on $($examples.Count) approved examples from $dataFile ..."

$body = @{
  displayName = 'paperform-chat-tuned'
  baseModel   = 'models/gemini-3.6-flash'
  tuningTask  = @{
    hyperparameters = @{ epochCount = 3; learningRateMultiplier = 1.0 }
    trainingData    = @{ examples = $examples }
  }
} | ConvertTo-Json -Depth 10

$resp = Invoke-RestMethod -Uri "https://generativelanguage.googleapis.com/v1beta/tunedModels?key=$key" -Method Post -ContentType 'application/json' -Body $body
$resp | ConvertTo-Json -Depth 5
Write-Host ''
Write-Host 'If a tunedModels/... name printed above, set it in backend\.env:'
Write-Host '  AI_API_MODEL=<that name>'
Write-Host 'then: docker compose -f docker-compose.full-platform.yml restart paperform-api'
