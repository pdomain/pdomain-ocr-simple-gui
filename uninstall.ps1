param(
    [string]$ManifestPath,
    [switch]$Yes,
    [switch]$RemoveData,
    [switch]$RemoveModels,
    [string]$ModelCleanupToken,
    [switch]$RemoveSuite,
    [switch]$PruneCache,
    [switch]$KeepVcRuntime,
    [switch]$RemoveVcRuntime,
    [switch]$RemoveUv,
    [switch]$RemoveUvPython,
    [switch]$RemoveUvCache,
    [switch]$SuiteStatus,
    [switch]$DeferBootstrapperRemoval
)
$ErrorActionPreference = 'Stop'
$RuntimeHelper = Join-Path $PSScriptRoot 'runtime-registration.ps1'
if (Test-Path -LiteralPath $RuntimeHelper -PathType Leaf) { . $RuntimeHelper }

function Assert-PlainPath {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (-not [IO.Path]::IsPathRooted($Path)) { throw "Expected an absolute path: $Path" }
    $Current = [IO.Path]::GetFullPath($Path)
    while ($Current) {
        if (Test-Path -LiteralPath $Current) {
            $Item = Get-Item -LiteralPath $Current -Force
            if (($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw "Refusing linked installation path: $Current" }
        }
        $Parent = [IO.Path]::GetDirectoryName($Current)
        if ($Parent -eq $Current) { break }
        $Current = $Parent
    }
}

function Assert-ExactPaths {
    param([object[]]$Actual, [string[]]$Expected)
    if ($Actual.Count -ne $Expected.Count) { throw 'Installation manifest has an unexpected file count.' }
    $Seen = @{}
    foreach ($Path in $Actual) {
        if ($Path -isnot [string]) { throw 'Installation manifest contains a non-string path.' }
        Assert-PlainPath -Path $Path
        $FullPath = [IO.Path]::GetFullPath($Path)
        if ($Expected -notcontains $FullPath -or $Seen.ContainsKey($FullPath)) { throw "Installation manifest contains an unowned path: $Path" }
        $Seen[$FullPath] = $true
    }
}

function Get-DesktopUninstallPlan {
    param(
        [Parameter(Mandatory = $true)][string]$ManifestPath,
        [Parameter(Mandatory = $true)][string]$InstallRoot,
        [Parameter(Mandatory = $true)][string]$ProgramsRoot
    )
    Assert-PlainPath -Path $InstallRoot
    Assert-PlainPath -Path $ManifestPath
    $Root = [IO.Path]::GetFullPath($InstallRoot)
    if ([IO.Path]::GetFullPath($ManifestPath) -ne (Join-Path $Root 'install-manifest.json')) { throw 'The uninstall manifest must be inside this application installation directory.' }
    $Manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
    if ($Manifest.schema_version -ne 1 -or $Manifest.app_id -cne 'pdomain-ocr-simple-gui' -or $Manifest.install_root -ne $Root) { throw 'The installation manifest identity is invalid.' }
    $ExpectedFiles = @('OCR-Simple-GUI.exe', 'uninstall.ps1', 'launch.json', 'install-manifest.json') | ForEach-Object { Join-Path $Root $_ }
    $RuntimeHelperPath = Join-Path $Root 'runtime-registration.ps1'
    if ($Manifest.owned_files -contains $RuntimeHelperPath) { $ExpectedFiles += $RuntimeHelperPath }
    $Menu = Join-Path $ProgramsRoot 'OCR Simple GUI'
    $ExpectedShortcuts = @('OCR Simple GUI.lnk', 'Uninstall OCR Simple GUI.lnk') | ForEach-Object { Join-Path $Menu $_ }
    Assert-ExactPaths -Actual @($Manifest.owned_files) -Expected $ExpectedFiles
    Assert-ExactPaths -Actual @($Manifest.shortcut_paths) -Expected $ExpectedShortcuts
    Assert-PlainPath -Path $Manifest.tool_dir
    Assert-PlainPath -Path $Manifest.tool_bin
    if ((Split-Path -Leaf $Manifest.tool_dir) -cne 'pdomain-ocr-simple-gui') { throw 'The manifest tool environment has an unexpected name.' }
    Assert-PlainPath -Path (Join-Path $Manifest.tool_dir 'Scripts/python.exe')
    return $Manifest
}

function Remove-DesktopOwnedFiles {
    param([Parameter(Mandatory = $true)]$Plan, [switch]$DeferBootstrapperRemoval)
    $Bootstrapper = Join-Path $Plan.install_root 'OCR-Simple-GUI.exe'
    if (-not $DeferBootstrapperRemoval -and (Test-Path -LiteralPath $Bootstrapper)) {
        Assert-PlainPath -Path $Bootstrapper
        Remove-Item -LiteralPath $Bootstrapper -Force
    }
    foreach ($Shortcut in $Plan.shortcut_paths) {
        if (Test-Path -LiteralPath $Shortcut) { Remove-Item -LiteralPath $Shortcut -Force }
    }
    foreach ($File in $Plan.owned_files) {
        if ((Split-Path -Leaf $File) -eq 'OCR-Simple-GUI.exe') { continue }
        if (Test-Path -LiteralPath $File) { Remove-Item -LiteralPath $File -Force }
    }
    $Menu = Split-Path -Parent $Plan.shortcut_paths[0]
    if ((Test-Path -LiteralPath $Menu) -and @(Get-ChildItem -LiteralPath $Menu -Force).Count -eq 0) { Remove-Item -LiteralPath $Menu }
    if (-not $DeferBootstrapperRemoval -and @(Get-ChildItem -LiteralPath $Plan.install_root -Force).Count -eq 0) {
        Remove-Item -LiteralPath $Plan.install_root
    }
}

function Get-DesktopInstallLocations {
    return @{
        InstallRoot = (Join-Path $env:LOCALAPPDATA 'Programs/pdomain-ocr-simple-gui')
        ProgramsRoot = [Environment]::GetFolderPath('Programs')
    }
}

function Test-DesktopUninstallRegistry {
    return $null -ne (Get-PSDrive -Name HKCU -ErrorAction SilentlyContinue)
}

function Get-NormalizedFullPath {
    param([Parameter(Mandatory = $true)][string]$Path)
    $Full = [IO.Path]::GetFullPath($Path)
    $Root = [IO.Path]::GetPathRoot($Full)
    if ($Root -and $Full.TrimEnd('\', '/').Equals($Root.TrimEnd('\', '/'), [StringComparison]::OrdinalIgnoreCase)) { return $Root }
    return $Full.TrimEnd('\', '/')
}

function Test-SameOrInsidePath {
    param([Parameter(Mandatory = $true)][string]$Parent, [Parameter(Mandatory = $true)][string]$Child)
    $ParentFull = Get-NormalizedFullPath -Path $Parent
    $ChildFull = Get-NormalizedFullPath -Path $Child
    if ($ParentFull.Equals($ChildFull, [StringComparison]::OrdinalIgnoreCase)) { return $true }
    $Prefix = $ParentFull + [IO.Path]::DirectorySeparatorChar
    return $ChildFull.StartsWith($Prefix, [StringComparison]::OrdinalIgnoreCase)
}

function Assert-SafeDesktopRemovalTarget {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][string]$InstallRoot)
    Assert-PlainPath -Path $Path
    $Full = Get-NormalizedFullPath -Path $Path
    $Root = [IO.Path]::GetPathRoot($Full)
    if ($Root -and $Full.TrimEnd('\', '/').Equals($Root.TrimEnd('\', '/'), [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to delete a drive root: $Full"
    }
    $ProfilePath = if ($env:USERPROFILE) { $env:USERPROFILE } else { $env:HOME }
    if ($ProfilePath -and (Test-SameOrInsidePath -Parent $Full -Child $ProfilePath)) {
        throw "Refusing to delete the user profile or a parent of it: $Full"
    }
    if ((Test-SameOrInsidePath -Parent $Full -Child $InstallRoot) -or (Test-SameOrInsidePath -Parent $InstallRoot -Child $Full)) {
        throw "Refusing to delete the installation directory: $Full"
    }
    if ($ProfilePath) {
        foreach ($Name in @('Documents', 'Desktop', 'Downloads', 'Pictures', 'Videos', 'Music', 'OneDrive', '.cache')) {
            $Known = Get-NormalizedFullPath -Path (Join-Path $ProfilePath $Name)
            if ($Full.Equals($Known, [StringComparison]::OrdinalIgnoreCase)) {
                throw "Refusing to delete a personal folder: $Full"
            }
        }
    }
    foreach ($Folder in @('MyDocuments', 'Desktop', 'MyPictures', 'MyMusic', 'MyVideos', 'Personal', 'Favorites')) {
        $KnownFolder = [Environment]::GetFolderPath($Folder)
        if ($KnownFolder -and $Full.Equals((Get-NormalizedFullPath -Path $KnownFolder), [StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing to delete a personal folder: $Full"
        }
    }
    foreach ($EnvName in @('LOCALAPPDATA', 'APPDATA', 'XDG_CACHE_HOME')) {
        $EnvPath = [Environment]::GetEnvironmentVariable($EnvName)
        if ($EnvPath -and $Full.Equals((Get-NormalizedFullPath -Path $EnvPath), [StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing to delete a shared profile folder: $Full"
        }
    }
}

function Get-ListedPaths {
    param($Preparation, [Parameter(Mandatory = $true)][string]$Name)
    if ($null -eq $Preparation) { return @() }
    $Value = $Preparation.$Name
    if ($null -eq $Value) { return @() }
    if ($Value -is [string]) {
        if ([string]::IsNullOrWhiteSpace($Value)) { return @() }
        return @($Value)
    }
    return @($Value | ForEach-Object { [string]$_ } | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
}

function Test-DesktopHoldsPath {
    param([Parameter(Mandatory = $true)][string]$Parent, [string[]]$Children)
    foreach ($Child in @($Children)) {
        if ($Child -and (Test-SameOrInsidePath -Parent $Parent -Child $Child)) { return $true }
    }
    return $false
}

function Test-DesktopInsidePath {
    param([Parameter(Mandatory = $true)][string]$Child, [string[]]$Parents)
    foreach ($Parent in @($Parents)) {
        if ($Parent -and (Test-SameOrInsidePath -Parent $Parent -Child $Child)) { return $true }
    }
    return $false
}

function Remove-DesktopFinalizerFiles {
    param($Preparation)
    if (-not $Preparation) { return }
    foreach ($Pair in @(
        @{ Path = [string]$Preparation.finalize_script; Pattern = 'uninstall-finalize-*.py' },
        @{ Path = [string]$Preparation.plan_path; Pattern = 'uninstall-plan-*.json' }
    )) {
        $Path = $Pair.Path
        if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { continue }
        $Item = Get-Item -LiteralPath $Path -Force
        if ((Test-DesktopReparsePoint -Item $Item) -or ($Item.Name -notlike $Pair.Pattern)) { continue }
        Remove-Item -LiteralPath $Path -Force
    }
}

function Remove-CheckedDesktopPaths {
    param(
        [Parameter(Mandatory = $true)][string[]]$Paths,
        [Parameter(Mandatory = $true)][string]$InstallRoot,
        [string[]]$Protected = @(),
        [System.Collections.Generic.List[string]]$Kept,
        [System.Collections.Generic.List[string]]$Deleted,
        [System.Collections.Generic.List[string]]$Trimmed
    )
    if ($null -eq $Kept) { $Kept = New-Object System.Collections.Generic.List[string] }
    if ($null -eq $Deleted) { $Deleted = New-Object System.Collections.Generic.List[string] }
    if ($null -eq $Trimmed) { $Trimmed = New-Object System.Collections.Generic.List[string] }
    $Files = New-Object System.Collections.Generic.List[string]
    $Directories = New-Object System.Collections.Generic.List[string]
    $Present = New-Object System.Collections.Generic.List[string]
    $Removed = New-Object System.Collections.Generic.List[string]
    foreach ($Path in $Paths) {
        if ([string]::IsNullOrWhiteSpace($Path)) { throw 'Refusing an empty deletion path.' }
        Assert-SafeDesktopRemovalTarget -Path $Path -InstallRoot $InstallRoot
        if (-not (Test-Path -LiteralPath $Path)) { continue }
        if (Test-DesktopInsidePath -Child $Path -Parents $Protected) {
            Write-Output "Kept because it is inside a shared OCR model cache: $Path"
            $Kept.Add($Path)
            continue
        }
        try {
            $Entries = Get-PlainRemovalEntries -Root $Path -Protected $Protected
        } catch {
            if ($_.Exception.Message -like 'Refusing to delete a linked path:*') {
                Write-Output "Kept because it contains a link: $Path"
                $Kept.Add($Path)
                continue
            }
            throw
        }
        $Present.Add($Path)
        foreach ($File in @($Entries.Files)) { $Files.Add($File) }
        foreach ($Directory in @($Entries.Directories)) { $Directories.Add($Directory) }
    }
    foreach ($File in @($Files)) {
        if (-not (Test-Path -LiteralPath $File)) { continue }
        Remove-Item -LiteralPath $File -Force
        if (Test-Path -LiteralPath $File) { throw "Could not delete: $File" }
        $Removed.Add($File)
    }
    foreach ($Directory in @($Directories | Sort-Object { $_.Length } -Descending)) {
        if (-not (Test-Path -LiteralPath $Directory)) { continue }
        Remove-Item -LiteralPath $Directory -Force
        if (Test-Path -LiteralPath $Directory) { throw "Could not delete: $Directory" }
        $Removed.Add($Directory)
    }
    foreach ($Path in ($Paths | Sort-Object { $_.Length } -Descending)) {
        $WasPresent = $false
        foreach ($Item in @($Present)) { if ($Item -eq $Path) { $WasPresent = $true } }
        if (-not $WasPresent) {
            $AlreadyKept = $false
            foreach ($KeptPath in @($Kept)) { if ($KeptPath -eq $Path) { $AlreadyKept = $true } }
            if (-not $AlreadyKept) { Write-Output "Already absent: $Path" }
            continue
        }
        if (Test-Path -LiteralPath $Path) {
            if (Test-DesktopHoldsPath -Parent $Path -Children $Protected) {
                Write-Output "Kept downloaded OCR models inside: $Path"
                $Kept.Add($Path)
                foreach ($Gone in @($Removed)) {
                    if (Test-SameOrInsidePath -Parent $Path -Child $Gone) { $Trimmed.Add($Path); break }
                }
                continue
            }
            throw "Could not delete: $Path"
        }
        Write-Output "Deleted: $Path"
        $Deleted.Add($Path)
    }
}

function Register-DesktopUninstallEntry {
    param([Parameter(Mandatory = $true)][string]$InstallRoot, [Parameter(Mandatory = $true)][string]$Executable)
    if (-not (Test-DesktopUninstallRegistry)) { return }
    $Key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\pdomain-ocr-simple-gui'
    if (-not (Test-Path -LiteralPath $Key)) { $null = New-Item -Path $Key -Force }
    $UninstallString = "`"$Executable`" --uninstall"
    $Text = @{
        DisplayName = 'OCR Simple GUI'
        Publisher = 'pdomain'
        InstallLocation = $InstallRoot
        DisplayIcon = $Executable
        UninstallString = $UninstallString
    }
    foreach ($Name in $Text.Keys) {
        $null = New-ItemProperty -LiteralPath $Key -Name $Name -Value $Text[$Name] -PropertyType String -Force
    }
    foreach ($Name in @('NoModify', 'NoRepair')) {
        $null = New-ItemProperty -LiteralPath $Key -Name $Name -Value 1 -PropertyType DWord -Force
    }
}

function Unregister-DesktopUninstallEntry {
    param([Parameter(Mandatory = $true)][string]$InstallRoot)
    if (-not (Test-DesktopUninstallRegistry)) { return }
    $Key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\pdomain-ocr-simple-gui'
    if (-not (Test-Path -LiteralPath $Key)) { return }
    $Location = (Get-ItemProperty -LiteralPath $Key -Name InstallLocation -ErrorAction SilentlyContinue).InstallLocation
    if (-not $Location) { return }
    if (-not (Get-NormalizedFullPath -Path $Location).Equals((Get-NormalizedFullPath -Path $InstallRoot), [StringComparison]::OrdinalIgnoreCase)) { return }
    Remove-Item -LiteralPath $Key -Force
}

function Test-DesktopReparsePoint {
    param([Parameter(Mandatory = $true)]$Item)
    if (($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { return $true }
    return -not [string]::IsNullOrEmpty([string]$Item.LinkType)
}

function Get-PlainRemovalEntries {
    param([Parameter(Mandatory = $true)][string]$Root, [string[]]$Protected = @())
    $Files = New-Object System.Collections.Generic.List[string]
    $Dirs = New-Object System.Collections.Generic.List[string]
    $Pending = New-Object System.Collections.Generic.Queue[string]
    $Pending.Enqueue($Root)
    while ($Pending.Count -gt 0) {
        $Current = $Pending.Dequeue()
        if (Test-DesktopInsidePath -Child $Current -Parents $Protected) { continue }
        $Item = Get-Item -LiteralPath $Current -Force
        if (Test-DesktopReparsePoint -Item $Item) { throw "Refusing to delete a linked path: $Current" }
        if (-not $Item.PSIsContainer) {
            $Files.Add($Current)
            continue
        }
        if (-not (Test-DesktopHoldsPath -Parent $Current -Children $Protected)) { $Dirs.Add($Current) }
        foreach ($Child in @(Get-ChildItem -LiteralPath $Current -Force)) {
            if (Test-DesktopInsidePath -Child $Child.FullName -Parents $Protected) { continue }
            if (Test-DesktopReparsePoint -Item $Child) { throw "Refusing to delete a linked path: $($Child.FullName)" }
            if ($Child.PSIsContainer) { $Pending.Enqueue($Child.FullName) } else { $Files.Add($Child.FullName) }
        }
    }
    return [pscustomobject]@{ Files = @($Files); Directories = @($Dirs) }
}

function Get-DesktopRemovalSummary {
    param([switch]$RemoveData, [switch]$RemoveModels, [switch]$PartialData)
    if ($PartialData) {
        return 'OCR Simple GUI was removed. Only the app folders that were safe to delete were removed. The others were kept.'
    }
    if ($RemoveData -and $RemoveModels) {
        return "OCR Simple GUI was removed. This app's projects, uploads, outputs, and settings were deleted. Verified OCR model cache entries were removed."
    }
    if ($RemoveData) {
        return "OCR Simple GUI was removed. This app's projects, uploads, outputs, and settings were deleted. Downloaded OCR models were kept."
    }
    if ($RemoveModels) {
        return 'OCR Simple GUI was removed. Verified OCR model cache entries were removed. Projects, scans, and outputs were kept.'
    }
    return 'OCR Simple GUI was removed. Projects, scans, outputs, and model caches were kept.'
}

function Get-DesktopCachePruneKind {
    param([string]$ToolDir, $Preparation)
    $VirtualEnv = $false
    $ToolInstall = $false
    if ($Preparation) {
        if ($Preparation.virtual_env -eq $true) { $VirtualEnv = $true }
        if ($Preparation.tool_install -eq $true) { $ToolInstall = $true }
    }
    if ($ToolDir) {
        if (Test-Path -LiteralPath (Join-Path $ToolDir 'pyvenv.cfg') -PathType Leaf) { $VirtualEnv = $true }
        if (Test-Path -LiteralPath (Join-Path $ToolDir 'uv-receipt.toml') -PathType Leaf) { $ToolInstall = $true }
    }
    return [pscustomobject]@{
        VirtualEnv = $VirtualEnv
        ToolInstall = $ToolInstall
        Eligible = ($VirtualEnv -or $ToolInstall)
    }
}

function Invoke-DesktopPreparation {
    param([Parameter(Mandatory = $true)][string]$Python)
    $global:LASTEXITCODE = $null
    $Output = & $Python -m pdomain_ocr_simple_gui.uninstall_support --prepare --tool-dir $env:UV_TOOL_DIR --json
    if ($LASTEXITCODE -ne 0) { throw 'The application could not prepare for removal. Resolve the error above, then retry. Installation controls were kept.' }
    $Preparation = ($Output | Out-String) | ConvertFrom-Json
    if (-not $Preparation.prepared) { throw 'The application did not confirm that it is ready for removal.' }
    return $Preparation
}

function Save-DesktopRemovalState {
    param([string]$ManifestPath, $Plan, $Preparation)
    $Plan | Add-Member -NotePropertyName removal_state -NotePropertyValue $Preparation -Force
    $Staged = "$ManifestPath.$([Guid]::NewGuid().ToString('N')).tmp"
    try {
        $Plan | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $Staged -Encoding UTF8
        [IO.File]::Replace($Staged, $ManifestPath, [NullString]::Value)
    } finally {
        if (Test-Path -LiteralPath $Staged) { Remove-Item -LiteralPath $Staged }
    }
}

function Test-DesktopCliUsesRuntime {
    param([string]$ToolRoot)
    $Paths = @(
        (Join-Path $ToolRoot 'pdomain-ocr-cli'),
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\pdomain-ocr-cli'
    )
    $Local = [Environment]::GetFolderPath('LocalApplicationData')
    if ($Local) {
        $Paths += @(Join-Path $Local 'Programs/pdomain-ocr-cli')
    }
    return @($Paths | Where-Object { Test-Path -LiteralPath $_ -ErrorAction Stop }).Count -gt 0
}

function Get-DesktopModelSelectionCode {
    @'
import hashlib
import json
from pathlib import Path
from pdomain_ops.suite.model_components import preview_cached_models

def select_models(registry, app, cache):
    entries = sorted(preview_cached_models(registry, app, cache), key=lambda item: item.entry.identity)
    manifest = [str(cache), [(item.entry.identity, item.fingerprint) for item in entries]]
    token = hashlib.sha256(json.dumps(manifest, ensure_ascii=True).encode()).hexdigest()
    return entries, token
'@
}

function Get-DesktopModelExecutionCode {
    @'
from pdomain_ops.suite.model_components import remove_model_entry

def remove_models():
    def siblings_absent():
        return action('siblings') == 'absent'

    data = json.loads((scratch / 'models.json').read_text(encoding='utf-8-sig'))
    items, token = select_models(registry, app, Path(data['cache']))
    if token != data['token'] or not siblings_absent():
        print('Kept OCR model cache entries because ownership or files changed after confirmation.')
        return
    removed = 0
    for item in items:
        try:
            if remove_model_entry(registry, app, item, siblings_safe=siblings_absent):
                removed += 1
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    if removed:
        print(f'Removed {removed} verified OCR model cache entries. Shared blobs were kept.')
    if removed != len(items):
        print('Kept OCR model cache entries that changed or could not be removed.')
'@
}

function Get-DesktopModelRemovalSelection {
    param([string]$ToolDir)
    $Python = Join-Path $ToolDir 'Scripts/python.exe'
    $Code = (Get-DesktopModelSelectionCode) + [Environment]::NewLine + @'
from pdomain_ops.suite.components import ComponentRegistry
from pdomain_ocr_simple_gui.cache_configuration import apply_saved_model_cache_location, effective_model_paths

apply_saved_model_cache_location()
cache = Path(effective_model_paths()['huggingface']).resolve()
items, token = select_models(ComponentRegistry(), 'pdomain-ocr-simple-gui', cache)
print(json.dumps({'cache': str(cache), 'token': token, 'paths': [str(item.path) for item in items]}))
'@
    $Encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Code))
    try {
        if (-not (Test-Path -LiteralPath $Python -PathType Leaf) -or
            (Test-DesktopCliUsesRuntime (Split-Path -Parent $ToolDir))) { return }
        $Output = & $Python -I -c "import base64;exec(base64.b64decode('$Encoded'))" 2>$null
        if ($LASTEXITCODE -ne 0) { return }
        $Selection = ($Output | Out-String) | ConvertFrom-Json
        if ($Selection.token -cmatch '^[0-9a-f]{64}$' -and $Selection.paths -and
            $Selection.cache -and [IO.Path]::IsPathRooted($Selection.cache)) { return $Selection }
    } catch { return }
}

function Get-DesktopRuntimeRemovalPackage {
    param([string]$ToolDir)
    if (-not (Get-Command Get-DesktopRuntimePackage -ErrorAction SilentlyContinue) -or
        -not (Get-Command Start-ElevatedInstaller -CommandType Function -ErrorAction SilentlyContinue) -or
        -not (Get-Command Test-UacCancelled -CommandType Function -ErrorAction SilentlyContinue) -or
        $env:PD_SIMPLE_GUI_SKIP_VC_RUNTIME -eq '1') { return }
    $Python = Join-Path $ToolDir 'Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf) -or (Test-DesktopCliUsesRuntime (Split-Path -Parent $ToolDir))) { return }
    $Packages = @(Get-DesktopRuntimePackage | Sort-Object PackageId,Version -Unique)
    if ($Packages.Count -ne 1) { return }
    $Package = $Packages[0]
    $Fingerprint = Get-DesktopRuntimeFingerprint $Package
    if (-not $Fingerprint) { return }
    $Code = @'
import sys
from pdomain_ops.suite.components import ComponentRegistry
from pdomain_ops.suite.runtime_components import RuntimeRegistration, preview_runtime_cleanup
package = RuntimeRegistration.from_json(sys.stdin.read())
raise SystemExit(0 if preview_runtime_cleanup(ComponentRegistry(), 'pdomain-ocr-simple-gui', package) else 1)
'@
    $Json = ConvertTo-Json -InputObject $Package -Compress
    $Encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Code))
    $Json | & $Python -I -c "import base64;exec(base64.b64decode('$Encoded'))" 2>$null
    if ($LASTEXITCODE -ne 0) { return }
    return @{ Package = $Package; Fingerprint = $Fingerprint }
}

function Invoke-VcRuntimeUninstall {
    param($Selection, [string]$ToolRoot)
    if (-not $Selection -or (Test-DesktopCliUsesRuntime $ToolRoot)) { return 'kept' }
    $Entry = @((Get-DesktopRuntimePackage | Sort-Object PackageId,Version -Unique))
    if ($Entry.Count -ne 1 -or (Get-DesktopRuntimeFingerprint $Entry[0]) -cne $Selection.Fingerprint) { return 'kept' }
    $Path = $Entry[0].UninstallPath
    Assert-PlainPath -Path $Path
    $Lock = [IO.File]::OpenRead($Path)
    try {
        if ((Get-DesktopRuntimeFingerprint $Entry[0]) -cne $Selection.Fingerprint) { return 'kept' }
        $ExitCode = Start-ElevatedInstaller -FilePath $Path -Arguments '/uninstall /passive /norestart'
    } catch {
        if (Test-UacCancelled -Exception $_.Exception) { return 'kept' }
        throw
    } finally {
        $Lock.Dispose()
    }
    switch ($ExitCode) {
        0 {
            if (@(Get-DesktopRuntimePackage | Where-Object { $_.PackageId -ceq $Selection.Package.PackageId }).Count -eq 0) { return 'removed' }
            return 'kept'
        }
        1602 { return 'kept' }
        3010 { return 'restart-required' }
        1641 { return 'restart-required' }
        default { throw "Microsoft Visual C++ x64 removal returned exit code $ExitCode." }
    }
}

function Initialize-DesktopSharedCleanup {
    param([string]$Python, [string]$Scratch, $RuntimeSelection, $ModelSelection)
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf) -or
        (-not $ModelSelection -and -not (Get-Command Get-DesktopRuntimePackage -ErrorAction SilentlyContinue))) { return }
    $null = New-Item -ItemType Directory -Path $Scratch
    $Code = @'
import shutil
import sys
from pathlib import Path
import filelock
import platformdirs
from pdomain_ops.suite import components, paths, runtime_components

destination = Path(sys.argv[1])
base = Path(sys._base_executable).resolve(strict=True)
if base.is_relative_to(Path(sys.prefix).resolve()):
    raise RuntimeError('Expected a retained Python interpreter')
suite = destination / 'pdomain_ops' / 'suite'
suite.mkdir(parents=True)
for package in (suite.parent, suite):
    (package / '__init__.py').touch()
for module in (components, paths, runtime_components):
    source = Path(module.__file__)
    shutil.copy2(source, suite / source.name)
if sys.argv[2] == 'models':
    from pdomain_ops.suite import component_files, model_components

    for module in (component_files, model_components):
        source = Path(module.__file__)
        shutil.copy2(source, suite / source.name)
for package in (filelock, platformdirs):
    source = Path(package.__file__).parent
    shutil.copytree(source, destination / source.name, ignore=shutil.ignore_patterns('__pycache__'))
print(base)
'@
    $Encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Code))
    $Mode = if ($ModelSelection) { 'models' } else { 'runtime' }
    $Base = (& $Python -I -c "import base64;exec(base64.b64decode('$Encoded'))" $Scratch $Mode | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $Base) { return }
    if ($RuntimeSelection -or $ModelSelection) {
        $Functions = @('Test-DesktopCliUsesRuntime')
        if ($RuntimeSelection) {
            $Functions += @('Assert-PlainPath', 'Get-DesktopRuntimePackage', 'Get-DesktopRuntimeFingerprint',
                'Start-ElevatedInstaller', 'Test-UacCancelled', 'Invoke-VcRuntimeUninstall')
        }
        $Definitions = foreach ($Name in $Functions) {
            'function ' + $Name + ' {' + (Get-Command $Name -CommandType Function).Definition + '}'
        }
        $Action = {
            if ($Action -eq 'siblings') {
                if (Test-DesktopCliUsesRuntime $ToolRoot) { 'installed' } else { 'absent' }
            } elseif ($Action -eq 'probe') {
                ConvertTo-Json -InputObject @(Get-DesktopRuntimePackage | Sort-Object PackageId,Version -Unique) -Compress
            } elseif ($Action -eq 'remove') {
                $Selection = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'selection.json') -Raw | ConvertFrom-Json
                Invoke-VcRuntimeUninstall -Selection $Selection -ToolRoot $ToolRoot
            }
        }.ToString()
        (@('param([string]$Action, [string]$ToolRoot)', '$ErrorActionPreference = "Stop"') + $Definitions + $Action) -join [Environment]::NewLine |
            Set-Content -LiteralPath (Join-Path $Scratch 'runtime.ps1') -Encoding UTF8
        if ($RuntimeSelection) {
            ConvertTo-Json -InputObject $RuntimeSelection -Depth 4 | Set-Content -LiteralPath (Join-Path $Scratch 'selection.json') -Encoding UTF8
        }
        if ($ModelSelection) {
            ConvertTo-Json -InputObject $ModelSelection -Depth 4 | Set-Content -LiteralPath (Join-Path $Scratch 'models.json') -Encoding UTF8
        }
    }
    return $Base
}

function Complete-DesktopSharedCleanup {
    param([string]$Base, [string]$Scratch, [string]$ToolRoot)
    if (-not $Base) { return }
    $Code = @'
import json
import subprocess
import sys
from pathlib import Path
scratch = Path(sys.argv[1])
sys.path.insert(0, str(scratch))
from pdomain_ops.suite.components import ComponentRegistry
from pdomain_ops.suite.runtime_components import RuntimeRegistration, remove_runtime

app = 'pdomain-ocr-simple-gui'
registry = ComponentRegistry()
selection = scratch / 'selection.json'

shell = [sys.argv[2], '-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
         '-File', str(scratch / 'runtime.ps1')]

def action(name):
    return subprocess.run([*shell, name, sys.argv[3]], capture_output=True, check=True,
                          timeout=600, text=True).stdout.strip()

def remove_runtime_package():
    if not selection.is_file():
        return
    data = json.loads(selection.read_text(encoding='utf-8-sig'))
    package = RuntimeRegistration.from_json(json.dumps(data['Package']))

    def probe():
        packages = json.loads(action('probe'))
        return RuntimeRegistration.from_json(json.dumps(packages[0])) if len(packages) == 1 else None

    outcome = 'kept'

    def uninstall(_):
        nonlocal outcome
        outcome = action('remove')
        return outcome == 'removed'

    try:
        if remove_runtime(registry, app, package, probe=probe, uninstall=uninstall, siblings_safe=lambda: True):
            print('Removed the Visual C++ runtime.')
        elif outcome == 'restart-required':
            print('Restart Windows to finish removing the Visual C++ runtime.')
        else:
            print('Kept the Visual C++ runtime because its ownership or registration changed.')
    except (OSError, ValueError, subprocess.SubprocessError):
        print('Could not finish removing the Visual C++ runtime.')

def cleanup():
    remove_runtime_package()
    if (scratch / 'models.json').is_file():
        try:
            remove_models()
        except (OSError, ValueError, ImportError, subprocess.SubprocessError):
            print('Could not finish removing the verified OCR model cache entries.')
'@
    if (Test-Path -LiteralPath (Join-Path $Scratch 'models.json') -PathType Leaf) {
        $Code += [Environment]::NewLine + (Get-DesktopModelSelectionCode)
        $Code += [Environment]::NewLine + (Get-DesktopModelExecutionCode)
    }
    $Code += [Environment]::NewLine + 'registry.release(app, uninstall=lambda: None, cleanup=cleanup)'
    $Encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Code))
    & $Base -I -c "import base64;exec(base64.b64decode('$Encoded'))" $Scratch (Get-Process -Id $PID).Path $ToolRoot
}

function Get-DesktopUvLocations {
    $ProfileDir = [Environment]::GetFolderPath('UserProfile')
    return @{
        Bin = Join-Path $ProfileDir '.local/bin'
        LegacyBin = Join-Path $ProfileDir '.cargo/bin'
        Python = Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'uv/data/python'
        Cache = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'uv/cache'
    }
}

function Get-DesktopUvRemovalPlan {
    param([switch]$RemoveUv, [switch]$RemoveUvPython, [switch]$RemoveUvCache)
    $Locations = Get-DesktopUvLocations
    $Folders = @($Locations.Bin, $Locations.LegacyBin)
    $UvExecutables = @($Folders | ForEach-Object { Join-Path $_ 'uv.exe' })
    $Binaries = @()
    $Uv = (Get-Command 'uv.exe' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Path
    if (-not $Uv) {
        $Uv = $UvExecutables | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    }
    if ($RemoveUv -and $Uv -and $UvExecutables -notcontains $Uv) {
        throw 'This uv executable is outside the standalone user install locations. Remove it with the package manager or installer that installed it.'
    }
    if ($RemoveUv -and $Uv) {
        $Folder = Split-Path -Parent $Uv
        foreach ($Name in @('uvx.exe', 'uvw.exe', 'uv.exe')) {
            $Path = Join-Path $Folder $Name
            Assert-PlainPath -Path $Path
            if (Test-Path -LiteralPath $Path -PathType Leaf) { $Binaries += $Path }
        }
    }
    $PythonDir = $Locations.Python
    if ($RemoveUvPython) {
        if ($env:UV_PYTHON_INSTALL_DIR -and $env:UV_PYTHON_INSTALL_DIR -ne $PythonDir) {
            throw 'uv uses a custom Python directory. Use uv to remove those Python installations explicitly.'
        }
        Assert-PlainPath -Path $PythonDir
        Assert-PlainPath -Path $Locations.Bin
    }
    $CacheDir = $Locations.Cache
    if ($RemoveUvCache) {
        if ($env:UV_CACHE_DIR -and $env:UV_CACHE_DIR -ne $CacheDir) {
            throw 'uv uses a custom cache directory. Use uv cache clean to clear that cache explicitly.'
        }
        Assert-PlainPath -Path $CacheDir
    }
    if (-not $Uv -and (($RemoveUvPython -and (Test-Path -LiteralPath $PythonDir)) -or ($RemoveUvCache -and (Test-Path -LiteralPath $CacheDir)))) {
        throw 'uv is needed to remove its managed Python or package cache safely. Reinstall uv and retry.'
    }
    return @{ Executable = $Uv; Bin = $Locations.Bin; Python = $PythonDir; Cache = $CacheDir; Binaries = $Binaries }
}

function Invoke-DesktopUvRemoval {
    param([Parameter(Mandatory = $true)]$Plan, [switch]$RemoveUv, [switch]$RemoveUvPython, [switch]$RemoveUvCache)
    $Uv = $Plan.Executable
    $PythonDir = $Plan.Python
    $CacheDir = $Plan.Cache
    if ($RemoveUvPython) {
        Assert-PlainPath -Path $PythonDir
        if (Test-Path -LiteralPath $PythonDir) {
            if (-not $Uv) { throw 'uv is needed to remove its managed Python safely. Reinstall uv and retry.' }
            Assert-PlainPath -Path $Plan.Bin
            $OriginalPythonBin = $env:UV_PYTHON_BIN_DIR
            try {
                $env:UV_PYTHON_BIN_DIR = $Plan.Bin
                $global:LASTEXITCODE = $null
                & $Uv --no-config --no-cache python uninstall --all --install-dir $PythonDir | Out-Host
                if ($LASTEXITCODE -ne 0) { throw "uv-managed Python removal failed (exit $LASTEXITCODE)." }
            } finally {
                $env:UV_PYTHON_BIN_DIR = $OriginalPythonBin
            }
            Write-Output 'uv-managed Python installations were removed.'
        } else {
            Write-Output 'The standard uv-managed Python folder was already absent.'
        }
    }
    if ($RemoveUvCache) {
        Assert-PlainPath -Path $CacheDir
        if (Test-Path -LiteralPath $CacheDir) {
            if (-not $Uv) { throw 'uv is needed to clear its package cache safely. Reinstall uv and retry.' }
            $OriginalNoCache = $env:UV_NO_CACHE
            try {
                $env:UV_NO_CACHE = $null
                $global:LASTEXITCODE = $null
                & $Uv --no-config cache clean --cache-dir $CacheDir | Out-Host
                if ($LASTEXITCODE -ne 0) { throw "uv package cache cleanup failed (exit $LASTEXITCODE)." }
            } finally {
                $env:UV_NO_CACHE = $OriginalNoCache
            }
            Write-Output 'The uv package cache was cleared.'
        } else {
            Write-Output 'The standard uv package cache folder was already absent.'
        }
    }
    if ($RemoveUv) {
        foreach ($Path in $Plan.Binaries) {
            Assert-PlainPath -Path $Path
            Remove-Item -LiteralPath $Path -Force
            if (Test-Path -LiteralPath $Path) { throw "Could not delete: $Path" }
        }
        Write-Output 'The standalone uv executables were removed or already absent.'
    }
}

function Write-DesktopUvRemovalOptions {
    foreach ($Option in @('RemoveUv', 'RemoveUvPython', 'RemoveUvCache')) {
        $Flags = @{}
        $Flags[$Option] = $true
        try { $Plan = Get-DesktopUvRemovalPlan @Flags }
        catch { continue }
        switch ($Option) {
            'RemoveUv' {
                if ($Plan.Binaries) { Write-Output 'uv-removal-eligible' }
            }
            'RemoveUvPython' {
                if ($Plan.Executable -and (Test-Path -LiteralPath $Plan.Python -PathType Container)) {
                    Write-Output 'uv-python-removal-eligible'
                }
            }
            'RemoveUvCache' {
                if ($Plan.Executable -and (Test-Path -LiteralPath $Plan.Cache -PathType Container)) {
                    Write-Output 'uv-cache-removal-eligible'
                }
            }
        }
    }
}

function Get-DesktopDependencyWarning {
    param([string]$Name, [string]$Origin)
    switch ($Origin) {
        'installed' { return "This removes $Name. OCR Simple GUI installed it, and other apps may use it." }
        'preexisting' { return "This removes $Name. It was present before OCR Simple GUI setup, and other apps may use it." }
        default { return "This removes $Name. Its origin is unknown, and other apps may use it." }
    }
}

function Invoke-DesktopUninstall {
    param(
        [Parameter(Mandatory = $true)][string]$ManifestPath,
        [switch]$Yes,
        [switch]$RemoveData,
        [switch]$RemoveModels,
        [string]$ModelCleanupToken,
        [switch]$RemoveSuite,
        [switch]$PruneCache,
        [switch]$KeepVcRuntime,
        [switch]$RemoveVcRuntime,
        [switch]$RemoveUv,
        [switch]$RemoveUvPython,
        [switch]$RemoveUvCache,
        [switch]$DeferBootstrapperRemoval
    )
    if ($PruneCache -and $RemoveUvCache) { throw 'Please choose either uv cache prune or full cache removal. Nothing was removed.' }
    if ($ModelCleanupToken -and (-not $RemoveModels -or $ModelCleanupToken -cnotmatch '^[0-9a-f]{64}$')) {
        throw 'Model cleanup confirmation is invalid. Nothing was removed.'
    }
    $Locations = Get-DesktopInstallLocations
    $InstallRoot = $Locations.InstallRoot
    $ProgramsRoot = $Locations.ProgramsRoot
    if (-not $ProgramsRoot) { throw 'The Windows Start menu location is unavailable.' }
    $Plan = Get-DesktopUninstallPlan -ManifestPath $ManifestPath -InstallRoot $InstallRoot -ProgramsRoot $ProgramsRoot
    $RuntimeSelection = if ($RemoveVcRuntime -and -not $KeepVcRuntime) {
        Get-DesktopRuntimeRemovalPackage -ToolDir $Plan.tool_dir
    }
    $RuntimeSummary = if ($RemoveVcRuntime -and -not $RuntimeSelection) {
        'Kept the Visual C++ runtime because setup could not confirm exclusive ownership of its registered package.'
    }
    $ModelSelection = if ($RemoveModels) { Get-DesktopModelRemovalSelection -ToolDir $Plan.tool_dir }
    $ModelSummary = @()
    if ($RemoveModels -and -not $ModelSelection) {
        $ModelSummary = @('No verified model cache entries could be removed. Shared and unrecorded files were kept.')
    } elseif ($ModelCleanupToken -and $ModelCleanupToken -cne $ModelSelection.token) {
        $ModelSummary = @('Model cache entries changed after preview. They were kept.')
        $ModelSelection = $null
    }
    if (-not $Yes) {
        $Prompt = 'Remove OCR Simple GUI? Projects, scans, outputs, and model caches will be kept.'
        if ($RemoveData) {
            $Prompt = "Remove OCR Simple GUI and delete this app's data files and settings? Downloaded OCR models will be kept."
        }
        if ($ModelSelection) {
            Write-Host 'Only these verified OCR snapshot entries are eligible for removal. Shared model blobs will be kept.'
            foreach ($Path in $ModelSelection.paths) { Write-Host "  $Path" }
            $Prompt = if ($RemoveData) {
                "Remove OCR Simple GUI, its data files and settings, and the displayed model entries?"
            } else {
                'Remove OCR Simple GUI and the displayed model entries? Projects, scans, and outputs will be kept.'
            }
        }
        $Prompt += ' GPU drivers will be kept.'
        if ($RuntimeSelection) {
            $Prompt += ' Microsoft provides the Visual C++ runtime, and many Windows apps use it. Removing it can stop other apps from working. Keep it unless you need to remove it. Windows may ask for administrator permission.'
        } else {
            $Prompt += ' The Microsoft runtime will be kept.'
        }
        if ($RemoveUv) { $Prompt += ' ' + (Get-DesktopDependencyWarning -Name 'uv' -Origin $Plan.dependencies.uv) }
        if ($RemoveUvPython) { $Prompt += ' This removes all uv-managed Python installations. Other tools and projects may use them.' }
        if ($RemoveUvCache) { $Prompt += ' The entire shared uv package cache will be cleared. Other tools may need to download packages again.' }
        if ($PruneCache) { $Prompt += ' Pruning the uv Python library cache makes the next install take longer.' }
        $Answer = Read-Host "$Prompt Type REMOVE to continue"
        if ($Answer -cne 'REMOVE') { throw 'Uninstall cancelled. Nothing was removed.' }
        if ($RuntimeSelection -and (Read-Host 'Type REMOVE RUNTIME to also remove the Microsoft runtime') -cne 'REMOVE RUNTIME') {
            $RuntimeSelection = $null
        }
    }
    $UvRemovalPlan = if ($RemoveUv -or $RemoveUvPython -or $RemoveUvCache) {
        Get-DesktopUvRemovalPlan -RemoveUv:$RemoveUv -RemoveUvPython:$RemoveUvPython -RemoveUvCache:$RemoveUvCache
    }
    $Python = Join-Path $Plan.tool_dir 'Scripts/python.exe'
    $Preparation = $Plan.removal_state
    $SuiteRemoved = $false
    $Pruned = $false
    $DeletedModels = $false
    if ($Preparation -or (Test-Path -LiteralPath $Plan.tool_dir)) {
        $EarlyKind = Get-DesktopCachePruneKind -ToolDir $Plan.tool_dir -Preparation $Preparation
        if ($PruneCache -and -not $EarlyKind.Eligible -and (Test-Path -LiteralPath $Plan.tool_dir)) {
            throw 'uv cache prune was requested, but this install is not a virtual environment or a uv tool install. Nothing was removed.'
        }
        $OriginalToolDir = $env:UV_TOOL_DIR
        $OriginalToolBin = $env:UV_TOOL_BIN_DIR
        $OriginalPath = $env:PATH
        try {
            $env:UV_TOOL_DIR = Split-Path -Parent $Plan.tool_dir
            $env:UV_TOOL_BIN_DIR = $Plan.tool_bin
            $env:PATH = [Environment]::GetEnvironmentVariable('PATH', 'User') + ';' + $env:PATH
            if (-not $Preparation) {
                if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
                    Write-Output 'The tool environment has no Python, so app data and models were kept.'
                    $Preparation = [pscustomobject]@{ prepared = $false }
                } else {
                    $Preparation = Invoke-DesktopPreparation -Python $Python
                }
            }
            $Kind = Get-DesktopCachePruneKind -ToolDir $Plan.tool_dir -Preparation $Preparation
            $SaveKind = -not $Plan.removal_state
            if ($Kind.VirtualEnv -and $Preparation.virtual_env -ne $true) {
                $Preparation | Add-Member -NotePropertyName virtual_env -NotePropertyValue $true -Force
                $SaveKind = $true
            }
            if ($Kind.ToolInstall -and $Preparation.tool_install -ne $true) {
                $Preparation | Add-Member -NotePropertyName tool_install -NotePropertyValue $true -Force
                $SaveKind = $true
            }
            if ($SaveKind) { Save-DesktopRemovalState -ManifestPath $ManifestPath -Plan $Plan -Preparation $Preparation }
            if (-not $Preparation.tool_removed -or (Test-Path -LiteralPath $Plan.tool_dir)) {
                $Scratch = Join-Path ([IO.Path]::GetTempPath()) ('pdomain-gui-vc-' + [guid]::NewGuid().ToString('N'))
                try {
                    $Base = $null
                    try {
                        $Base = Initialize-DesktopSharedCleanup -Python $Python -Scratch $Scratch -RuntimeSelection $RuntimeSelection -ModelSelection $ModelSelection
                    } catch {
                        if ($RuntimeSelection) { $RuntimeSummary = 'Kept the Visual C++ runtime because cleanup preparation failed.' }
                    }
                    if (Test-Path -LiteralPath $Plan.tool_dir) {
                        $global:LASTEXITCODE = $null
                        & uv tool uninstall pdomain-ocr-simple-gui
                        if ($LASTEXITCODE -ne 0) { throw "uv tool uninstall failed (exit $LASTEXITCODE). Installation controls were kept for Retry." }
                    }
                    if (Test-Path -LiteralPath $Plan.tool_dir) { throw 'The tool environment remains after uv removal. Installation controls were kept for Retry.' }
                    if ($Base) {
                        try {
                            $SharedSummary = @(Complete-DesktopSharedCleanup -Base $Base -Scratch $Scratch -ToolRoot $env:UV_TOOL_DIR)
                            if ($LASTEXITCODE -ne 0) { throw 'Shared cleanup process failed.' }
                            if ($RuntimeSelection) {
                                $RuntimeSummary = @($SharedSummary | Where-Object { $_ -match 'Visual C\+\+' })
                            }
                            if ($ModelSelection) {
                                $ModelSummary = @($SharedSummary | Where-Object { $_ -match 'OCR model cache entries' })
                                $DeletedModels = @($ModelSummary | Where-Object { $_ -match '^Removed [1-9][0-9]* verified' }).Count -gt 0
                            }
                        } catch {
                            if ($RuntimeSelection) { $RuntimeSummary = 'Could not finish removing the Visual C++ runtime.' }
                            if ($ModelSelection) { $ModelSummary = @('Could not finish removing the verified OCR model cache entries.') }
                        }
                    } else {
                        if ($RuntimeSelection) { $RuntimeSummary = 'Kept the Visual C++ runtime because cleanup preparation failed.' }
                        if ($ModelSelection) { $ModelSummary = @('Kept OCR model cache entries because cleanup preparation failed.') }
                    }
                } finally {
                    if (Test-Path -LiteralPath $Scratch -PathType Container) { Remove-Item -LiteralPath $Scratch -Recurse -Force }
                }
                $Preparation | Add-Member -NotePropertyName tool_removed -NotePropertyValue $true -Force
                Save-DesktopRemovalState -ManifestPath $ManifestPath -Plan $Plan -Preparation $Preparation
            }
            if ($PruneCache -and (($Preparation.virtual_env -eq $true) -or ($Preparation.tool_install -eq $true))) {
                if (Test-Path -LiteralPath $Plan.tool_dir) { throw 'The tool environment remains, so uv cache prune was not run. Installation controls were kept for Retry.' }
                $global:LASTEXITCODE = $null
                & uv cache prune
                if ($LASTEXITCODE -ne 0) { throw 'The app was removed, but uv cache prune failed. Uncheck the cache box and Retry to keep the cache. Installation controls were kept.' }
                $Pruned = $true
            }
            if ($Preparation.finalizer_completed -eq $true) {
                if ($Preparation.suite_removed -eq $true) { $SuiteRemoved = $true }
                Remove-DesktopFinalizerFiles -Preparation $Preparation
            } elseif ($Preparation.base_python -and $Preparation.finalize_script -and $Preparation.plan_path) {
                $global:LASTEXITCODE = $null
                $FinalArgs = @($Preparation.finalize_script, '--execute-plan', $Preparation.plan_path, '--json')
                if (-not $RemoveSuite) { $FinalArgs += '--keep-suite' }
                $FinalOutput = & $Preparation.base_python @FinalArgs
                if ($LASTEXITCODE -ne 0) { throw 'The app was removed but final cleanup failed. Use Retry to finish; installation controls were kept.' }
                if ($RemoveSuite) {
                    $JsonLine = @($FinalOutput) | Where-Object { $_ -like '{*}' } | Select-Object -Last 1
                    if ($JsonLine) {
                        $SuiteResult = $JsonLine | ConvertFrom-Json
                        if ($SuiteResult.suite_cleanup.safe_to_execute) { $SuiteRemoved = $true }
                    }
                }
                $Preparation | Add-Member -NotePropertyName finalizer_completed -NotePropertyValue $true -Force
                if ($SuiteRemoved) { $Preparation | Add-Member -NotePropertyName suite_removed -NotePropertyValue $true -Force }
                Save-DesktopRemovalState -ManifestPath $ManifestPath -Plan $Plan -Preparation $Preparation
                Remove-DesktopFinalizerFiles -Preparation $Preparation
            }
        } finally {
            $env:UV_TOOL_DIR = $OriginalToolDir
            $env:UV_TOOL_BIN_DIR = $OriginalToolBin
            $env:PATH = $OriginalPath
        }
        if (-not $RemoveData -and -not $RemoveModels) {
            foreach ($Retained in @($Preparation.retained_paths)) {
                if ($Retained) { Write-Output "Kept: $Retained" }
            }
        }
    } else {
        Write-Output 'The tool environment is already absent. Shared suite integration was kept because its ownership cannot be checked.'
    }
    $DeletedData = $false
    $SkippedData = @()
    if ($Preparation) { $SkippedData = @(Get-ListedPaths -Preparation $Preparation -Name 'skipped_data_paths') }
    $KeptDuringDelete = New-Object System.Collections.Generic.List[string]
    $DeletedRoots = New-Object System.Collections.Generic.List[string]
    $TrimmedRoots = New-Object System.Collections.Generic.List[string]
    if ($RemoveData) {
        if (-not $Preparation -or $Preparation.prepared -eq $false) {
            Write-Output 'Checked files were kept because the app could not list them.'
        } elseif (-not $Preparation.PSObject.Properties['retained_model_paths']) {
            Write-Output 'App data was kept because setup could not verify the boundaries of the shared model caches.'
        } else {
            $DataPaths = @(Get-ListedPaths -Preparation $Preparation -Name 'data_paths')
            $Protected = @(Get-ListedPaths -Preparation $Preparation -Name 'retained_model_paths') +
                @(Get-ListedPaths -Preparation $Preparation -Name 'model_paths')
            if ($DataPaths.Count -eq 0) {
                Write-Output 'No app data folder was safe to delete. Projects, uploads, and outputs were kept.'
            } else {
                Remove-CheckedDesktopPaths -Paths $DataPaths -InstallRoot $InstallRoot -Protected $Protected -Kept $KeptDuringDelete -Deleted $DeletedRoots -Trimmed $TrimmedRoots
                $DeletedData = $DeletedRoots.Count -gt 0
            }
        }
    }
    $UvSummary = if ($RemoveUv -or $RemoveUvPython -or $RemoveUvCache) {
        Invoke-DesktopUvRemoval -Plan $UvRemovalPlan -RemoveUv:$RemoveUv -RemoveUvPython:$RemoveUvPython -RemoveUvCache:$RemoveUvCache
    }
    Unregister-DesktopUninstallEntry -InstallRoot $InstallRoot
    Remove-DesktopOwnedFiles -Plan $Plan -DeferBootstrapperRemoval:$DeferBootstrapperRemoval
    $PartialData = ($DeletedData -and ($SkippedData.Count -gt 0)) -or ($DeletedData -and ($KeptDuringDelete.Count -gt 0)) -or ($TrimmedRoots.Count -gt 0)
    Write-Output (Get-DesktopRemovalSummary -RemoveData:$DeletedData -RemoveModels:$DeletedModels -PartialData:$PartialData)
    if ($RuntimeSummary) { Write-Output $RuntimeSummary }
    if ($ModelSummary) { Write-Output $ModelSummary }
    if ($UvSummary) { Write-Output $UvSummary }
    foreach ($Skipped in $SkippedData) { Write-Output "Kept because it was not safe to delete: $Skipped" }
    if ($SuiteRemoved) { Write-Output 'The shared pdomain suite registry was removed.' }
    else { Write-Output 'The shared pdomain suite was kept.' }
    if ($Pruned) { Write-Output 'Unused cached Python packages were removed. The next install will take longer.' }
    if (-not $RemoveUv -and -not $RemoveUvPython -and -not $RemoveUvCache) {
        if ($RuntimeSummary) { Write-Output 'uv, its Python, and GPU drivers were kept.' }
        else { Write-Output 'uv, its Python, the Microsoft runtime, and GPU drivers were kept.' }
    } else {
        if (-not $RemoveUv) { Write-Output 'uv was kept.' }
        if (-not $RemoveUvPython) { Write-Output 'uv-managed Python was kept.' }
        if (-not $RuntimeSummary) { Write-Output 'The Microsoft runtime was kept.' }
        Write-Output 'GPU drivers were kept.'
    }
}

function Write-DesktopSuiteStatus {
    $Locations = Get-DesktopInstallLocations
    $Root = $Locations.InstallRoot
    $StatusManifest = Join-Path $Root 'install-manifest.json'
    $Plan = Get-DesktopUninstallPlan -ManifestPath $StatusManifest -InstallRoot $Root -ProgramsRoot $Locations.ProgramsRoot
    $Python = Join-Path $Plan.tool_dir 'Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'The installed app could not be checked, so the shared suite will be kept.' }
    $Runtime = Get-DesktopRuntimeRemovalPackage -ToolDir $Plan.tool_dir
    if ($Runtime) { Write-Output "vc-runtime-eligible $($Runtime.Package.Version)" }
    $Models = Get-DesktopModelRemovalSelection -ToolDir $Plan.tool_dir
    if ($Models) {
        Write-Output 'models-eligible'
        Write-Output "model-cleanup $($Models.token) $(@($Models.paths).Count)"
        foreach ($Path in $Models.paths) { Write-Output "model-path $Path" }
    }
    Write-DesktopUvRemovalOptions
    $OriginalToolDir = $env:UV_TOOL_DIR
    try {
        $env:UV_TOOL_DIR = Split-Path -Parent $Plan.tool_dir
        $global:LASTEXITCODE = $null
        $Output = & $Python -m pdomain_ocr_simple_gui.uninstall_support --suite-status --tool-dir $env:UV_TOOL_DIR --json
        if ($LASTEXITCODE -ne 0) { throw 'The installed app could not be checked, so the shared suite will be kept.' }
        $Status = (($Output | Out-String) | ConvertFrom-Json)
        if ($Status.last_app -eq $true) { Write-Output 'last-app' } else { Write-Output 'suite-stays' }
        $Kind = Get-DesktopCachePruneKind -ToolDir $Plan.tool_dir -Preparation $Plan.removal_state
        if ($Kind.VirtualEnv) { Write-Output 'virtual-env' } else { Write-Output 'not-virtual-env' }
        if ($Kind.ToolInstall) { Write-Output 'tool-install' } else { Write-Output 'not-tool-install' }
    } finally {
        $env:UV_TOOL_DIR = $OriginalToolDir
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    if ($SuiteStatus) { Write-DesktopSuiteStatus; return }
    if (-not $ManifestPath) { $ManifestPath = Join-Path $env:LOCALAPPDATA 'Programs/pdomain-ocr-simple-gui/install-manifest.json' }
    Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes:$Yes -RemoveData:$RemoveData -RemoveModels:$RemoveModels -ModelCleanupToken $ModelCleanupToken -RemoveSuite:$RemoveSuite -PruneCache:$PruneCache -KeepVcRuntime:$KeepVcRuntime -RemoveVcRuntime:$RemoveVcRuntime -RemoveUv:$RemoveUv -RemoveUvPython:$RemoveUvPython -RemoveUvCache:$RemoveUvCache -DeferBootstrapperRemoval:$DeferBootstrapperRemoval
}
