param(
    [string]$GameDir = "E:\steam\steamapps\common\The Bazaar",
    [switch]$Install,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PluginDest = Join-Path $GameDir "BepInEx\plugins\BazaarAdvisor"

if ($Uninstall) {
    if (Test-Path $PluginDest) {
        Remove-Item -Recurse -Force $PluginDest
        Write-Output "Uninstalled $PluginDest (user models & config preserved in %LOCALAPPDATA%\BazaarAdvisor)."
    } else {
        Write-Output "Not installed at $PluginDest."
    }
    exit 0
}

$env:PATH = "$env:ProgramFiles\dotnet;$env:LOCALAPPDATA\Microsoft\dotnet;$env:PATH"
Write-Output "Building BazaarAdvisor.csproj (Release)..."
dotnet build (Join-Path $RepoRoot "mod\BazaarAdvisor.csproj") -c Release -p:BazaarGameDir="$GameDir" -nodeReuse:false
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$DistDir = Join-Path $RepoRoot "dist\BazaarAdvisor"
if (Test-Path $DistDir) { Remove-Item -Recurse -Force $DistDir }
New-Item -ItemType Directory -Force -Path $DistDir, "$DistDir\server", "$DistDir\vocab" | Out-Null

Copy-Item (Join-Path $RepoRoot "mod\bin\Release\BazaarAdvisor.dll") $DistDir
Copy-Item (Join-Path $RepoRoot "server\*.py") "$DistDir\server\"
Copy-Item (Join-Path $RepoRoot "vocab\*.json") "$DistDir\vocab\"

$dllSize = (Get-Item (Join-Path $DistDir "BazaarAdvisor.dll")).Length
Write-Output "Packaged dist\BazaarAdvisor (BazaarAdvisor.dll = $dllSize bytes)."

if ($Install) {
    if (Test-Path $PluginDest) {
        $staleServer = Join-Path $PluginDest "server"
        $staleVocab = Join-Path $PluginDest "vocab"
        if (Test-Path $staleServer) { Remove-Item -Recurse -Force $staleServer }
        if (Test-Path $staleVocab) { Remove-Item -Recurse -Force $staleVocab }
    }
    New-Item -ItemType Directory -Force -Path $PluginDest | Out-Null
    Copy-Item -Recurse -Force "$DistDir\*" $PluginDest
    Write-Output "Installed into $PluginDest"
}
