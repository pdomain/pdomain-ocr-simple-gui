$ErrorActionPreference = 'Stop'
$Root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$Source = Get-Content (Join-Path $PSScriptRoot 'Bootstrapper.cs') -Raw
foreach ($Contract in @(
    'CreateNoWindow = true', 'UseShellExecute = false', 'BeginOutputReadLine', 'BeginErrorReadLine', 'Retry',
    '--launch', '--uninstall', 'payload.zip', '-RemoveData', '-RemoveModels', '-RemoveSuite', '-PruneCache', '-SuiteStatus',
    "Also delete this app's projects, uploads, outputs, and settings", 'eligible OCR model files',
    'Remove the shared pdomain app registry and interface preferences',
    'Prune unused packages from the uv cache', 'virtual-env', 'tool-install'
    'Text = "Remove the Microsoft Visual C++ Redistributable (x64)", Checked = false',
    'deleteVcRuntime = removeVcRuntime.Enabled && removeVcRuntime.Checked;'
    'if (deleteVcRuntime) arguments += " -RemoveVcRuntime";'
    '-PrepareVcRuntime', 'Install Visual C++ Runtime', 'runtime-restart-required', 'vc-runtime-eligible',
    'Pre-download DocTR OCR and page layout model files',
    'GetManifestResourceStream("setup.ico")', 'Microsoft provides the Visual C++ runtime',
    '-DependencyStatus', '-SkipModels', '-RemoveUv', '-RemoveUvPython', '-RemoveUvCache',
    'Already installed', 'Installed by OCR Simple GUI', 'Already present before setup', 'Origin unknown',
    'Python for OCR Simple GUI (uv downloads it if needed)',
    'Columns.Add("Step"', 'Columns.Add("Message"', 'PD_OCR_SETUP_STEP: '
)) {
    if (-not $Source.Contains($Contract)) { throw "Missing bootstrapper contract: $Contract" }
}
$Build = Get-Content (Join-Path $PSScriptRoot 'build.ps1') -Raw
foreach ($Contract in @('"/win32icon:$Icon"', '"/resource:$Icon,setup.ico"', 'Start-ElevatedInstaller', 'Test-UacCancelled')) {
    if (-not $Build.Contains($Contract)) { throw "Missing Windows build contract: $Contract" }
}
$Install = Get-Content (Join-Path $Root 'install.ps1') -Raw
if (-not $Install.Contains('PD_SIMPLE_GUI_INSTALL_WHEEL')) { throw 'Local wheel input missing' }
foreach ($Step in @('uv install', 'uv tool install', 'Visual C++ runtime')) {
    if (-not $Install.Contains("PD_OCR_SETUP_STEP: $Step")) { throw "Missing setup log step: $Step" }
}
$Integration = Get-Content (Join-Path $PSScriptRoot 'integrate.ps1') -Raw
foreach ($Contract in @('pythonw.exe', 'pdomain-ocr-simple-gui-desktop.exe', 'install-manifest.json', 'CreateShortcut', 'owned_files', 'Register-DesktopUninstallEntry')) {
    if (-not $Integration.Contains($Contract)) { throw "Missing integration contract: $Contract" }
}
$DesktopInstall = Get-Content (Join-Path $PSScriptRoot 'install-desktop.ps1') -Raw
foreach ($Contract in @('[switch]$DependencyStatus', '[switch]$PrepareVcRuntime', '[switch]$SkipModels', '-Dependencies $Dependencies')) {
    if (-not $DesktopInstall.Contains($Contract)) { throw "Missing desktop install contract: $Contract" }
}
if (-not $Source.Contains('Automatically check for updates') -or
    -not $Source.Contains('-AutomaticUpdateChecks') -or
    -not $DesktopInstall.Contains("[ValidateSet('enabled', 'disabled')][string]") -or
    -not $DesktopInstall.Contains('if ($AutomaticUpdateChecks)')) {
    throw 'The Windows setup program must pass the automatic update-check choice through to the installer.'
}
foreach ($Step in @('OCR models', 'Desktop integration')) {
    if (-not $DesktopInstall.Contains("PD_OCR_SETUP_STEP: $Step")) { throw "Missing setup log step: $Step" }
}
$ToolInstall = $Install.IndexOf('Invoke-UvToolInstall -UvArgs $UvArgs')
$RuntimeCheck = $Install.IndexOf('Complete-WindowsInstall -WorkDir $TempDir')
if ($ToolInstall -lt 0 -or $RuntimeCheck -lt 0 -or $ToolInstall -gt $RuntimeCheck) {
    throw 'Setup must install the OCR tool before checking the Visual C++ requirement.'
}
$Removal = Get-Content (Join-Path $Root 'uninstall.ps1') -Raw
foreach ($Contract in @(
    'RemoveData', 'RemoveModels', 'RemoveSuite', 'PruneCache', 'RemoveVcRuntime', 'SuiteStatus', '--suite-status', '--keep-suite',
    '[switch]$RemoveUv', '[switch]$RemoveUvPython', '[switch]$RemoveUvCache',
    'uv cache prune', 'pyvenv.cfg', 'uv-receipt.toml', 'virtual-env', 'tool-install',
    'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\pdomain-ocr-simple-gui',
    'DisplayName', 'UninstallString', 'NoModify', 'NoRepair', 'InstallLocation'
)) {
    if (-not $Removal.Contains($Contract)) { throw "Missing uninstall contract: $Contract" }
}
Write-Output 'Windows installer source contracts passed.'
