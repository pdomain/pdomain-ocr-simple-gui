function Get-DesktopRuntimePackage {
    $CommonData = [Environment]::GetFolderPath('CommonApplicationData')
    if (-not $CommonData) { return }
    $Keys = @('HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
        'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall')
    $Entries = @(foreach ($Key in $Keys) {
        if (Test-Path -LiteralPath $Key) { Get-ChildItem -LiteralPath $Key | Get-ItemProperty }
    })
    foreach ($Entry in $Entries) {
        $Id = [guid]::Empty
        if ($Entry.Publisher -cne 'Microsoft Corporation' -or
            $Entry.DisplayName -notmatch '^Microsoft Visual C\+\+ (?:[0-9]{4}(?:-[0-9]{4})?|v14) Redistributable \(x64\) - 14\.[0-9.]+$' -or
            $Entry.DisplayVersion -notmatch '^14\.[0-9]+\.[0-9]+(?:\.[0-9]+)?$' -or
            -not [guid]::TryParseExact($Entry.PSChildName, 'B', [ref]$Id)) { continue }
        $Path = $null
        $Cache = [regex]::Escape((Join-Path $CommonData 'Package Cache').TrimEnd('\'))
        if ($Entry.UninstallString -match '^"([A-Za-z]:\\[^"]+\\VC_redist\.x64\.exe)"\s+/uninstall\s*$' -and
            $Matches[1] -imatch ("^{0}\\\{{[0-9a-f]{{8}}-(?:[0-9a-f]{{4}}-){{3}}[0-9a-f]{{12}}\}}\\VC_redist\.x64\.exe$" -f $Cache)) {
            $Path = [regex]::Match($Entry.UninstallString, '^"([^"]+)"').Groups[1].Value
            if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { $Path = $null }
        }
        [pscustomobject]@{ PackageId = $Id.ToString('D'); Version = $Entry.DisplayVersion; Architecture = 'x64'; UninstallPath = $Path }
    }
}

function Get-DesktopRuntimeFingerprint {
    param($Package)
    if (-not $Package.UninstallPath) { return }
    try {
        $File = Get-Item -LiteralPath $Package.UninstallPath -ErrorAction Stop
        if ($File.Attributes -band [IO.FileAttributes]::ReparsePoint) { return }
        $Signature = Get-AuthenticodeSignature -LiteralPath $File.FullName
        if ($Signature.Status -ne 'Valid' -or $Signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)O=Microsoft Corporation(?:,|$)') { return }
        $Hash = (Get-FileHash -LiteralPath $File.FullName).Hash
        return '{0}:{1}:{2}:{3}:{4}' -f $Package.PackageId, $Package.Version, $Hash, $File.CreationTimeUtc.Ticks, $File.LastWriteTimeUtc.Ticks
    } catch { return }
}

function Get-DesktopRuntimeState {
    $Key = 'HKCU:\Software\pdomain\OCR Simple GUI Setup'
    if (Test-Path -LiteralPath $Key) {
        $Json = (Get-ItemProperty -LiteralPath $Key).RuntimePreparation
        if ($Json) {
            $Values = @{}
            (ConvertFrom-Json -InputObject $Json -ErrorAction Stop).PSObject.Properties | ForEach-Object { $Values[$_.Name] = $_.Value }
            return $Values
        }
    }
    return @{}
}

function Save-DesktopRuntimeState {
    param([hashtable]$State)
    $Key = 'HKCU:\Software\pdomain\OCR Simple GUI Setup'
    if (-not (Test-Path -LiteralPath $Key)) { $null = New-Item -Path $Key -Force }
    $null = New-ItemProperty -LiteralPath $Key -Name RuntimePreparation -Value ($State | ConvertTo-Json -Compress) -PropertyType String -Force
}

function Test-DesktopRuntimeRestartPending {
    param($State)
    return $State.RestartBoot -and $State.RestartBoot -eq (Get-DesktopRuntimeBootId)
}

function Get-DesktopRuntimeBootId {
    return [string](Get-CimInstance -ClassName Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().Ticks
}

function Get-DesktopRuntimeMinimum {
    param($State, [string]$ToolDir)
    $Minimum = if ($State.Minimum) { [version]$State.Minimum } else { [version]'14.42' }
    if ($ToolDir) {
        $Floor = (Get-MsvcToolsetFloor -EnvironmentPath $ToolDir).Version
        if ($Floor -gt $Minimum) { return $Floor }
    }
    return $Minimum
}

function Initialize-DesktopRuntime {
    param([string]$Directory, [version]$Minimum, [hashtable]$State)
    if (Test-DesktopRuntimeRestartPending $State) { return 3010 }
    if ((Get-VcRuntimeStatus -Minimum $Minimum).Adequate) { return 0 }
    if ($env:PD_SIMPLE_GUI_SKIP_VC_RUNTIME -eq '1') { throw 'Setup is configured to keep the Microsoft runtime unchanged.' }
    $Absent = -not (Get-DesktopRuntimePresence) -and @(Get-DesktopRuntimePackage).Count -eq 0
    $Result = Install-VcRuntime -WorkDir $Directory -ReportExisting
    if ($Result -eq 'cancelled') { return 1602 }
    $State.Remove('RestartBoot')
    if ($Result -eq 'restart-required') { $State.RestartBoot = Get-DesktopRuntimeBootId }
    if ($Absent -and $Result -in @('installed', 'restart-required')) {
        $Packages = @(Get-DesktopRuntimePackage)
        if ($Packages.Count -eq 1) { $State.Created = Get-DesktopRuntimeFingerprint $Packages[0] }
    }
    Save-DesktopRuntimeState -State $State
    if ($State.RestartBoot) { return 3010 }
    if (-not (Get-VcRuntimeStatus -Minimum $Minimum).Adequate) {
        throw "The Visual C++ runtime still does not meet the required version $Minimum."
    }
    return 0
}

function Register-DesktopRuntimeUse {
    param([string]$ToolDir, $Package, [switch]$InstalledHere)
    $Python = Join-Path $ToolDir 'Scripts/python.exe'
    if (-not $Package.UninstallPath -or -not (Test-Path -LiteralPath $Python -PathType Leaf)) { return $false }
    $Code = @'
import sys
from pdomain_ops.suite.components import ComponentRegistry
from pdomain_ops.suite.runtime_components import RuntimeRegistration, record_runtime_use

claim = record_runtime_use(
    ComponentRegistry(), 'pdomain-ocr-simple-gui', RuntimeRegistration.from_json(sys.stdin.read()),
    installed_here=sys.argv[1] == 'created',
)
raise SystemExit(0 if claim is not None else 1)
'@
    $Mode = if ($InstalledHere) { 'created' } else { 'reuse' }
    $Encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Code))
    $Package | ConvertTo-Json -Compress | & $Python -I -c "import base64;exec(base64.b64decode('$Encoded'))" $Mode
    return $LASTEXITCODE -eq 0
}
