[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    python -m factory doctor
    $result = $LASTEXITCODE
}
finally {
    Pop-Location
}
exit $result
