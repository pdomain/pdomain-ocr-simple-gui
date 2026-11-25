$ErrorActionPreference = 'Stop'
$Repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
. (Join-Path $Repo 'uninstall.ps1')
$Python = (& uv run --project $Repo --no-sync python -c 'import sys; print(sys.executable)' | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or -not $Python) { throw 'The GUI development environment is required.' }
$Scratch = Join-Path ([IO.Path]::GetTempPath()) ('pdomain-model-cleanup-test-' + [guid]::NewGuid().ToString('N'))
$PreviousSuite = $env:PD_SUITE_DATA_DIR

function Test-DesktopCliUsesRuntime {
    param([string]$ToolRoot)
    Test-Path -LiteralPath (Join-Path $ToolRoot 'pdomain-ocr-cli')
}

try {
    $null = New-Item -ItemType Directory -Path $Scratch
    $Code = (Get-DesktopModelSelectionCode) + [Environment]::NewLine + @'
import sys
from pdomain_ops.suite.components import ComponentRegistry
from pdomain_ops.suite.model_components import ModelCacheEntry, publish_model_download, track_model_download

cache = Path(sys.argv[1])
registry = ComponentRegistry()
app = 'pdomain-ocr-simple-gui'

def entry(name):
    return ModelCacheEntry(cache, 'pdomain/model-fixture', 'a' * 40, name)

def download(item):
    item.path.parent.mkdir(parents=True, exist_ok=True)
    item.path.write_text('fixture')
    return item.path

for name, source in [('setup.pt', 'installer'), ('first-use.pt', 'runtime'), ('shared.pt', 'runtime')]:
    item = entry(name)
    publish_model_download(app, source, item, lambda stage: download(item.in_cache(stage)), registry=registry)
track_model_download('pdomain-ocr-cli', 'runtime', (entry('shared.pt'),), lambda: None, registry=registry)
download(entry('untracked.pt'))
blob = cache / 'models--pdomain--model-fixture' / 'blobs' / 'kept'
blob.parent.mkdir()
blob.write_text('shared blob')
items, token = select_models(registry, app, cache.resolve())
print(json.dumps({'cache': str(cache.resolve()), 'token': token, 'paths': [str(item.path) for item in items]}))
'@
    $Encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Code))
    foreach ($Case in @('verified', 'changed', 'legacy-sibling')) {
        $Root = Join-Path $Scratch $Case
        $Cache = Join-Path $Root 'models'
        $Tools = Join-Path $Root 'tools'
        $env:PD_SUITE_DATA_DIR = Join-Path $Root 'suite'
        $null = New-Item -ItemType Directory -Path $Cache, $Tools -Force
        $Selection = (& $Python -I -c "import base64;exec(base64.b64decode('$Encoded'))" $Cache | Out-String) | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0 -or @($Selection.paths).Count -ne 2) {
            throw "Expected only installer and runtime entries in preview. Got $($Selection.paths -join ', ')."
        }
        $Directory = Split-Path -Parent $Selection.paths[0]
        $Stage = Join-Path $Root 'stage'
        $Base = Initialize-DesktopSharedCleanup -Python $Python -Scratch $Stage -ModelSelection $Selection
        if (-not $Base) { throw 'Could not stage shared model cleanup.' }
        if ($Case -eq 'changed') { Add-Content -LiteralPath (Join-Path $Directory 'setup.pt') -Value 'replaced' }
        if ($Case -eq 'legacy-sibling') { $null = New-Item -ItemType Directory -Path (Join-Path $Tools 'pdomain-ocr-cli') }
        $Result = Complete-DesktopSharedCleanup -Base $Base -Scratch $Stage -ToolRoot $Tools | Out-String
        if ($LASTEXITCODE -ne 0) { throw 'The staged cleanup failed.' }
        foreach ($Name in @('setup.pt', 'first-use.pt')) {
            $Remains = Test-Path -LiteralPath (Join-Path $Directory $Name)
            if ($Remains -ne ($Case -ne 'verified')) { throw "Unexpected retention for $Name in $Case." }
        }
        if ($Case -eq 'verified' -and $Result -notlike '*Removed 2 verified OCR model cache entries*') {
            throw 'Verified cleanup did not report both sources.'
        }
        foreach ($Path in @(
            (Join-Path $Directory 'shared.pt'),
            (Join-Path $Directory 'untracked.pt'),
            (Join-Path $Cache 'models--pdomain--model-fixture/blobs/kept')
        )) {
            if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Removed unconfirmed model file: $Path" }
        }
    }
} finally {
    $env:PD_SUITE_DATA_DIR = $PreviousSuite
    if (Test-Path -LiteralPath $Scratch) { Remove-Item -LiteralPath $Scratch -Recurse -Force }
}
Write-Output 'Windows model cleanup kept shared, untracked, changed, and legacy-sibling files.'
