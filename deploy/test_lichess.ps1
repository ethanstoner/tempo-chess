# Offline end-to-end check of the Lichess deployment: lichess-bot's mocked
# lichess.org server plays a full game against Tempo. No token needed.
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$bot = Join-Path $here 'lichess-bot'
$venv = Join-Path $here 'venv'

if (-not (Test-Path (Join-Path $here '..\build\tempo.exe'))) { throw "Build the engine first: cmake -S . -B build -G Ninja; cmake --build build" }
if (-not (Test-Path $bot)) {
    git clone --depth 1 https://github.com/lichess-bot-devs/lichess-bot.git $bot
    if ($LASTEXITCODE) { throw "Could not clone lichess-bot" }
}
if (-not (Test-Path $venv)) {
    python -m venv $venv
    if ($LASTEXITCODE) { throw "Could not create the Python venv" }
}
# Always: run.ps1 shares this venv and installs only the bot's own requirements.
& "$venv\Scripts\python.exe" -m pip install -q -r "$bot\requirements.txt" -r "$bot\test_bot\test-requirements.txt"
if ($LASTEXITCODE) { throw "Could not install the test requirements" }
Copy-Item (Join-Path $here 'test_tempo_lichess.py') (Join-Path $bot 'test_bot\') -Force
Push-Location $bot
try { & "$venv\Scripts\python.exe" -m pytest test_bot/test_tempo_lichess.py -s -q -p no:cacheprovider } finally { Pop-Location }
exit $LASTEXITCODE
