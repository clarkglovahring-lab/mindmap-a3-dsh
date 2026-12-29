param(
    [string]$TargetRoot = (Join-Path $HOME '.dsh\skills'),
    [switch]$Force
)
# Install the exam-mindmap-a3 skill into the DeepSeek Harness user skill folder.

$ErrorActionPreference = 'Stop'
$src = Join-Path $PSScriptRoot 'skill\exam-mindmap-a3'
$dst = Join-Path $TargetRoot 'exam-mindmap-a3'

if (-not (Test-Path -LiteralPath $src)) {
    Write-Error "Skill source not found: $src"
    exit 1
}

if (Test-Path -LiteralPath $dst) {
    if (-not $Force) {
        Write-Error "Target already exists: $dst`nRe-run with -Force to overwrite (backup it first if you modified it)."
        exit 1
    }
    Remove-Item -LiteralPath $dst -Recurse -Force
}

New-Item -ItemType Directory -Force -Path $TargetRoot | Out-Null
Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
Write-Host "Installed: $dst"
Write-Host "Restart / refresh your DSH session, then mention '思维导图' or 'exam-mindmap-a3'."
