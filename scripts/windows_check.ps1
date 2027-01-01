# CENCOM Windows verification wrapper for PowerShell 5.1 and 7+.
param(
    [string]$Ref = "",
    [string]$RepoRoot = "",
    [string]$BloodBin = "",
    [string[]]$Pkg = @(),
    [switch]$AllPkgs,
    [switch]$Unit,
    [switch]$Json
)

Set-StrictMode -Version 5.1

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $RepoRoot = Split-Path -Parent $PSScriptRoot
}

function Find-PythonLauncher {
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($null -ne $python) {
        return @{ Exe = $python.Source; Prefix = @() }
    }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($null -ne $py) {
        return @{ Exe = $py.Source; Prefix = @("-3") }
    }
    return $null
}

function Resolve-BloodBin {
    param([string]$Explicit)
    if (-not [string]::IsNullOrWhiteSpace($Explicit)) {
        if (Test-Path -LiteralPath $Explicit) {
            return (Resolve-Path -LiteralPath $Explicit).Path
        }
        return $null
    }
    if (-not [string]::IsNullOrWhiteSpace($env:BLOOD_BIN)) {
        if (Test-Path -LiteralPath $env:BLOOD_BIN) {
            return (Resolve-Path -LiteralPath $env:BLOOD_BIN).Path
        }
    }
    $cmd = Get-Command blood -ErrorAction SilentlyContinue
    if ($null -ne $cmd -and -not [string]::IsNullOrWhiteSpace($cmd.Source)) {
        return $cmd.Source
    }
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $candidate = Join-Path $env:LOCALAPPDATA "Programs\Blood\bin\blood.exe"
        if (Test-Path -LiteralPath $candidate) {
            return $candidate
        }
    }
    return $null
}

function Invoke-WindowsCheck {
    param(
        [string]$Root,
        [string]$Bin
    )
    $launcher = Find-PythonLauncher
    if ($null -eq $launcher) {
        $resolved = Resolve-BloodBin -Explicit $Bin
        if ([string]::IsNullOrWhiteSpace($resolved)) {
            Write-Error "python and blood were not found"
            $script:CheckCode = 2
            return
        }
        $pkg = Join-Path $Root "blood-mkclean"
        Push-Location $pkg
        try {
            & $resolved test
            $code = $LASTEXITCODE
        } finally {
            Pop-Location
        }
        if ($code -eq 0) {
            Write-Output "WINDOWS_CHECK: PASS"
            $script:CheckCode = 0
            return
        }
        Write-Output "WINDOWS_CHECK: FAIL"
        $script:CheckCode = 1
        return
    }
    $argList = New-Object System.Collections.Generic.List[string]
    foreach ($prefix in $launcher.Prefix) {
        $argList.Add($prefix)
    }
    $argList.Add((Join-Path $Root "scripts\windows_check.py"))
    $argList.Add("--repo")
    $argList.Add($Root)
    if (-not [string]::IsNullOrWhiteSpace($Bin)) {
        $argList.Add("--blood-bin")
        $argList.Add($Bin)
    }
    if ($null -ne $Pkg) {
        foreach ($name in $Pkg) {
            if (-not [string]::IsNullOrWhiteSpace($name)) {
                $argList.Add("--pkg")
                $argList.Add($name)
            }
        }
    }
    if ($AllPkgs.IsPresent) {
        $argList.Add("--all-pkgs")
    }
    if ($Unit.IsPresent) {
        $argList.Add("--unit")
    }
    if ($Json.IsPresent) {
        $argList.Add("--json")
    }
    & $launcher.Exe @($argList.ToArray())
    if ($null -eq $LASTEXITCODE) {
        $script:CheckCode = 1
        return
    }
    $script:CheckCode = $LASTEXITCODE
}

$script:CheckCode = 0
if (-not [string]::IsNullOrWhiteSpace($Ref)) {
    try {
        & git -C $RepoRoot fetch -q origin
        if ($LASTEXITCODE -ne 0) {
            $script:CheckCode = $LASTEXITCODE
        } else {
            & git -C $RepoRoot checkout -q --detach $Ref
            if ($LASTEXITCODE -ne 0) {
                $script:CheckCode = $LASTEXITCODE
            } else {
                Invoke-WindowsCheck -Root $RepoRoot -Bin $BloodBin
            }
        }
    } finally {
        & git -C $RepoRoot checkout -q --detach origin/main
        if ($script:CheckCode -eq 0 -and $LASTEXITCODE -ne 0) {
            $script:CheckCode = $LASTEXITCODE
        }
    }
    exit $script:CheckCode
}

Invoke-WindowsCheck -Root $RepoRoot -Bin $BloodBin
exit $script:CheckCode
