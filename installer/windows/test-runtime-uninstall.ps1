$ErrorActionPreference = 'Stop'
$Repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
. (Join-Path $Repo 'uninstall.ps1')
. (Join-Path $Repo 'install.ps1') -DependencyFunctionsOnly

$Runtime = [IO.Path]::GetTempFileName()
try {
    $Package = [pscustomobject]@{ PackageId = 'fixture'; Version = '14.52'; UninstallPath = $Runtime }
    function Test-DesktopCliUsesRuntime { return $false }
    function Get-DesktopRuntimePackage { return $Package }
    function Get-DesktopRuntimeFingerprint { return 'verified-fixture' }
    $Selection = @{ Package = $Package; Fingerprint = 'verified-fixture' }
    $script:PromptCalls = 0
    function Start-ElevatedInstaller {
        param([string]$FilePath, [string]$Arguments)
        if ($FilePath -cne $Runtime -or $Arguments -cne '/uninstall /passive /norestart') {
            throw 'The elevation request targeted the wrong executable or arguments.'
        }
        $script:PromptCalls++
        throw [System.InvalidOperationException]::new(
            'Wrapped cancellation', [System.ComponentModel.Win32Exception]::new(1223)
        )
    }
    if ((Invoke-VcRuntimeUninstall -Selection $Selection -ToolRoot $null) -cne 'kept' -or $script:PromptCalls -ne 1) {
        throw 'Declining administrator permission did not keep the Visual C++ runtime.'
    }
    function Start-ElevatedInstaller { throw [System.ComponentModel.Win32Exception]::new(5) }
    $Denied = $false
    try { $null = Invoke-VcRuntimeUninstall -Selection $Selection -ToolRoot $null }
    catch { $Denied = $_.Exception.NativeErrorCode -eq 5 }
    if (-not $Denied) { throw 'Access denial was mistaken for UAC cancellation.' }
} finally { Remove-Item -LiteralPath $Runtime -Force }

Write-Output 'Visual C++ uninstall elevation and cancellation contracts passed.'
