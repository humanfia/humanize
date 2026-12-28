# Installs the app from the installer that a build left, as somebody does who runs it, starts what was
# installed and waits until its window shows what the app carries: without WSL, why it goes no further.
# Then it is ended and uninstalled.
$ErrorActionPreference = 'Stop'

$installer = @(Get-ChildItem 'target/debug/bundle/nsis/*-setup.exe')
if ($installer.Count -ne 1) { throw "there are $($installer.Count) installers" }
$installing = Start-Process $installer[0].FullName -ArgumentList '/S' -PassThru -Wait
if ($installing.ExitCode -ne 0) { throw "the installer ended with $($installing.ExitCode)" }

$at = Join-Path $env:LOCALAPPDATA 'Humanize Desktop'
$program = Join-Path $at 'hmz-desktop.exe'
if (-not (Test-Path $program)) { throw "nothing was installed at $program" }

$log = Join-Path $env:LOCALAPPDATA 'ai.humanfia.hmz/logs/Humanize Desktop.log'
$app = Start-Process $program -PassThru
try {
    $shown = $false
    foreach ($turn in 1..120) {
        if ($app.HasExited) { throw "the app ended with $($app.ExitCode)" }
        $shown = (Test-Path $log) -and (Select-String -Path $log -SimpleMatch 'the window shows' -Quiet)
        if ($shown) { break }
        Start-Sleep -Milliseconds 500
    }
    if (-not $shown) { throw 'the window showed nothing within a minute' }
} finally {
    if (Test-Path $log) { Get-Content $log }
    if (-not $app.HasExited) { taskkill /F /T /PID $app.Id | Out-Null }
}
$app.WaitForExit()

$leaving = Start-Process (Join-Path $at 'uninstall.exe') -ArgumentList '/S', "_?=$at" -PassThru -Wait
if ($leaving.ExitCode -ne 0) { throw "the uninstaller ended with $($leaving.ExitCode)" }
if (Test-Path $program) { throw "$program is still there" }
'It was installed, opened its window and was uninstalled.'
