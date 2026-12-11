param([switch]$InstallOnly)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $project
$venvPython = Join-Path $project '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        & $uv.Source venv --python 3.12 .venv
    } else {
        $launcher = Get-Command py -ErrorAction SilentlyContinue
        $python = Get-Command python -ErrorAction SilentlyContinue
        if ($launcher) {
            & $launcher.Source -3.12 -m venv .venv
        } elseif ($python) {
            & $python.Source -c 'import sys; raise SystemExit(sys.version_info < (3,12))'
            if ($LASTEXITCODE -eq 0) { & $python.Source -m venv .venv }
        }
        if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
            $winget = Get-Command winget -ErrorAction SilentlyContinue
            if (-not $winget) { throw 'Install Python 3.12 or uv, then run setup again.' }
            & $winget.Source install --id Python.Python.3.12 --exact --source winget --scope user --accept-source-agreements --accept-package-agreements
            $installed = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
            if (-not (Test-Path -LiteralPath $installed -PathType Leaf)) { throw 'Python 3.12 could not be located after installation.' }
            & $installed -m venv .venv
        }
    }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        throw 'Could not create the local Python environment.'
    }
}
& $venvPython -c 'import importlib.util as u; raise SystemExit(not all(u.find_spec(m) for m in (''sherpa_onnx'', ''numpy'')))'
if ($LASTEXITCODE -ne 0) {
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        & $uv.Source pip install --python $venvPython '.[voice]'
    } else {
        & $venvPython -m ensurepip
        if ($LASTEXITCODE -ne 0) { throw 'Could not start pip.' }
        & $venvPython -m pip install '.[voice]'
    }
    if ($LASTEXITCODE -ne 0) { throw 'Voice component installation failed. Check the network and run setup again.' }
}
& $venvPython -c 'import sherpa_onnx, numpy'
if ($LASTEXITCODE -ne 0) { throw 'Voice components could not be loaded by the local Python runtime.' }
if (-not $InstallOnly) {
    & $venvPython (Join-Path $PSScriptRoot 'setup_device.py')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $venvPython (Join-Path $PSScriptRoot 'assistant_launcher.py')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $venvPython (Join-Path $PSScriptRoot 'setup_device.py') --check
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
