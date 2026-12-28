param([string]$Editor='D:\FogVoyageBuild\2022.3.62f1\Editor\Unity.exe',[switch]$BundlesOnly)
$ErrorActionPreference='Stop'
if (!(Test-Path -LiteralPath $Editor)) {throw "Unity Editor not found: $Editor"}
if ($Editor -like 'D:\FogVoyageBuild\*') {
  $env:TMP=$env:TEMP=(New-Item -ItemType Directory -Force 'D:\FogVoyageBuild\Temp').FullName
  $env:GRADLE_USER_HOME='D:\FogVoyageBuild\Gradle'
  $env:UPM_CACHE_ROOT='D:\FogVoyageBuild\UPM'
}
$dest=(New-Item -ItemType Directory -Force "$PSScriptRoot/Build").FullName
$log=Join-Path $dest ('unity-'+[guid]::NewGuid()+'.log')
$method=if($BundlesOnly){'LabBuild.BuildBundles'}else{'LabBuild.Build'}
$start=[datetime]::UtcNow.AddSeconds(-2)
Write-Host "Unity build log: $log"
$proc=Start-Process -FilePath $Editor -ArgumentList "-batchmode -quit -projectPath `"$PSScriptRoot`" -buildTarget Android -executeMethod $method -logFile `"$log`"" -PassThru
$proc.WaitForExit()
if($proc.ExitCode -ne 0){throw "Unity failed with exit code $($proc.ExitCode). See $log"}
$truth=Get-Item "$dest/Android/truth.json"
if ($truth.LastWriteTimeUtc -lt $start) {throw 'Stale catalog'}
$catalog=Get-Content $truth.FullName -Raw | ConvertFrom-Json
if($catalog.platform -ne 'Android' -or $catalog.bundles.Count -ne 21){throw 'Unexpected catalog'}
foreach($bundle in $catalog.bundles){
  $item=Get-Item "$dest/Android/$($bundle.name)"
  if ($item.Length -ne $bundle.bytes -or (Get-FileHash $item.FullName).Hash -ne $bundle.sha256){throw "Mismatch: $item"}
}
if(!$BundlesOnly){
  $apk=Get-Item "$dest/FogUnity.apk"
  if($apk.LastWriteTimeUtc -lt $start){throw 'Stale APK'}
  Get-FileHash $apk.FullName
}
Get-FileHash $truth.FullName
