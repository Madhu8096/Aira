# Phase 6 — Safe Live Candidate Test Mode Launcher (does NOT replace hey_aira.onnx)
$ErrorActionPreference = "Stop"

$RootDir = (Resolve-Path "$PSScriptRoot\..\..").Path
$CandidatePath = Join-Path $RootDir "backend\app\resources\models\experimental\hey_aira_candidate.onnx"

if (-not (Test-Path $CandidatePath)) {
    Write-Error "Candidate model not found at $CandidatePath. Run Phase 4 trainer first."
}

$env:AIRA_EXPERIMENTAL_WAKE_WORD_MODEL = $CandidatePath
Write-Host "[Phase 6 Live Test] AIRA_EXPERIMENTAL_WAKE_WORD_MODEL=$CandidatePath"
Write-Host "[Phase 6 Live Test] Production hey_aira.onnx remains untouched."

Push-Location (Join-Path $RootDir "frontend")
try {
    npx tauri dev
} finally {
    Pop-Location
}
