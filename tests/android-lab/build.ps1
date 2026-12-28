param([string]$Sdk = $(if ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT } else { 'D:/FogVoyageBuild/NativeSdk' }))
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$tools = (Resolve-Path "$Sdk/build-tools/35.0.0").Path
$android = (Resolve-Path "$Sdk/platforms/android-35/android.jar").Path
$jdk = ((java -XshowSettings:properties -version 2>&1 | Select-String 'java.home = ').ToString() -split ' = ')[1].Trim()
$out = (New-Item -ItemType Directory -Force "$PSScriptRoot/Build").FullName
$work = (New-Item -ItemType Directory "$out/$([guid]::NewGuid())").FullName
$apk = "$out/FogVoyage-Lab.apk"
$testSdk = (Resolve-Path "$PSScriptRoot/../../targets/android/test-sdk").Path
& "$PSScriptRoot/native.ps1" -Work $work
New-Item -ItemType Directory "$work/classes" | Out-Null
$sources = @('Main.java','Trial.java','Voyage.java','NativeCombat.java','LabControls.java','LabApp.java','Jury.java') | ForEach-Object { "$PSScriptRoot/$_" }
$sources += @('DshProvider.java','DshState.java','DshNetwork.java') | ForEach-Object { "$testSdk/$_" }
javac --release 8 -Xlint:-options -encoding UTF-8 -classpath $android -d "$work/classes" @sources
javac -encoding UTF-8 -classpath "$work/classes" -d $work "$PSScriptRoot/Check.java"
java '-Dfile.encoding=UTF-8' '-Dstdout.encoding=UTF-8' -cp "$work;$work/classes" lab.offline.integrity.Check
& "$jdk/bin/jar.exe" cf "$work/app.jar" -C "$work/classes" .
& "$tools/d8.bat" --min-api 26 --lib $android --output $work "$work/app.jar"
& "$tools/aapt2.exe" link -I $android --manifest "$PSScriptRoot/AndroidManifest.xml" -o "$work/raw.apk"
$assets = New-Item -ItemType Directory "$work/assets"
Copy-Item -LiteralPath "$PSScriptRoot/jury.tsv" -Destination "$assets/jury.tsv"
@((Get-Item "$work/classes.dex")) + @(Get-ChildItem "$work/lib/*/*.so") | ForEach-Object {
  '{0} {1}' -f (Get-FileHash $_.FullName).Hash,([IO.Path]::GetRelativePath($work,$_.FullName).Replace('\','/'))
} | Set-Content "$assets/checks.txt" -Encoding ascii
& "$jdk/bin/jar.exe" uf "$work/raw.apk" -C $work classes.dex -C $work lib -C $work assets
& "$tools/zipalign.exe" -f 4 "$work/raw.apk" "$work/aligned.apk"
$signDir = (New-Item -ItemType Directory -Force "$env:LOCALAPPDATA/FogVoyage/JuryDebug").FullName
$store = Join-Path $signDir 'lab.p12'
$protected = Join-Path $signDir 'lab.dpapi'
if ((Test-Path $store) -and !(Test-Path $protected)) { throw 'Missing signing credentials for local debug build' }
if (!(Test-Path $protected)) {
  ConvertTo-SecureString -AsPlainText -Force ([guid]::NewGuid().ToString()) | ConvertFrom-SecureString | Set-Content -LiteralPath $protected -NoNewline
}
$secret = Get-Content -Raw -LiteralPath $protected | ConvertTo-SecureString
$prevPass = $env:LAB_SIGN_PASS
try {
  $env:LAB_SIGN_PASS = [Net.NetworkCredential]::new('', $secret).Password
  if (!(Test-Path $store)) {
    & "$jdk/bin/keytool.exe" -genkeypair -alias lab -dname 'CN=Offline Lab' -keyalg RSA -validity 3650 -keystore $store -storepass:env LAB_SIGN_PASS
  }
  & "$tools/apksigner.bat" sign --ks $store --ks-pass env:LAB_SIGN_PASS --out $apk "$work/aligned.apk"
} finally {
  $env:LAB_SIGN_PASS = $prevPass
  $secret.Dispose()
}
& "$tools/apksigner.bat" verify --verbose $apk
& "$tools/aapt.exe" dump permissions $apk
& "$tools/zipalign.exe" -c 4 $apk
Get-FileHash $apk
