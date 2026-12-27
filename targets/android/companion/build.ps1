param(
    [string] $SdkRoot = $(if ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT } else { $env:ANDROID_HOME }),
    [string] $JdkRoot = $env:JAVA_HOME
)

$ErrorActionPreference = 'Stop'
if (!$SdkRoot) { throw 'Set ANDROID_SDK_ROOT or ANDROID_HOME, or pass -SdkRoot to the Android SDK directory.' }
if (!$JdkRoot) {
    $javaSettings = & java -XshowSettings:properties -version 2>&1
    $homeLine = $javaSettings | Select-String 'java\.home\s*=\s*(.+)$' | Select-Object -First 1
    if (!$homeLine) { throw 'Set JAVA_HOME or pass -JdkRoot to a full Java 17+ JDK.' }
    $JdkRoot = $homeLine.Matches[0].Groups[1].Value.Trim()
}

$tools = Join-Path $SdkRoot 'build-tools/35.0.0'
$androidJar = Join-Path $SdkRoot 'platforms/android-35/android.jar'
$jdk = Join-Path $JdkRoot 'bin'
$build = Join-Path $PSScriptRoot '.build'
if (!(Test-Path -LiteralPath $androidJar -PathType Leaf)) { throw 'Install Android SDK Platform 35.' }
if (!(Test-Path -LiteralPath (Join-Path $tools 'aapt2.exe') -PathType Leaf)) { throw 'Install Android SDK Build Tools 35.0.0.' }

function Invoke-BuildTool([string] $Tool, [string[]] $Arguments) {
    & $Tool @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Build command failed ($LASTEXITCODE): $Tool" }
}

$stage = Join-Path $build ([guid]::NewGuid().ToString('N'))
$classes = Join-Path $stage 'classes'
$generated = Join-Path $stage 'generated'
$resources = Join-Path $stage 'resources.zip'
$unsigned = Join-Path $stage 'unsigned.apk'
$aligned = Join-Path $stage 'aligned.apk'
$signed = Join-Path $stage 'companion.apk'
$keystore = Join-Path $build 'debug.keystore'
New-Item -ItemType Directory -Path $classes, $generated | Out-Null

try {
    Invoke-BuildTool (Join-Path $tools 'aapt2.exe') @('compile', '--dir', (Join-Path $PSScriptRoot 'res'), '-o', $resources)
    Invoke-BuildTool (Join-Path $tools 'aapt2.exe') @('link', '-I', $androidJar, '--manifest',
        (Join-Path $PSScriptRoot 'AndroidManifest.xml'), '--java', $generated, '--min-sdk-version', '24',
        '--target-sdk-version', '35', '-o', $unsigned, $resources)
    $sources = Get-ChildItem -LiteralPath @((Join-Path $PSScriptRoot 'src'), $generated) -Recurse -Filter '*.java' -File
    Invoke-BuildTool (Join-Path $jdk 'javac.exe') (@('--release', '8', '-classpath', $androidJar, '-d', $classes) + $sources.FullName)
    $classArchive = Join-Path $stage 'classes.jar'
    Invoke-BuildTool (Join-Path $jdk 'jar.exe') @('cf', $classArchive, '-C', $classes, '.')

    $previousJavaHome = $env:JAVA_HOME
    try {
        $env:JAVA_HOME = $JdkRoot
        Invoke-BuildTool (Join-Path $tools 'd8.bat') @('--lib', $androidJar, '--min-api', '24', '--output', $stage, $classArchive)
        Invoke-BuildTool (Join-Path $jdk 'jar.exe') @('uf', $unsigned, '-C', $stage, 'classes.dex')
        Invoke-BuildTool (Join-Path $tools 'zipalign.exe') @('-f', '4', $unsigned, $aligned)
        if (!(Test-Path -LiteralPath $keystore -PathType Leaf)) {
            Invoke-BuildTool (Join-Path $jdk 'keytool.exe') @('-genkeypair', '-keystore', $keystore, '-storepass',
                'android', '-keypass', 'android', '-alias', 'androiddebugkey', '-keyalg', 'RSA', '-keysize', '2048',
                '-dname', 'CN=DSH Android Experiments Debug', '-validity', '10000')
        }
        Invoke-BuildTool (Join-Path $tools 'apksigner.bat') @('sign', '--ks', $keystore, '--ks-key-alias',
            'androiddebugkey', '--ks-pass', 'pass:android', '--out', $signed, $aligned)
        Invoke-BuildTool (Join-Path $tools 'apksigner.bat') @('verify', '--verbose', $signed)
    } finally {
        $env:JAVA_HOME = $previousJavaHome
    }
    Copy-Item -LiteralPath $signed -Destination (Join-Path $PSScriptRoot 'companion.apk') -Force
    Write-Output (Join-Path $PSScriptRoot 'companion.apk')
} finally {
    $resolvedStage = (Resolve-Path -LiteralPath $stage).Path
    if ($resolvedStage -eq $stage -and (Split-Path -Parent $resolvedStage) -eq $build) {
        Remove-Item -LiteralPath $resolvedStage -Recurse -Force
    }
}
