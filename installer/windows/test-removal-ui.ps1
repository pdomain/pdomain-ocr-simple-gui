param([Parameter(Mandatory = $true)][string]$Installer)
$ErrorActionPreference = 'Stop'
$Assembly = [Reflection.Assembly]::LoadFile((Resolve-Path -LiteralPath $Installer).ProviderPath)
$Flags = [Reflection.BindingFlags]'Instance, NonPublic'
$Type = $Assembly.GetType('SetupForm', $true)
$Form = [Activator]::CreateInstance($Type, $Flags, $null, [object[]]@($true), $null)

function Get-Control([string]$Name) {
    $Type.GetField($Name, $Flags).GetValue($Form)
}

function Assert-Summary([string]$Text) {
    if ((Get-Control status).Text -notlike "*$Text*") {
        throw "The uninstall summary did not include: $Text"
    }
}

try {
    $Probe = $Type.GetMethod('FinishSuiteProbe', $Flags)
    $Token = 'a' * 64
    $Status = @(
        'last-app', 'tool-install', 'vc-runtime-eligible 14.52.37029.0',
        'uv-removal-eligible', 'uv-python-removal-eligible', 'uv-cache-removal-eligible',
        "model-cleanup $Token 2"
    ) -join "`r`n"
    $null = $Probe.Invoke($Form, [object[]]@('last-app', $Status))
    Assert-Summary 'tracks installed pdomain apps and stores their shared interface preferences'

    $Prune = Get-Control removeCache
    $Cache = Get-Control removeUvCache
    $Uv = Get-Control removeUv
    $Python = Get-Control removePython
    $Prune.Checked = $true
    if ($Cache.Enabled) { throw 'Pruning must disable full cache clearing.' }
    Assert-Summary 'unused packages in the uv cache'
    $Prune.Checked = $false
    $Cache.Checked = $true
    if ($Prune.Enabled) { throw 'Full cache clearing must disable pruning.' }
    Assert-Summary 'the full uv package cache'
    $Cache.Checked = $false

    $Prune.Checked = $true
    $Uv.Checked = $true
    if ($Prune.Checked -or $Prune.Enabled -or -not $Python.Checked -or $Python.Enabled -or
        -not $Cache.Checked -or $Cache.Enabled) {
        throw 'Removing uv must select and lock its available Python and cache cleanup.'
    }
    Assert-Summary 'uv, all uv-managed Python versions, the full uv package cache'
    $Uv.Checked = $false
    if ($Python.Checked -or $Cache.Checked -or -not $Python.Enabled -or -not $Cache.Enabled -or -not $Prune.Enabled) {
        throw 'Clearing Remove uv must restore the independent cleanup choices.'
    }

    $Choices = [ordered]@{
        removeData = 'its projects, uploads, outputs, and settings'
        removeModels = 'eligible OCR model files'
        removeVcRuntime = 'the Visual C++ runtime'
        removePython = 'all uv-managed Python versions'
    }
    foreach ($Choice in $Choices.GetEnumerator()) {
        $Control = Get-Control $Choice.Key
        $Control.Checked = $true
        Assert-Summary $Choice.Value
        $Control.Checked = $false
    }
    (Get-Control removeSuite).Checked = $false
    if ((Get-Control status).Text -like '*Will remove*the pdomain app registry*') {
        throw 'The unchecked registry must disappear from the removal list.'
    }
    $Partial = @('tool-install', 'uv-removal-eligible', 'uv-cache-removal-eligible',
        'model-cleanup invalid 1') -join [Environment]::NewLine
    $null = $Probe.Invoke($Form, [object[]]@('suite-stays', $Partial))
    $Uv.Checked = $true
    if ($Python.Checked -or $Python.Enabled -or -not $Cache.Checked -or (Get-Control removeModels).Enabled) {
        throw 'Only verified options may be selected, including with partial uv eligibility.'
    }
} finally {
    $Form.Dispose()
}
Write-Output 'Windows uninstall choice and live summary contracts passed.'
