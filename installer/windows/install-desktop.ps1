param(
    [string]$BootstrapperPath,
    [switch]$DependencyStatus,
    [switch]$PrepareVcRuntime,
    [switch]$SkipModels,
    [ValidateSet('enabled', 'disabled')][string]$AutomaticUpdateChecks
)
$ErrorActionPreference = 'Stop'

function Get-DesktopUpdateCheckPreference {
    $ConfigRoot = $env:PD_OCR_SIMPLE_GUI_CONFIG_ROOT
    if ($ConfigRoot -match '^~[\\/]') {
        $ConfigRoot = Join-Path ([Environment]::GetFolderPath('UserProfile')) $ConfigRoot.Substring(2)
    }
    if (-not $ConfigRoot -and $env:LOCALAPPDATA) {
        $ConfigRoot = Join-Path $env:LOCALAPPDATA 'pdomain-ocr-simple-gui'
    }
    if ($ConfigRoot) {
        $Preferences = Join-Path $ConfigRoot 'preferences.json'
        if (Test-Path -LiteralPath $Preferences -PathType Leaf) {
            try {
                $Value = (Get-Content -LiteralPath $Preferences -Raw | ConvertFrom-Json).app.auto_check_updates
                if ($Value -is [bool] -and -not $Value) { return 'disabled' }
            } catch {
                return 'unknown'
            }
        }
    }
    return 'enabled'
}

function Set-DesktopUpdateCheckPreference {
    param([Parameter(Mandatory = $true)][string]$ToolDir, [bool]$Enabled)
    $Python = Join-Path $ToolDir 'Scripts/python.exe'
    $Code = @'
import sys
from pdomain_ops.suite.prefs import LocalFilePrefs
from pdomain_ocr_simple_gui.app_preferences import AppPreferencesStore
from pdomain_ocr_simple_gui.constants import APP_ID
from pdomain_ocr_simple_gui.locations import get_locations

legacy = LocalFilePrefs().read().apps.get(APP_ID, {})
store = AppPreferencesStore(get_locations().preferences_path)
store.patch_app({"auto_check_updates": sys.argv[1] == "enabled"}, legacy_payload=legacy)
'@
    $Encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Code))
    $Value = if ($Enabled) { 'enabled' } else { 'disabled' }
    & $Python -c "import base64;exec(base64.b64decode('$Encoded'))" $Value
    if ($LASTEXITCODE -ne 0) { throw 'Could not save the automatic update check preference.' }
}

function Get-DesktopToolDirectory {
    if (-not (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue)) { return $null }
    $ErrorActionPreference = 'Continue'
    $ToolRoot = (& uv tool dir 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -eq 0 -and $ToolRoot) { return (Join-Path $ToolRoot 'pdomain-ocr-simple-gui') }
    return $null
}

function Get-DesktopRuntimeIdentity {
    $SystemDir = Join-Path $env:SystemRoot $(if ([Environment]::Is64BitProcess) { 'System32' } else { 'Sysnative' })
    $Parts = @(foreach ($Name in @('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')) {
        $File = Get-Item -LiteralPath (Join-Path $SystemDir $Name) -ErrorAction SilentlyContinue
        if ($File) { "$Name=$($File.VersionInfo.FileVersion)" }
    })
    return ($Parts -join ';')
}

function Get-DesktopRuntimePresence {
    $Versions = Get-VcRuntimeFileVersions
    if (@($Versions.Values | Where-Object { $_ }).Count -gt 0) { return $true }
    foreach ($Key in @(
        'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64'
    )) {
        if ((Get-ItemProperty -LiteralPath $Key -ErrorAction SilentlyContinue).Installed -eq 1) { return $true }
    }
    return $false
}

function Get-DesktopPythonStatus {
    param([string]$Request)
    $Found = Find-InstallPython -Request $Request
    if ($Found.State -ne 'unknown' -or $Request -notmatch '^\d+\.\d+$') { return $Found.State }
    $Launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
    if (-not $Launcher) { return 'unknown' }
    $ErrorActionPreference = 'Continue'
    $Installed = @(& $Launcher.Source -0p 2>&1)
    if ($LASTEXITCODE -eq 0) {
        $Tag = [regex]::Escape($Request)
        foreach ($Line in $Installed) {
            if ("$Line" -match "^\s*-(?:V:(?:PythonCore/)?)?${Tag}(?:-64)?\s+\*?\s*(.+\.exe)\s*$" -and
                (Test-Path -LiteralPath $Matches[1] -PathType Leaf)) { return 'present' }
        }
    }
    return 'unknown'
}

function Get-DesktopUvCachePath {
    if (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue) {
        $ErrorActionPreference = 'Continue'
        $Path = (& uv cache dir 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $Path -and [IO.Path]::IsPathRooted($Path)) { return $Path }
        return $null
    }
    if ($env:UV_CACHE_DIR) {
        if ([IO.Path]::IsPathRooted($env:UV_CACHE_DIR)) { return $env:UV_CACHE_DIR }
        return $null
    }
    return (Join-Path $env:LOCALAPPDATA 'uv/cache')
}

function Get-DefaultDesktopModelStatus {
    if ($env:PD_OCR_SIMPLE_GUI_CONFIG_ROOT -or $env:PD_OCR_SIMPLE_GUI_DATA_ROOT) { return 'unknown' }
    $Hub = $env:HF_HUB_CACHE
    if (-not $Hub) { $Hub = $env:HUGGINGFACE_HUB_CACHE }
    if (-not $Hub -and $env:HF_HOME) { $Hub = Join-Path $env:HF_HOME 'hub' }
    if (-not $Hub) {
        if ($env:LOCALAPPDATA -and (Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA 'pdomain-ocr-simple-gui/preferences.json') -PathType Leaf)) {
            return 'unknown'
        }
        $Cache = if ($env:XDG_CACHE_HOME) { $env:XDG_CACHE_HOME } else { Join-Path $env:USERPROFILE '.cache' }
        $Hub = Join-Path $Cache 'huggingface/hub'
    }
    if ($Hub -match '[~%$]') { return 'unknown' }
    $Repo = Join-Path $Hub 'models--pdomain--pdomain-ocr-models'
    $Main = Get-Content -LiteralPath (Join-Path $Repo 'refs/main') -Raw -ErrorAction SilentlyContinue
    if (-not $Main -or $Main.Trim() -notmatch '^[0-9a-f]{40}$') { return 'missing' }
    $Snapshot = Join-Path (Join-Path $Repo 'snapshots') $Main.Trim()
    foreach ($Model in @('detection/pdomain-all-detection-model-finetuned.pt', 'recognition/pdomain-all-recognition-model-finetuned.pt')) {
        if (-not (Test-Path -LiteralPath (Join-Path $Snapshot $Model) -PathType Leaf)) { return 'missing' }
    }
    $Layout = Join-Path $Hub 'models--CT2534--PP-DocLayout_plus-L/snapshots/32d3ea36944213ce46f157e9255852620e30eeca'
    foreach ($Model in @('config.json', 'preprocessor_config.json', 'model.safetensors')) {
        if (-not (Test-Path -LiteralPath (Join-Path $Layout $Model) -PathType Leaf)) { return 'missing' }
    }
    return 'present'
}

function Invoke-DesktopModelOperation {
    param([Parameter(Mandatory = $true)][string]$ToolDir, [switch]$Download)
    $Python = Join-Path $ToolDir 'Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { return $null }
    $Code = @'
import json
import sys
from threading import Event

from pdomain_ocr_simple_gui.cache_configuration import apply_saved_model_cache_location

apply_saved_model_cache_location()
from pdomain_ocr_simple_gui.routes.model_cache import get_model_cache_status

before = get_model_cache_status(include_layout=True)
if sys.argv[1] == 'download' and not before.cached:
    from pdomain_ocr_simple_gui.model_download import ensure_model_download, snapshot

    finished = Event()
    ensure_model_download(finished.set, source='installer', include_layout=True)
    last = ''
    while not finished.wait(0.25):
        message = snapshot().progress_message or ''
        if message != last:
            print(message, file=sys.stderr, flush=True)
            last = message
    result = snapshot()
    if result.state != 'succeeded':
        raise SystemExit(result.error or 'OCR model download failed.')
after = get_model_cache_status(include_layout=True)
print(json.dumps({
    'before': sum(file.cached for file in before.files),
    'cached': after.cached,
    'identity': [file.path for file in after.files] if after.cached else None,
}))
'@
    $Encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Code))
    $Mode = if ($Download) { 'download' } else { 'probe' }
    $ErrorActionPreference = 'Continue'
    $Output = (& $Python -c "import base64;exec(base64.b64decode('$Encoded'))" $Mode | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $Output) { return $null }
    try { return ($Output | ConvertFrom-Json -ErrorAction Stop) } catch { return $null }
}

function Get-DependencyOrigin {
    param([string]$PreviousOrigin, [string]$PreviousIdentity, [string]$Identity, [switch]$Installed, [switch]$Existed)
    if (-not $Identity) { return 'unknown' }
    if ($PreviousIdentity -ceq $Identity -and $PreviousOrigin -in @('installed', 'preexisting')) { return $PreviousOrigin }
    if ($Existed) { return 'preexisting' }
    if ($Installed) { return 'installed' }
    return 'unknown'
}

function Get-DesktopBasePython {
    param([Parameter(Mandatory = $true)][string]$ToolDir)
    $Config = Get-Content -LiteralPath (Join-Path $ToolDir 'pyvenv.cfg') -Encoding UTF8 -ErrorAction SilentlyContinue
    foreach ($Line in $Config) {
        if ($Line -match '^home\s*=\s*(.+)$') {
            $HomePath = $Matches[1].Trim()
            if ([IO.Path]::IsPathRooted($HomePath)) { return (Join-Path $HomePath 'python.exe') }
        }
    }
    return $null
}

$InstallScript = Join-Path $PSScriptRoot 'install.ps1'
. $InstallScript -DependencyFunctionsOnly
. (Join-Path $PSScriptRoot 'runtime-registration.ps1')
$PythonRequest = Get-InstallPythonRequest
$ExistingToolDir = Get-DesktopToolDirectory
$RuntimeWasPresent = Get-DesktopRuntimePresence
$RuntimeState = Get-DesktopRuntimeState
$RuntimeMinimum = Get-DesktopRuntimeMinimum -State $RuntimeState -ToolDir $ExistingToolDir
if ($PrepareVcRuntime) {
    Write-Host 'PD_OCR_SETUP_STEP: Visual C++ runtime'
    exit (Initialize-DesktopRuntime -Directory $PSScriptRoot -Minimum $RuntimeMinimum -State $RuntimeState)
}
if ($DependencyStatus) {
    $Uv = if (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue) { 'present' } else { 'required' }
    $Runtime = if (-not $RuntimeWasPresent) { 'required' } else { 'present' }
    if (Test-DesktopRuntimeRestartPending $RuntimeState) { $Runtime = 'runtime-restart-required' }
    elseif ($RuntimeWasPresent -and -not (Get-VcRuntimeStatus -Minimum $RuntimeMinimum).Adequate) { $Runtime = 'update' }
    $Model = if ($ExistingToolDir) { Invoke-DesktopModelOperation -ToolDir $ExistingToolDir } else { $null }
    $Models = if ($Model) {
        if ($Model.cached) { 'present' } else { 'missing' }
    } elseif ($ExistingToolDir -and (Test-Path -LiteralPath $ExistingToolDir -PathType Container)) {
        'unknown'
    } else {
        Get-DefaultDesktopModelStatus
    }
    @{ uv = $Uv; python = Get-DesktopPythonStatus -Request $PythonRequest; vc_runtime = $Runtime; models = $Models; auto_check_updates = (Get-DesktopUpdateCheckPreference) } |
        ConvertTo-Json -Compress
    return
}

if (-not $BootstrapperPath) { throw 'BootstrapperPath is required for installation.' }
if (Test-DesktopRuntimeRestartPending $RuntimeState) { throw 'Restart Windows before installing OCR Simple GUI.' }
if (-not (Get-VcRuntimeStatus -Minimum $RuntimeMinimum).Adequate) {
    throw 'Install the Visual C++ runtime using the setup window before installing OCR Simple GUI.'
}
$Root = Join-Path $env:LOCALAPPDATA 'Programs/pdomain-ocr-simple-gui'
$Manifest = Join-Path $Root 'install-manifest.json'
$Previous = $null
if (Test-Path -LiteralPath $Manifest -PathType Leaf) {
    try {
        $Candidate = Get-Content -LiteralPath $Manifest -Raw | ConvertFrom-Json
        if ($Candidate.schema_version -eq 1 -and $Candidate.app_id -ceq 'pdomain-ocr-simple-gui' -and
            $Candidate.install_root -eq $Root -and $Candidate.tool_dir -eq $ExistingToolDir) { $Previous = $Candidate }
    } catch {
        Write-Host 'Existing dependency ownership could not be read.'
    }
}

$UvBefore = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue
$CacheBefore = Get-DesktopUvCachePath
$CacheExisted = $CacheBefore -and (Test-Path -LiteralPath $CacheBefore -PathType Container)
$DesktopDependencyRun = @{ UvInstalled = $false; RuntimeInstalled = $false; RuntimeCancelled = $false; PythonBefore = $null; NativeRuntime = $true }
$BundledWheel = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.whl' -File)
if ($BundledWheel.Count -gt 1) { throw 'Setup contains multiple wheels.' }
if ($BundledWheel.Count -eq 1) { $env:PD_SIMPLE_GUI_INSTALL_WHEEL = $BundledWheel[0].FullName }
. $InstallScript
if ($DesktopDependencyRun.RuntimeCancelled) { exit 1602 }

$UvAfter = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue
$ToolDir = Get-DesktopToolDirectory
$InstalledRuntime = $false
$RuntimePackages = @(Get-DesktopRuntimePackage)
if ($RuntimePackages.Count -eq 1 -and $RuntimePackages[0].UninstallPath) {
    $InstalledRuntime = $RuntimeState.Created -and $RuntimeState.Created -ceq (Get-DesktopRuntimeFingerprint $RuntimePackages[0])
    try {
        if ((Register-DesktopRuntimeUse -ToolDir $ToolDir -Package $RuntimePackages[0] -InstalledHere:$InstalledRuntime) -and $InstalledRuntime) {
            $RuntimeState.Remove('Created')
            Save-DesktopRuntimeState -State $RuntimeState
        }
    } catch { Write-Warning 'Setup could not record use of the Microsoft runtime.' }
}
$PythonAfter = Get-DesktopBasePython -ToolDir $ToolDir
$CacheAfter = Get-DesktopUvCachePath
$ManagedPythonRoot = (& uv python dir | Out-String).Trim()
$ManagedPython = $false
if ($LASTEXITCODE -eq 0 -and $ManagedPythonRoot -and $PythonAfter) {
    $ManagedPrefix = [IO.Path]::GetFullPath($ManagedPythonRoot).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    $ManagedPython = [IO.Path]::GetFullPath($PythonAfter).StartsWith($ManagedPrefix, [StringComparison]::OrdinalIgnoreCase)
}

$Identities = @{
    uv = Get-InstallFileIdentity -Path $UvAfter.Source
    python = Get-InstallFileIdentity -Path $PythonAfter
    vc_runtime = Get-DesktopRuntimeIdentity
    uv_cache = if ($CacheAfter -and (Test-Path -LiteralPath $CacheAfter -PathType Container)) { $CacheAfter } else { $null }
}
$PythonExisted = $DesktopDependencyRun.PythonBefore.State -eq 'present' -and $DesktopDependencyRun.PythonBefore.Path -eq $PythonAfter
$Dependencies = @{
    uv = Get-DependencyOrigin -PreviousOrigin $Previous.dependencies.uv -PreviousIdentity $Previous.dependency_identities.uv -Identity $Identities.uv -Installed:$DesktopDependencyRun.UvInstalled -Existed:([bool]$UvBefore)
    python = Get-DependencyOrigin -PreviousOrigin $Previous.dependencies.python -PreviousIdentity $Previous.dependency_identities.python -Identity $Identities.python -Installed:($ManagedPython -and $DesktopDependencyRun.PythonBefore.State -eq 'required') -Existed:$PythonExisted
    vc_runtime = Get-DependencyOrigin -PreviousOrigin $Previous.dependencies.vc_runtime -PreviousIdentity $Previous.dependency_identities.vc_runtime -Identity $Identities.vc_runtime -Installed:$InstalledRuntime -Existed:($RuntimeWasPresent -and -not $InstalledRuntime)
    uv_cache = Get-DependencyOrigin -PreviousOrigin $Previous.dependencies.uv_cache -PreviousIdentity $Previous.dependency_identities.uv_cache -Identity $Identities.uv_cache -Installed:($CacheBefore -and -not $CacheExisted -and $CacheBefore -eq $Identities.uv_cache) -Existed:($CacheExisted -and $CacheBefore -eq $Identities.uv_cache)
    models = 'unknown'
}

$ModelFailed = $false
if (-not $RestartRequired) {
    if (-not $SkipModels) { Write-Host 'PD_OCR_SETUP_STEP: OCR models' }
    $Model = Invoke-DesktopModelOperation -ToolDir $ToolDir -Download:(-not $SkipModels)
    if ($Model.cached) {
        $Identities.models = $Model.identity -join '|'
        $Dependencies.models = Get-DependencyOrigin -PreviousOrigin $Previous.dependencies.models -PreviousIdentity $Previous.dependency_identities.models -Identity $Identities.models -Installed:(-not $SkipModels -and $Model.before -eq 0) -Existed:($Model.before -gt 0)
    } elseif (-not $SkipModels) {
        $ModelFailed = $true
    }
}
Write-Host 'PD_OCR_SETUP_STEP: Desktop integration'
& (Join-Path $PSScriptRoot 'integrate.ps1') -BootstrapperPath $BootstrapperPath -Dependencies $Dependencies -DependencyIdentities $Identities
if ($AutomaticUpdateChecks) {
    try {
        Set-DesktopUpdateCheckPreference -ToolDir $ToolDir -Enabled:($AutomaticUpdateChecks -eq 'enabled')
    } catch {
        if (-not $RestartRequired) { throw }
        Write-Warning 'The update-check choice could not be saved before restart. Set it in Settings > Updates after Windows restarts.'
    }
}
if ($ModelFailed) {
    Write-Host 'PD_OCR_SETUP_STEP: OCR models'
    throw 'OCR Simple GUI was installed, but the model download did not finish. Retry setup to download the models.'
}
if ($RestartRequired) { exit 3010 }
