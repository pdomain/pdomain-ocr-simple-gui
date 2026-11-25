$ErrorActionPreference = 'Stop'
$Repository = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$Scratch = Join-Path ([IO.Path]::GetTempPath()) ('pdomain-dependency-status-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Scratch | Out-Null
New-Item -ItemType File -Path (Join-Path $Scratch '.nobackup') | Out-Null
$PreviousEnvironment = @{}
foreach ($Name in @('UV_TOOL_DIR', 'HF_HUB_CACHE', 'PD_OCR_SIMPLE_GUI_CONFIG_ROOT', 'PD_OCR_SIMPLE_GUI_DATA_ROOT', 'SystemRoot')) {
    $PreviousEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name)
}
try {
    if (-not $env:SystemRoot) {
        $env:SystemRoot = Join-Path $Scratch 'Windows'
        New-Item -ItemType Directory -Path (Join-Path $env:SystemRoot 'System32') -Force | Out-Null
    }
    $env:UV_TOOL_DIR = Join-Path $Scratch 'tools'
    $env:HF_HUB_CACHE = Join-Path $Scratch 'hub'
    Remove-Item Env:PD_OCR_SIMPLE_GUI_CONFIG_ROOT, Env:PD_OCR_SIMPLE_GUI_DATA_ROOT -ErrorAction SilentlyContinue
    $env:UV_TOOL_DIR, $env:HF_HUB_CACHE | ForEach-Object { New-Item -ItemType Directory -Path $_ | Out-Null }
    Copy-Item -LiteralPath (Join-Path $Repository 'install.ps1') -Destination $Scratch
    foreach ($Name in @('install-desktop.ps1', 'runtime-registration.ps1')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $Name) -Destination $Scratch
    }

    $Functions = Get-Content -LiteralPath (Join-Path $Scratch 'install-desktop.ps1') -Raw
    $Ast = [System.Management.Automation.Language.Parser]::ParseInput($Functions, [ref]$null, [ref]$null)
    $Origin = $Ast.Find({ param($Node) $Node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $Node.Name -eq 'Get-DependencyOrigin' }, $true)
    . ([scriptblock]::Create($Origin.Extent.Text))
    if ((Get-DependencyOrigin -Identity 'A' -Installed) -ne 'installed') { throw 'New installation was not recorded.' }
    if ((Get-DependencyOrigin -Identity 'A' -Existed -Installed) -ne 'preexisting') { throw 'An upgrade was recorded as new.' }
    if ((Get-DependencyOrigin -Identity 'A' -PreviousIdentity 'A' -PreviousOrigin installed -Existed) -ne 'installed') { throw 'Reinstall lost ownership.' }
    if ((Get-DependencyOrigin -Identity 'B' -PreviousIdentity 'A' -PreviousOrigin installed -Existed) -ne 'preexisting') { throw 'Replacement inherited ownership.' }
    if ((Get-DependencyOrigin -Identity 'B') -ne 'unknown') { throw 'Unobserved changes were attributed to setup.' }

    $ModelRepo = Join-Path $env:HF_HUB_CACHE 'models--pdomain--pdomain-ocr-models'
    $MainHash = 'a' * 40
    $Snapshot = Join-Path $ModelRepo "snapshots/$MainHash"
    New-Item -ItemType Directory -Path (Join-Path $ModelRepo 'refs'), (Join-Path $Snapshot 'detection'), (Join-Path $Snapshot 'recognition') -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $ModelRepo 'refs/main') -Value $MainHash
    $First = Join-Path $Snapshot 'detection/pdomain-all-detection-model-finetuned.pt'
    $Second = Join-Path $Snapshot 'recognition/pdomain-all-recognition-model-finetuned.pt'
    New-Item -ItemType File -Path $First | Out-Null

    $Probe = Join-Path $Scratch 'install-desktop.ps1'
    $Missing = & $Probe -DependencyStatus | ConvertFrom-Json
    if ($Missing.models -ne 'missing') { throw "Incomplete model cache reported as $($Missing.models)." }
    New-Item -ItemType File -Path $Second | Out-Null
    $LayoutMissing = & $Probe -DependencyStatus | ConvertFrom-Json
    if ($LayoutMissing.models -ne 'missing') { throw 'Missing layout weights were reported as present.' }
    $Layout = Join-Path $env:HF_HUB_CACHE 'models--CT2534--PP-DocLayout_plus-L/snapshots/32d3ea36944213ce46f157e9255852620e30eeca'
    New-Item -ItemType Directory -Path $Layout -Force | Out-Null
    foreach ($File in @('config.json', 'preprocessor_config.json', 'model.safetensors')) {
        New-Item -ItemType File -Path (Join-Path $Layout $File) | Out-Null
    }
    $Present = & $Probe -DependencyStatus | ConvertFrom-Json
    if ($Present.models -ne 'present') { throw "Complete model cache reported as $($Present.models)." }
    if ($Present.uv -notin @('present', 'required') -or
        $Present.python -notin @('present', 'required', 'unknown') -or
        $Present.vc_runtime -notin @('present', 'required', 'update', 'runtime-restart-required')) {
        throw 'Dependency probe did not return the supported status values.'
    }
    if (@(Get-ChildItem -LiteralPath $env:UV_TOOL_DIR -Force).Count -ne 0) {
        throw 'Dependency probe changed the uv tools directory.'
    }
    $env:PD_OCR_SIMPLE_GUI_CONFIG_ROOT = Join-Path $Scratch 'preferences'
    New-Item -ItemType Directory -Path $env:PD_OCR_SIMPLE_GUI_CONFIG_ROOT | Out-Null
    $Preferences = Join-Path $env:PD_OCR_SIMPLE_GUI_CONFIG_ROOT 'preferences.json'
    if ((& $Probe -DependencyStatus | ConvertFrom-Json).auto_check_updates -ne 'enabled' -or
        (Test-Path -LiteralPath $Preferences)) {
        throw 'The probe must report enabled by default without creating preferences.'
    }
    Set-Content -LiteralPath $Preferences -Value '{"app":{"auto_check_updates":false}}'
    if ((& $Probe -DependencyStatus | ConvertFrom-Json).auto_check_updates -ne 'disabled') {
        throw 'The probe must preserve the saved opt-out when reinstalling.'
    }

    . (Join-Path $PSScriptRoot 'runtime-registration.ps1')
    $script:RuntimePresent = $false
    $script:RuntimeAdequate = $false
    $script:RuntimeLaunches = 0
    $script:RuntimeResult = 'installed'
    $script:SavedState = $null
    function Get-DesktopRuntimeBootId { return 'current-boot' }
    function Get-DesktopRuntimePresence { return $script:RuntimePresent }
    function Get-VcRuntimeStatus { param($Minimum) return @{ Adequate = $script:RuntimeAdequate } }
    function Get-DesktopRuntimePackage { if ($script:RuntimeAdequate) { @{ PackageId = 'exact-package' } } }
    function Get-DesktopRuntimeFingerprint { param($Package) return $Package.PackageId }
    function Save-DesktopRuntimeState { param($State) $script:SavedState = $State }
    function Install-VcRuntime {
        param($WorkDir, [switch]$ReportExisting)
        if (-not $ReportExisting) { throw 'Native setup must distinguish existing packages.' }
        $script:RuntimeLaunches++
        $script:RuntimeAdequate = $script:RuntimeResult -eq 'installed'
        return $script:RuntimeResult
    }
    if ((Initialize-DesktopRuntime -Directory $Scratch -Minimum '14.42' -State @{ RestartBoot = 'current-boot' }) -ne 3010 -or
        $script:RuntimeLaunches -ne 0) { throw 'Setup bypassed a pending restart.' }
    if ((Initialize-DesktopRuntime -Directory $Scratch -Minimum '14.42' -State @{}) -ne 0 -or
        $script:SavedState.Created -ne 'exact-package') { throw 'Fresh signed installation did not record its identity.' }
    $script:RuntimePresent = $true
    $script:RuntimeAdequate = $false
    if ((Initialize-DesktopRuntime -Directory $Scratch -Minimum '14.42' -State @{}) -ne 0 -or
        $script:SavedState.Created) { throw 'An existing runtime upgrade must never claim creation.' }
    $script:RuntimeAdequate = $false
    $script:RuntimeResult = 'cancelled'
    if ((Initialize-DesktopRuntime -Directory $Scratch -Minimum '14.42' -State @{}) -ne 1602) {
        throw 'Setup must preserve cancellation before installing OCR.'
    }
} finally {
    foreach ($Name in $PreviousEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($Name, $PreviousEnvironment[$Name])
    }
    Remove-Item -LiteralPath $Scratch -Recurse -Force
}
Write-Output 'Windows dependency status and ownership tests passed.'
