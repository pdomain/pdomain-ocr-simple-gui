$ErrorActionPreference = 'Stop'
$Repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
. (Join-Path $Repo 'uninstall.ps1')
function Invoke-VcRuntimeUninstall { }
# This fixture uses text files in place of Python. test-model-cleanup.ps1 exercises registry selection with real Python.
function Get-DesktopModelRemovalSelection { }
$Scratch = Join-Path ([IO.Path]::GetTempPath()) ('pdomain-uninstall-test-' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $Scratch
Set-Content -LiteralPath (Join-Path $Scratch '.nobackup') -Value ''
$InstallRoot = Join-Path $Scratch 'Programs/pdomain-ocr-simple-gui'
$ProgramsRoot = Join-Path $Scratch 'Menu'
$null = New-Item -ItemType Directory -Path $InstallRoot, $ProgramsRoot
$ManifestPath = Join-Path $InstallRoot 'install-manifest.json'
$ToolDir = Join-Path $Scratch 'tools/pdomain-ocr-simple-gui'
$Manifest = @{
    schema_version = 1; app_id = 'pdomain-ocr-simple-gui'; install_root = $InstallRoot
    tool_dir = $ToolDir; tool_bin = (Join-Path $Scratch 'bin')
    owned_files = @('OCR-Simple-GUI.exe', 'uninstall.ps1', 'launch.json', 'install-manifest.json') | ForEach-Object { Join-Path $InstallRoot $_ }
    shortcut_paths = @('OCR Simple GUI.lnk', 'Uninstall OCR Simple GUI.lnk') | ForEach-Object { Join-Path (Join-Path $ProgramsRoot 'OCR Simple GUI') $_ }
}
try {
    $Manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ManifestPath
    $Plan = Get-DesktopUninstallPlan -ManifestPath $ManifestPath -InstallRoot $InstallRoot -ProgramsRoot $ProgramsRoot
    if ($Plan.owned_files.Count -ne 4) { throw 'Valid manifest rejected.' }
    $Manifest.owned_files += (Join-Path $Scratch 'unrelated.txt')
    $Manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ManifestPath
    $Rejected = $false
    try { $null = Get-DesktopUninstallPlan -ManifestPath $ManifestPath -InstallRoot $InstallRoot -ProgramsRoot $ProgramsRoot } catch { $Rejected = $true }
    if (-not $Rejected) { throw 'Arbitrary owned path accepted.' }
    $Manifest.owned_files = @($Manifest.owned_files | Select-Object -First 4)
    $Manifest.shortcut_paths[0] = Join-Path $ProgramsRoot 'unrelated.lnk'
    $Manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ManifestPath
    $Rejected = $false
    try { $null = Get-DesktopUninstallPlan -ManifestPath $ManifestPath -InstallRoot $InstallRoot -ProgramsRoot $ProgramsRoot } catch { $Rejected = $true }
    if (-not $Rejected) { throw 'Arbitrary shortcut path accepted.' }
    $Manifest.shortcut_paths = @('OCR Simple GUI.lnk', 'Uninstall OCR Simple GUI.lnk') | ForEach-Object { Join-Path (Join-Path $ProgramsRoot 'OCR Simple GUI') $_ }
    $Manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ManifestPath
    foreach ($File in @($Manifest.owned_files | Where-Object { $_ -ne $ManifestPath })) { Set-Content -LiteralPath $File -Value 'owned' }
    $Unrelated = Join-Path $InstallRoot 'keep-my-file.txt'
    Set-Content -LiteralPath $Unrelated -Value 'unrelated'
    function Get-DesktopInstallLocations { return @{ InstallRoot = $InstallRoot; ProgramsRoot = $ProgramsRoot } }
    function Read-Host { return 'cancel' }
    $Rejected = $false
    try { Invoke-DesktopUninstall -ManifestPath $ManifestPath } catch { $Rejected = $true }
    if (-not $Rejected -or -not (Test-Path -LiteralPath $ManifestPath)) { throw 'Cancellation changed the installation.' }
    $null = New-Item -ItemType Directory -Path (Join-Path $ToolDir 'Scripts') -Force
    Set-Content -LiteralPath (Join-Path $ToolDir 'Scripts/python.exe') -Value 'placeholder'
    function Invoke-DesktopPreparation { throw 'Active work must refuse removal.' }
    $Rejected = $false
    try { Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes } catch { $Rejected = $true }
    if (-not $Rejected -or -not (Test-Path -LiteralPath $ManifestPath)) { throw 'Preparation refusal removed installation controls.' }
    $global:PreparationSawToolDirs = $false
    function Invoke-DesktopPreparation {
        if ($env:UV_TOOL_DIR -ne (Split-Path -Parent $ToolDir) -or $env:UV_TOOL_BIN_DIR -ne $Manifest.tool_bin) { throw 'Preparation inventoried the wrong environment.' }
        $global:PreparationSawToolDirs = $true
        return [pscustomobject]@{ prepared = $true; retained_paths = @('original-scans') }
    }
    function uv {
        if ($env:UV_TOOL_DIR -ne (Split-Path -Parent $ToolDir) -or $env:UV_TOOL_BIN_DIR -ne $Manifest.tool_bin) { throw 'uv targeted the wrong environment.' }
        $global:LASTEXITCODE = 17
    }
    $Rejected = $false
    try { Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes } catch { $Rejected = $true }
    if (-not $Rejected -or -not (Test-Path -LiteralPath $ManifestPath) -or -not (Test-Path -LiteralPath (Join-Path $InstallRoot 'uninstall.ps1'))) { throw 'uv failure removed retry controls.' }
    if (-not $global:PreparationSawToolDirs) { throw 'Preparation did not receive the manifest tool inventory.' }
    function uv { $global:LASTEXITCODE = 0 }
    $Rejected = $false
    try { Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes } catch { $Rejected = $true }
    if (-not $Rejected -or -not (Test-Path -LiteralPath $ManifestPath) -or -not (Test-Path -LiteralPath $ToolDir)) { throw 'False uv success discarded recovery controls while the tool remained.' }
    Remove-Item -LiteralPath $ToolDir -Recurse -Force
    $script:RuntimeRemovalCalls = 0
    function Invoke-VcRuntimeUninstall { $script:RuntimeRemovalCalls++; throw 'Runtime removal cancelled.' }
    $Messages = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -DeferBootstrapperRemoval | Out-String
    if ($script:RuntimeRemovalCalls -ne 0 -or $Messages -notlike '*Microsoft runtime*kept*') { throw 'Default removal must keep the runtime.' }
    if ((Test-Path -LiteralPath $ManifestPath) -or -not (Test-Path -LiteralPath $Unrelated) -or -not (Test-Path -LiteralPath (Join-Path $InstallRoot 'OCR-Simple-GUI.exe'))) { throw 'Already-removed cleanup did not preserve unrelated files and the executing wrapper.' }
    $Manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ManifestPath
    function Invoke-VcRuntimeUninstall { $script:RuntimeRemovalCalls++; Write-Output 'Runtime removed.' }
    $Messages = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -RemoveVcRuntime | Out-String
    if ($script:RuntimeRemovalCalls -ne 0 -or $Messages -notlike '*could not confirm exclusive ownership*' -or (Test-Path -LiteralPath $ManifestPath)) {
        throw 'Explicit removal must preserve an unverified runtime and still finish app cleanup.'
    }
    function Get-DesktopUvLocations {
        return @{
            Bin = Join-Path $Scratch 'uv-bin'
            LegacyBin = Join-Path $Scratch 'legacy-uv-bin'
            Python = Join-Path $Scratch 'managed-python'
            Cache = Join-Path $Scratch 'uv-cache'
        }
    }
    $UvLocations = Get-DesktopUvLocations
    $null = New-Item -ItemType Directory -Path $UvLocations.Bin, $UvLocations.LegacyBin, $UvLocations.Python, $UvLocations.Cache
    foreach ($Folder in @($UvLocations.Bin, $UvLocations.LegacyBin)) {
        foreach ($Name in @('uv.exe', 'uvx.exe', 'uvw.exe', 'other.exe')) {
            Set-Content -LiteralPath (Join-Path $Folder $Name) -Value 'fixture'
        }
    }
    $OriginalPath = $env:PATH
    $OriginalCache = $env:UV_CACHE_DIR
    $OriginalManagedPython = $env:UV_PYTHON_INSTALL_DIR
    try {
        $env:PATH = $UvLocations.Bin
        $env:UV_CACHE_DIR = $null
        $env:UV_PYTHON_INSTALL_DIR = $null
        $Options = @(Write-DesktopUvRemovalOptions)
        if ('uv-removal-eligible' -notin $Options -or 'uv-python-removal-eligible' -notin $Options -or
            'uv-cache-removal-eligible' -notin $Options) { throw 'Standard existing uv locations were not offered.' }
        $env:UV_CACHE_DIR = Join-Path $Scratch 'custom-cache'
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $Scratch 'custom-python'
        $Options = @(Write-DesktopUvRemovalOptions)
        if ($Options.Count -ne 1 -or $Options[0] -cne 'uv-removal-eligible') {
            throw 'A custom uv location blocked unrelated cleanup or was wrongly offered.'
        }
        $Rejected = $false
        try { $null = Get-DesktopUvRemovalPlan -RemoveUvCache } catch { $Rejected = $_.Exception.Message -like '*custom cache*' }
        if (-not $Rejected) { throw 'Custom cache path was accepted for automatic cleanup.' }
        $env:UV_CACHE_DIR = $null
        $UvPlan = Get-DesktopUvRemovalPlan -RemoveUv
        $null = Invoke-DesktopUvRemoval -Plan $UvPlan -RemoveUv
        if (@(Get-ChildItem -LiteralPath $UvLocations.Bin).Count -ne 1 -or
            -not (Test-Path -LiteralPath (Join-Path $UvLocations.Bin 'other.exe')) -or
            -not (Test-Path -LiteralPath (Join-Path $UvLocations.LegacyBin 'uv.exe')) -or
            -not (Test-Path -LiteralPath $UvLocations.Python) -or
            -not (Test-Path -LiteralPath $UvLocations.Cache)) {
            throw 'Removing the active uv executable changed another installation, Python, or cache.'
        }
    } finally {
        $env:PATH = $OriginalPath
        $env:UV_CACHE_DIR = $OriginalCache
        $env:UV_PYTHON_INSTALL_DIR = $OriginalManagedPython
    }
    $Manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ManifestPath
    $script:SharedRemovalCalls = 0
    function Invoke-DesktopUvRemoval {
        param($Plan, [switch]$RemoveUv, [switch]$RemoveUvPython, [switch]$RemoveUvCache)
        $script:SharedRemovalCalls++
        if ($RemoveUv -or $RemoveUvPython -or -not $RemoveUvCache) { throw 'Unselected uv components were selected for removal.' }
        if ($Plan.Cache -ne $UvLocations.Cache) { throw 'The planned cache was not forwarded.' }
        if ($script:SharedRemovalCalls -eq 1) { throw 'Cache removal failed.' }
        Write-Output 'The uv package cache was cleared.'
    }
    $Rejected = $false
    function Get-DesktopUvRemovalPlan { return @{ Cache = $UvLocations.Cache } }
    try { Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -KeepVcRuntime -RemoveUvCache } catch { $Rejected = $true }
    if (-not $Rejected -or $script:SharedRemovalCalls -ne 1 -or -not (Test-Path -LiteralPath $ManifestPath)) {
        throw 'Shared component removal failure did not preserve retry controls.'
    }
    $Messages = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -KeepVcRuntime -RemoveUvCache | Out-String
    if ($script:SharedRemovalCalls -ne 2 -or $Messages -notlike '*uv package cache was cleared*' -or (Test-Path -LiteralPath $ManifestPath)) {
        throw 'Selected cache removal did not finish app cleanup.'
    }
    $null = New-Item -ItemType Directory -Force -Path (Join-Path $ToolDir 'Scripts')
    Set-Content -LiteralPath (Join-Path $ToolDir 'Scripts/python.exe') -Value ''
    $Manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ManifestPath
    $script:PreparationCalls = 0
    $script:FinalizerCalls = 0
    $script:FailFinalization = $true
    function Invoke-DesktopPreparation {
        param([string]$Python)
        $script:PreparationCalls++
        return [pscustomobject]@{prepared=$true; base_python='Fake-BasePython'; finalize_script='ignored.py'; plan_path='ignored.plan'; retained_paths=@()}
    }
    function Fake-BasePython {
        $script:FinalizerCalls++
        Write-Output '{"operation_token":"private-finalization-token"}'
        $global:LASTEXITCODE = if ($script:FailFinalization) { 1 } else { 0 }
    }
    function uv {
        Remove-Item -LiteralPath $ToolDir -Recurse -Force
        $global:LASTEXITCODE = 0
    }
    $Rejected = $false
    try { Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes } catch { $Rejected = $true }
    if (-not $Rejected -or -not (Test-Path -LiteralPath $ManifestPath)) { throw 'Finalizer failure discarded retry controls.' }
    $script:FailFinalization = $false
    $Messages = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes
    if (($Messages | Out-String).Contains('private-finalization-token')) { throw 'Private finalizer details leaked into user-facing output.' }
    if ($script:PreparationCalls -ne 1 -or $script:FinalizerCalls -ne 2 -or (Test-Path -LiteralPath $ManifestPath)) { throw 'Retry did not resume finalization after tool removal.' }
    Write-Output 'Uninstall ownership, cancellation, preparation refusal, uv failure, finalizer retry and already-removed tests passed.'

    $SafeData = Join-Path $Scratch 'safe-app-data'
    $SafeModel = Join-Path $Scratch 'safe-models'
    $Shared = Join-Path $Scratch 'shared-download'
    $Marker = Join-Path $Scratch 'marker-dir'
    $null = New-Item -ItemType Directory -Force -Path $SafeData, $SafeModel, $Shared, $Marker
    Set-Content -LiteralPath (Join-Path $SafeData 'page.txt') -Value 'scan'
    Set-Content -LiteralPath (Join-Path $SafeModel 'weights.pt') -Value 'model'
    Set-Content -LiteralPath (Join-Path $Shared 'other.bin') -Value 'keep'
    $Rejected = $false
    try { Assert-SafeDesktopRemovalTarget -Path ([IO.Path]::GetPathRoot($Scratch)) -InstallRoot $InstallRoot } catch { $Rejected = $true }
    if (-not $Rejected) { throw 'Drive root was accepted for deletion.' }
    $ProfilePath = if ($env:USERPROFILE) { $env:USERPROFILE } else { $env:HOME }
    $Rejected = $false
    try { Assert-SafeDesktopRemovalTarget -Path $ProfilePath -InstallRoot $InstallRoot } catch { $Rejected = $true }
    if (-not $Rejected) { throw 'User profile was accepted for deletion.' }
    $Rejected = $false
    try { Assert-SafeDesktopRemovalTarget -Path (Join-Path $ProfilePath 'Documents') -InstallRoot $InstallRoot } catch { $Rejected = $true }
    if (-not $Rejected) { throw 'Documents was accepted for deletion.' }
    $Rejected = $false
    try { Assert-SafeDesktopRemovalTarget -Path $InstallRoot -InstallRoot $InstallRoot } catch { $Rejected = $true }
    if (-not $Rejected) { throw 'Install directory was accepted for deletion.' }
    $Link = Join-Path $Scratch 'linked-data'
    $null = New-Item -ItemType SymbolicLink -Path $Link -Target $SafeData
    $Rejected = $false
    try { Assert-SafeDesktopRemovalTarget -Path $Link -InstallRoot $InstallRoot } catch { $Rejected = $true }
    if (-not $Rejected) { throw 'Linked data folder was accepted for deletion.' }
    $Tree = Join-Path $Scratch 'tree-with-link'
    $Outside = Join-Path $Scratch 'outside-target'
    $null = New-Item -ItemType Directory -Force -Path $Tree, $Outside
    Set-Content -LiteralPath (Join-Path $Tree 'page.txt') -Value 'scan'
    Set-Content -LiteralPath (Join-Path $Outside 'secret.txt') -Value 'keep'
    $null = New-Item -ItemType SymbolicLink -Path (Join-Path $Tree 'jump') -Target $Outside
    $LinkMessages = Remove-CheckedDesktopPaths -Paths @($Tree) -InstallRoot $InstallRoot | Out-String
    if ($LinkMessages -notlike '*Kept because it contains a link*' -or -not (Test-Path -LiteralPath (Join-Path $Outside 'secret.txt')) -or -not (Test-Path -LiteralPath (Join-Path $Tree 'page.txt'))) {
        throw 'A link inside app data was followed or the parent was deleted.'
    }
    Assert-SafeDesktopRemovalTarget -Path $SafeData -InstallRoot $InstallRoot
    Assert-SafeDesktopRemovalTarget -Path ($InstallRoot + '-extra') -InstallRoot $InstallRoot
    $Rejected = $false
    try { Remove-CheckedDesktopPaths -Paths @([IO.Path]::GetPathRoot($Scratch), $Marker) -InstallRoot $InstallRoot } catch { $Rejected = $true }
    if (-not $Rejected -or -not (Test-Path -LiteralPath $Marker)) { throw 'An unsafe path deleted another folder.' }
    if (Test-DesktopUninstallRegistry) { throw 'HKCU is present, so this test will not write the uninstall registry.' }
    Register-DesktopUninstallEntry -InstallRoot $InstallRoot -Executable (Join-Path $InstallRoot 'OCR-Simple-GUI.exe')
    Unregister-DesktopUninstallEntry -InstallRoot $InstallRoot

    function Reset-RemovalFixture {
        $null = New-Item -ItemType Directory -Force -Path $InstallRoot, (Join-Path $ToolDir 'Scripts'), (Join-Path $ProgramsRoot 'OCR Simple GUI')
        foreach ($Name in @('OCR-Simple-GUI.exe', 'uninstall.ps1', 'launch.json')) {
            Set-Content -LiteralPath (Join-Path $InstallRoot $Name) -Value 'owned'
        }
        Set-Content -LiteralPath (Join-Path $ToolDir 'Scripts/python.exe') -Value 'python'
        $Manifest.Remove('removal_state')
        $Manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ManifestPath
    }
    $script:UvArgs = @()
    $script:PruneExit = 0
    function uv {
        $command = $args -join ' '
        $script:UvArgs += $command
        if ($command -like 'tool uninstall*') {
            if (Test-Path -LiteralPath (Join-Path $ToolDir 'pyvenv.cfg')) {
                $Saved = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
                if ($Saved.removal_state.virtual_env -ne $true) { throw 'virtual_env was not saved before the virtual environment was removed.' }
            }
            if (Test-Path -LiteralPath (Join-Path $ToolDir 'uv-receipt.toml')) {
                $Saved = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
                if ($Saved.removal_state.tool_install -ne $true) { throw 'tool_install was not saved before the tool install was removed.' }
            }
            if (Test-Path -LiteralPath $ToolDir) { Remove-Item -LiteralPath $ToolDir -Recurse -Force }
        }
        if ($command -eq 'cache prune') { $global:LASTEXITCODE = $script:PruneExit; return }
        $global:LASTEXITCODE = 0
    }
    Reset-RemovalFixture
    $null = New-Item -ItemType Directory -Force -Path $SafeData, $SafeModel
    function Invoke-DesktopPreparation {
        return [pscustomobject]@{
            prepared = $true
            retained_paths = @($SafeData)
            data_paths = @($SafeData)
            retained_model_paths = @($SafeModel)
        }
    }
    Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes
    if (-not (Test-Path -LiteralPath $SafeData) -or -not (Test-Path -LiteralPath $SafeModel) -or -not (Test-Path -LiteralPath $Shared)) {
        throw 'Default removal deleted optional data or models.'
    }
    if ((Test-Path -LiteralPath (Join-Path $InstallRoot 'OCR-Simple-GUI.exe')) -or -not (Test-Path -LiteralPath $Unrelated)) {
        throw 'Standalone removal must delete the owned executable and preserve unrelated files.'
    }
    Remove-Item -LiteralPath $Unrelated
    Reset-RemovalFixture
    Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -RemoveData
    if ((Test-Path -LiteralPath $SafeData) -or -not (Test-Path -LiteralPath $SafeModel) -or -not (Test-Path -LiteralPath $Shared)) {
        throw 'Data removal was not limited to data_paths.'
    }
    if (Test-Path -LiteralPath $InstallRoot) { throw 'Standalone removal left an empty owned installation directory.' }
    # The summary above is checked on the next removal. Re-read the data sentence from a fresh run.
    Reset-RemovalFixture
    $null = New-Item -ItemType Directory -Force -Path $SafeData
    $DataMessages = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -RemoveData
    if (-not (($DataMessages | Out-String).Contains('outputs, and settings were deleted'))) {
        throw 'Data removal did not say that settings were deleted.'
    }
    Reset-RemovalFixture
    $null = New-Item -ItemType Directory -Force -Path $SafeData
    Set-Content -LiteralPath (Join-Path $SafeData 'page.txt') -Value 'scan'
    $Messages = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -RemoveModels
    if (-not (Test-Path -LiteralPath $SafeModel) -or -not (Test-Path -LiteralPath $SafeData) -or -not (Test-Path -LiteralPath $Shared)) {
        throw 'Model removal deleted a cache folder without tracked ownership.'
    }
    if (($Messages | Out-String) -notlike '*No verified model cache entries*') {
        throw 'Model removal did not explain why unverified files stayed.'
    }
    Reset-RemovalFixture
    $Rejected = $false
    try { Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -PruneCache -RemoveUvCache }
    catch { $Rejected = $_.Exception.Message -like '*choose either*' }
    if (-not $Rejected -or -not (Test-Path -LiteralPath $ManifestPath) -or -not (Test-Path -LiteralPath $ToolDir)) {
        throw 'Combining full and partial uv cache cleanup must stop before removing the app.'
    }
    $script:SuiteArgs = @()
    function Invoke-DesktopPreparation {
        return [pscustomobject]@{
            prepared = $true
            base_python = 'Fake-SuitePython'
            finalize_script = 'finalize.py'
            plan_path = 'plan.json'
            retained_paths = @()
            data_paths = @()
            model_paths = @()
            retained_model_paths = @()
        }
    }
    function Fake-SuitePython {
        $script:SuiteArgs = @($args)
        Write-Output '{"prepared":false,"suite_cleanup":{"safe_to_execute":true}}'
        $global:LASTEXITCODE = 0
    }
    Reset-RemovalFixture
    $Kept = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes
    if (($script:SuiteArgs -notcontains '--keep-suite') -or (($Kept | Out-String) -notlike '*shared pdomain suite was kept*')) {
        throw 'Default removal did not keep the shared suite.'
    }
    Reset-RemovalFixture
    $Removed = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -RemoveSuite
    if ($script:SuiteArgs -contains '--keep-suite') { throw 'Suite removal asked the finalizer to keep the suite.' }
    if (($Removed | Out-String) -notlike '*shared pdomain suite registry was removed*') {
        throw 'Suite removal did not report that the registry was removed.'
    }
    if (@($script:UvArgs | Where-Object { $_ -eq 'cache prune' }).Count -ne 0) {
        throw 'Default removal ran uv cache prune.'
    }
    Reset-RemovalFixture
    Set-Content -LiteralPath (Join-Path $ToolDir 'pyvenv.cfg') -Value "home = test`n"
    $script:UvArgs = @()
    $Virtual = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -PruneCache
    if (@($script:UvArgs) -notcontains 'cache prune' -or (($Virtual | Out-String) -notlike '*next install will take longer*')) {
        throw 'A virtual environment did not offer uv cache prune.'
    }
    Reset-RemovalFixture
    Set-Content -LiteralPath (Join-Path $ToolDir 'uv-receipt.toml') -Value "name = `"pdomain-ocr-simple-gui`"`n"
    $script:UvArgs = @()
    $ToolInstall = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -PruneCache
    if (@($script:UvArgs) -notcontains 'cache prune' -or (($ToolInstall | Out-String) -notlike '*next install will take longer*')) {
        throw 'A uv tool install did not offer uv cache prune.'
    }
    Reset-RemovalFixture
    Set-Content -LiteralPath (Join-Path $ToolDir 'pyvenv.cfg') -Value "home = test`n"
    Set-Content -LiteralPath (Join-Path $ToolDir 'uv-receipt.toml') -Value "name = `"pdomain-ocr-simple-gui`"`n"
    $script:UvArgs = @()
    $Both = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -PruneCache
    if (@($script:UvArgs | Where-Object { $_ -eq 'cache prune' }).Count -ne 1 -or (($Both | Out-String) -notlike '*next install will take longer*')) {
        throw 'A uv tool install that is also a virtual environment pruned the cache more than once.'
    }
    Reset-RemovalFixture
    $script:UvArgs = @()
    $Rejected = $false
    try { Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -PruneCache } catch { $Rejected = $true }
    if (-not $Rejected -or -not (Test-Path -LiteralPath $ManifestPath) -or -not (Test-Path -LiteralPath $ToolDir) -or (@($script:UvArgs) -contains 'cache prune')) {
        throw 'Prune ran for an install that is neither a virtual environment nor a uv tool install.'
    }
    Reset-RemovalFixture
    Set-Content -LiteralPath (Join-Path $ToolDir 'pyvenv.cfg') -Value "home = test`n"
    $script:PruneExit = 2
    $script:UvArgs = @()
    $Rejected = $false
    try { Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -PruneCache } catch { $Rejected = $true }
    if (-not $Rejected -or -not (Test-Path -LiteralPath $ManifestPath) -or (Test-Path -LiteralPath $ToolDir)) {
        throw 'A failed uv cache prune removed the installation controls or left the tool environment.'
    }
    $script:PruneExit = 0
    $State = [ordered]@{
        prepared = $true
        tool_removed = $true
        finalizer_completed = $true
        suite_removed = $false
        base_python = 'Fake-SuitePython'
        finalize_script = 'missing.py'
        plan_path = 'missing.json'
        retained_paths = @()
        data_paths = @($SafeData)
        model_paths = @()
        retained_model_paths = @()
        virtual_env = $true
    }
    $Manifest.removal_state = $State
    if (Test-Path -LiteralPath $ToolDir) { Remove-Item -LiteralPath $ToolDir -Recurse -Force }
    $null = New-Item -ItemType Directory -Force -Path $InstallRoot, (Join-Path $ProgramsRoot 'OCR Simple GUI')
    foreach ($Name in @('OCR-Simple-GUI.exe', 'uninstall.ps1', 'launch.json')) {
        Set-Content -LiteralPath (Join-Path $InstallRoot $Name) -Value 'owned'
    }
    $null = New-Item -ItemType Directory -Force -Path $SafeData
    $Manifest | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $ManifestPath
    $script:SuiteArgs = @()
    $Resumed = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -RemoveData
    if ($script:SuiteArgs.Count -ne 0 -or (Test-Path -LiteralPath $SafeData)) {
        throw 'Retry after finalization called the finalizer again or left app data.'
    }
    if (($Resumed | Out-String) -notlike '*were deleted*') { throw 'Retry did not finish the remaining data deletion.' }
    Reset-RemovalFixture
    $SharedCache = Join-Path $Scratch 'shared-cache'
    $ProtectedData = Join-Path $SharedCache 'gui-config'
    $SeparateData = Join-Path $Scratch 'gui-output'
    $null = New-Item -ItemType Directory -Force -Path $ProtectedData, $SeparateData
    $ProtectedFile = Join-Path $ProtectedData 'preferences.json'
    Set-Content -LiteralPath $ProtectedFile -Value 'keep'
    Set-Content -LiteralPath (Join-Path $SeparateData 'page.txt') -Value 'delete'
    $Kept = New-Object System.Collections.Generic.List[string]
    $Deleted = New-Object System.Collections.Generic.List[string]
    $ParentMessages = Remove-CheckedDesktopPaths -Paths @($ProtectedData, $SeparateData) -InstallRoot $InstallRoot -Protected @($SharedCache) -Kept $Kept -Deleted $Deleted | Out-String
    if ((Get-Content -LiteralPath $ProtectedFile -Raw).Trim() -cne 'keep' -or (Test-Path -LiteralPath $SeparateData) -or
        $Kept.Count -ne 1 -or $Kept[0] -cne $ProtectedData -or $Deleted.Count -ne 1 -or $Deleted[0] -cne $SeparateData -or
        $ParentMessages -notlike '*Kept because it is inside a shared OCR model cache:*') {
        throw 'Data inside a protected cache must be kept while separately owned data is removed.'
    }
    $NestedData = Join-Path $Scratch 'nested-app-data'
    $NestedModels = Join-Path $NestedData 'ocr-models'
    $null = New-Item -ItemType Directory -Force -Path $NestedModels
    Set-Content -LiteralPath (Join-Path $NestedData 'page.txt') -Value 'scan'
    Set-Content -LiteralPath (Join-Path $NestedModels 'weights.pt') -Value 'model'
    function Invoke-DesktopPreparation {
        return [pscustomobject]@{
            prepared = $true
            retained_paths = @()
            data_paths = @($NestedData)
            retained_model_paths = @($NestedModels)
        }
    }
    $Nested = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -RemoveData -RemoveModels
    $NestedText = $Nested | Out-String
    if (-not (Test-Path -LiteralPath (Join-Path $NestedModels 'weights.pt')) -or (Test-Path -LiteralPath (Join-Path $NestedData 'page.txt'))) {
        throw 'Data removal deleted OCR models inside the data folder or left the other file.'
    }
    if ($NestedText -like '*models were deleted*' -or $NestedText -notlike '*Kept downloaded OCR models inside*') {
        throw 'Data removal reported the wrong result for OCR models inside the data folder.'
    }
    if ($NestedText -notlike '*Only the app folders that were safe to delete were removed*') {
        throw 'Data removal next to kept OCR models said that every project was kept.'
    }
    Reset-RemovalFixture
    $LinkedData = Join-Path $Scratch 'linked-app-data'
    $LinkOutside = Join-Path $Scratch 'linked-outside'
    $null = New-Item -ItemType Directory -Force -Path $LinkedData, $LinkOutside
    Set-Content -LiteralPath (Join-Path $LinkedData 'page.txt') -Value 'scan'
    Set-Content -LiteralPath (Join-Path $LinkOutside 'secret.txt') -Value 'keep'
    $null = New-Item -ItemType SymbolicLink -Path (Join-Path $LinkedData 'jump') -Target $LinkOutside
    function Invoke-DesktopPreparation {
        return [pscustomobject]@{
            prepared = $true
            retained_paths = @()
            data_paths = @($LinkedData)
            model_paths = @()
            retained_model_paths = @()
        }
    }
    $Linked = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -RemoveData
    $LinkedText = $Linked | Out-String
    if (-not (Test-Path -LiteralPath (Join-Path $LinkedData 'page.txt')) -or -not (Test-Path -LiteralPath (Join-Path $LinkOutside 'secret.txt'))) {
        throw 'A linked data folder was deleted or its target was followed.'
    }
    if ($LinkedText -notlike '*Kept because it contains a link*' -or $LinkedText -like '*Only the app folders that were safe to delete were removed*' -or $LinkedText -like '*Already absent*') {
        throw 'A linked data folder that was left untouched was reported as partly removed or already absent.'
    }
    Reset-RemovalFixture
    Remove-Item -LiteralPath (Join-Path $ToolDir 'Scripts/python.exe') -Force
    $null = New-Item -ItemType Directory -Force -Path $SafeData
    Set-Content -LiteralPath (Join-Path $SafeData 'page.txt') -Value 'scan'
    $script:PreparationCalls = 0
    function Invoke-DesktopPreparation {
        $script:PreparationCalls += 1
        throw 'preparation should not run without python'
    }
    $Missing = Invoke-DesktopUninstall -ManifestPath $ManifestPath -Yes -RemoveData
    $MissingText = $Missing | Out-String
    if ($script:PreparationCalls -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $SafeData 'page.txt'))) {
        throw 'A tool environment without Python listed or deleted app data.'
    }
    if ((Test-Path -LiteralPath $ManifestPath) -or (Test-Path -LiteralPath $ToolDir)) {
        throw 'A tool environment without Python left the install manifest or the tool environment.'
    }
    if ($MissingText -notlike '*no Python*' -or $MissingText -notlike '*could not list them*') {
        throw 'A tool environment without Python did not say that app data was kept.'
    }
    Write-Output 'Optional data and model removal tests passed.'
} finally { Remove-Item -LiteralPath $Scratch -Recurse -Force }
