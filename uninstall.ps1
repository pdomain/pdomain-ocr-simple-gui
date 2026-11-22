param(
    [string]$ManifestPath,
    [switch]$Yes,
    [switch]$RemoveData,
    [switch]$RemoveModels,
    [switch]$RemoveSuite,
    [switch]$PruneCache,
    [switch]$KeepVcRuntime,
    [switch]$RemoveUv,
    [switch]$RemoveUvPython,
    [switch]$RemoveUvCache,
    [switch]$SuiteStatus
)
$ErrorActionPreference = 'Stop'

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
    param([Parameter(Mandatory = $true)]$Plan)
    foreach ($Shortcut in $Plan.shortcut_paths) {
        if (Test-Path -LiteralPath $Shortcut) { Remove-Item -LiteralPath $Shortcut -Force }
    }
    foreach ($File in $Plan.owned_files) {
        if ((Split-Path -Leaf $File) -eq 'OCR-Simple-GUI.exe') { continue }
        if (Test-Path -LiteralPath $File) { Remove-Item -LiteralPath $File -Force }
    }
    $Menu = Split-Path -Parent $Plan.shortcut_paths[0]
    if ((Test-Path -LiteralPath $Menu) -and @(Get-ChildItem -LiteralPath $Menu -Force).Count -eq 0) { Remove-Item -LiteralPath $Menu }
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
        return "OCR Simple GUI was removed. This app's projects, uploads, outputs, settings, and downloaded OCR models were deleted."
    }
    if ($RemoveData) {
        return "OCR Simple GUI was removed. This app's projects, uploads, outputs, and settings were deleted. Downloaded OCR models were kept."
    }
    if ($RemoveModels) {
        return 'OCR Simple GUI was removed. Downloaded OCR models were deleted. Projects, scans, and outputs were kept.'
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

function Invoke-VcRuntimeUninstall {
    $Keys = @(
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall'
        'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'
    )
    $Entries = @($Keys | Where-Object { Test-Path -LiteralPath $_ } |
        ForEach-Object { Get-ItemProperty -Path "$_\*" } |
        Where-Object {
            $_.Publisher -eq 'Microsoft Corporation' -and
            $_.DisplayName -match '^Microsoft Visual C\+\+ (2015(?:-20\d{2})?|v14) Redistributable \(x64\)( - 14\.[\d.]+)?$'
        })
    if ($Entries.Count -eq 0) {
        Write-Output 'No registered Microsoft Visual C++ v14 Redistributable (x64) was found.'
        return
    }
    if ($Entries.Count -ne 1) { throw 'Multiple Microsoft Visual C++ x64 redistributables were found. Use Windows Installed apps to select the package to remove.' }
    $Entry = $Entries[0]
    $Path = $Entry.BundleCachePath
    $Cache = Join-Path ([Environment]::GetFolderPath([Environment+SpecialFolder]::CommonApplicationData)) 'Package Cache'
    $Expected = Join-Path (Join-Path $Cache $Entry.PSChildName) 'VC_redist.x64.exe'
    if ($Entry.PSChildName -notmatch '^\{[0-9a-f-]{36}\}$' -or $Path -ne $Expected -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw 'The cached Microsoft Visual C++ x64 uninstaller is unavailable. Use Windows Installed apps to remove the package.'
    }
    Assert-PlainPath -Path $Path
    $Lock = [IO.File]::OpenRead($Path)
    try {
        $Signature = Get-AuthenticodeSignature -LiteralPath $Path
        if ($Signature.Status -ne 'Valid' -or $Signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)O=Microsoft Corporation(?:,|$)') {
            throw 'The cached Visual C++ uninstaller does not have a valid Microsoft signature.'
        }
        Write-Host 'Windows may ask for administrator permission to remove the shared Microsoft Visual C++ Redistributable (x64).'
        $Process = Start-Process -FilePath $Path -ArgumentList '/uninstall /passive /norestart' -Verb RunAs -Wait -PassThru
    } finally {
        $Lock.Dispose()
    }
    switch ($Process.ExitCode) {
        0 { Write-Output 'The Microsoft Visual C++ Redistributable (x64) was removed.' }
        3010 { Write-Output 'The Microsoft Visual C++ Redistributable (x64) was removed. Windows requires a restart to finish.' }
        default { throw "Microsoft Visual C++ x64 removal returned exit code $($Process.ExitCode)." }
    }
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
        [switch]$RemoveSuite,
        [switch]$PruneCache,
        [switch]$KeepVcRuntime,
        [switch]$RemoveUv,
        [switch]$RemoveUvPython,
        [switch]$RemoveUvCache
    )
    $Locations = Get-DesktopInstallLocations
    $InstallRoot = $Locations.InstallRoot
    $ProgramsRoot = $Locations.ProgramsRoot
    if (-not $ProgramsRoot) { throw 'The Windows Start menu location is unavailable.' }
    $Plan = Get-DesktopUninstallPlan -ManifestPath $ManifestPath -InstallRoot $InstallRoot -ProgramsRoot $ProgramsRoot
    if (-not $Yes) {
        $Prompt = 'Remove OCR Simple GUI? Projects, scans, outputs, and model caches will be kept.'
        if ($RemoveData -and $RemoveModels) {
            $Prompt = "Remove OCR Simple GUI and delete this app's data files, settings, and downloaded OCR models?"
        } elseif ($RemoveData) {
            $Prompt = "Remove OCR Simple GUI and delete this app's data files and settings? Downloaded OCR models will be kept."
        } elseif ($RemoveModels) {
            $Prompt = 'Remove OCR Simple GUI and delete downloaded OCR models? Projects, scans, and outputs will be kept.'
        }
        $Prompt += ' GPU drivers will be kept.'
        if (-not $KeepVcRuntime) {
            $Prompt += ' ' + (Get-DesktopDependencyWarning -Name 'the shared Microsoft Visual C++ Redistributable (x64)' -Origin $Plan.dependencies.vc_runtime)
        } else {
            $Prompt += ' The Microsoft runtime will be kept.'
        }
        if ($RemoveUv) { $Prompt += ' ' + (Get-DesktopDependencyWarning -Name 'uv' -Origin $Plan.dependencies.uv) }
        if ($RemoveUvPython) { $Prompt += ' This removes all uv-managed Python installations. Other tools and projects may use them.' }
        if ($RemoveUvCache) { $Prompt += ' The entire shared uv package cache will be cleared. Other tools may need to download packages again.' }
        if ($PruneCache) { $Prompt += ' Pruning the uv Python library cache makes the next install take longer.' }
        $Answer = Read-Host "$Prompt Type REMOVE to continue"
        if ($Answer -cne 'REMOVE') { throw 'Uninstall cancelled. Nothing was removed.' }
    }
    $UvRemovalPlan = if ($RemoveUv -or $RemoveUvPython -or $RemoveUvCache) {
        Get-DesktopUvRemovalPlan -RemoveUv:$RemoveUv -RemoveUvPython:$RemoveUvPython -RemoveUvCache:$RemoveUvCache
    }
    $Python = Join-Path $Plan.tool_dir 'Scripts/python.exe'
    $Preparation = $Plan.removal_state
    $SuiteRemoved = $false
    $Pruned = $false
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
                if (Test-Path -LiteralPath $Plan.tool_dir) {
                    $global:LASTEXITCODE = $null
                    & uv tool uninstall pdomain-ocr-simple-gui
                    if ($LASTEXITCODE -ne 0) { throw "uv tool uninstall failed (exit $LASTEXITCODE). Installation controls were kept for Retry." }
                }
                if (Test-Path -LiteralPath $Plan.tool_dir) { throw 'The tool environment remains after uv removal. Installation controls were kept for Retry.' }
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
    $DeletedModels = $false
    $SkippedData = @()
    if ($Preparation) { $SkippedData = @(Get-ListedPaths -Preparation $Preparation -Name 'skipped_data_paths') }
    $KeptDuringDelete = New-Object System.Collections.Generic.List[string]
    $DeletedRoots = New-Object System.Collections.Generic.List[string]
    $TrimmedRoots = New-Object System.Collections.Generic.List[string]
    if ($RemoveData -or $RemoveModels) {
        if (-not $Preparation -or $Preparation.prepared -eq $false) {
            Write-Output 'Checked files were kept because the app could not list them.'
        } else {
            if ($RemoveData) {
                $DataPaths = @(Get-ListedPaths -Preparation $Preparation -Name 'data_paths')
                $Protected = @()
                if (-not $RemoveModels) { $Protected = @(Get-ListedPaths -Preparation $Preparation -Name 'model_paths') }
                if ($DataPaths.Count -eq 0) {
                    Write-Output "No app data folder was safe to delete. Projects, uploads, and outputs were kept."
                } else {
                    Remove-CheckedDesktopPaths -Paths $DataPaths -InstallRoot $InstallRoot -Protected $Protected -Kept $KeptDuringDelete -Deleted $DeletedRoots -Trimmed $TrimmedRoots
                    $DeletedData = $DeletedRoots.Count -gt 0
                }
            }
            if ($RemoveModels) {
                $ModelPaths = @(Get-ListedPaths -Preparation $Preparation -Name 'model_paths')
                $DeletedModelRoots = New-Object System.Collections.Generic.List[string]
                if ($ModelPaths.Count -eq 0) {
                    Write-Output 'No OCR model folder was safe to delete. Downloaded models were kept.'
                } else {
                    Remove-CheckedDesktopPaths -Paths $ModelPaths -InstallRoot $InstallRoot -Kept $KeptDuringDelete -Deleted $DeletedModelRoots
                    $DeletedModels = $DeletedModelRoots.Count -gt 0
                }
            }
        }
    }
    $RuntimeSummary = if (-not $KeepVcRuntime) { Invoke-VcRuntimeUninstall }
    $UvSummary = if ($RemoveUv -or $RemoveUvPython -or $RemoveUvCache) {
        Invoke-DesktopUvRemoval -Plan $UvRemovalPlan -RemoveUv:$RemoveUv -RemoveUvPython:$RemoveUvPython -RemoveUvCache:$RemoveUvCache
    }
    Unregister-DesktopUninstallEntry -InstallRoot $InstallRoot
    Remove-DesktopOwnedFiles -Plan $Plan
    $PartialData = ($DeletedData -and ($SkippedData.Count -gt 0)) -or ($DeletedData -and ($KeptDuringDelete.Count -gt 0)) -or ($TrimmedRoots.Count -gt 0)
    Write-Output (Get-DesktopRemovalSummary -RemoveData:$DeletedData -RemoveModels:$DeletedModels -PartialData:$PartialData)
    if ($RuntimeSummary) { Write-Output $RuntimeSummary }
    if ($UvSummary) { Write-Output $UvSummary }
    foreach ($Skipped in $SkippedData) { Write-Output "Kept because it was not safe to delete: $Skipped" }
    if ($SuiteRemoved) { Write-Output 'The shared pdomain suite registry was removed.' }
    else { Write-Output 'The shared pdomain suite was kept.' }
    if ($Pruned) { Write-Output 'Unused cached Python packages were removed. The next install will take longer.' }
    if (-not $RemoveUv -and -not $RemoveUvPython -and -not $RemoveUvCache) {
        if (-not $KeepVcRuntime) { Write-Output 'uv, its Python, and GPU drivers were kept.' }
        else { Write-Output 'uv, its Python, the Microsoft runtime, and GPU drivers were kept.' }
    } else {
        if (-not $RemoveUv) { Write-Output 'uv was kept.' }
        if (-not $RemoveUvPython) { Write-Output 'uv-managed Python was kept.' }
        if ($KeepVcRuntime) { Write-Output 'The Microsoft runtime was kept.' }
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
    Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes:$Yes -RemoveData:$RemoveData -RemoveModels:$RemoveModels -RemoveSuite:$RemoveSuite -PruneCache:$PruneCache -KeepVcRuntime:$KeepVcRuntime -RemoveUv:$RemoveUv -RemoveUvPython:$RemoveUvPython -RemoveUvCache:$RemoveUvCache
}
