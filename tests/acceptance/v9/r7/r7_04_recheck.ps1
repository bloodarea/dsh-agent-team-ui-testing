<#
Run one signed-off asset through the original seven-view set, then verify the
new evidence. -NeckBack adds the independent two-image supplemental set.
Example (run from the repo, after Blender is available):
  powershell -NoProfile -File tests/acceptance/v9/r7/r7_04_recheck.ps1 `
    -Blend E:\DSH-R7-162770c5\join\v6\merged.blend -Label anime `
    -Stage join-v6 -Sha256 <signed-off-sha256> -NeckBack
#>
param(
    [Parameter(Mandatory=$true)][string] $Blend,
    [Parameter(Mandatory=$true)][ValidateSet('anime','realistic')][string] $Label,
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_-]+$')][string] $Stage,
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-fA-F0-9]{64}$')][string] $Sha256,
    [string] $Blender = 'D:\Blender 5.3\blender.exe',
    [string] $Python = 'C:\Python313\python.exe',
    [ValidateSet('opengl','vulkan')][string] $GpuBackend = 'opengl',
    [switch] $CpuPair,
    [switch] $NeckBack
)

$ErrorActionPreference = 'Stop'
$review = 'E:\DSH-R7-162770c5\review'
$env:TEMP = $review
$env:TMP = $review
$env:PYTHONDONTWRITEBYTECODE = '1'
$source = (Resolve-Path -LiteralPath $Blend).Path
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $source).Hash.ToLowerInvariant() -ne $Sha256.ToLowerInvariant()) {
    throw "Signed-off asset digest mismatch: $source"
}
$reference = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..\evidence\v9\r7\r7-04\assembled\$Label\manifest.json")).Path
$ref = Get-Content -LiteralPath $reference -Raw -Encoding UTF8 | ConvertFrom-Json
$capture = Join-Path $PSScriptRoot 'r7_04_capture.py'
$regression = Join-Path $PSScriptRoot 'r7_04_regression.py'
$purpose = 'r7_04_formal_review'
$neckPurpose = 'r7_04_supplemental_review'
if ($CpuPair) {
    $Stage = "$Stage-cpu"
    $purpose = $neckPurpose = 'r7_04_cpu_control'
    $baselineSource = (Resolve-Path -LiteralPath $ref.blend).Path
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $baselineSource).Hash.ToLowerInvariant() -ne $ref.blendSha256) {
        throw "Historical control source digest mismatch: $baselineSource"
    }
    if ($source -eq $baselineSource) { throw 'CPU pair requires a separate candidate' }
}
$formal = Join-Path $review $Stage
$back = Join-Path $review "$Stage-neck-back"
$baselineFormal = Join-Path $review "$Stage-baseline"
$baselineBack = Join-Path $review "$Stage-baseline-neck-back"
$report = Join-Path (Join-Path $formal $Label) 'regression'
foreach ($folder in @((Join-Path $formal $Label), $report)) {
    if (Test-Path -LiteralPath $folder) { throw "Choose a fresh stage: $folder" }
}
if ($NeckBack -and (Test-Path -LiteralPath (Join-Path $back $Label))) {
    throw "Choose a fresh supplemental stage: $back"
}
if ($CpuPair -and ((Test-Path -LiteralPath (Join-Path $baselineFormal $Label)) -or
    ($NeckBack -and (Test-Path -LiteralPath (Join-Path $baselineBack $Label))))) {
    throw 'Choose a fresh CPU baseline stage'
}

$band = if ($Label -eq 'anime') { '0.82,0.91' } else { '0.80,0.90' }
$common = @('--blend', $source, '--label', $Label, '--match-manifest', $reference,
            '--neck-band', $band, '--res', '1024', '--samples', '24', '--seed', '0',
            '--light-gain', '1.6')
$blenderArgs = @('-b', '--factory-startup', '--gpu-backend', $GpuBackend,
                 '--python-exit-code', '1', '--python', $capture, '--')
if ($CpuPair) {
    $common += @('--engine', 'CYCLES_CPU')
    $baselineCommon = $common.Clone()
    $baselineCommon[1] = $baselineSource
    & $Blender @blenderArgs @baselineCommon --out $baselineFormal --views 'face_closeup,front,side,back,three_quarter,pose,neck_closeup' --purpose $purpose
    if ($LASTEXITCODE -ne 0) { throw "CPU baseline capture failed ($LASTEXITCODE)" }
}
& $Blender @blenderArgs @common --out $formal --views 'face_closeup,front,side,back,three_quarter,pose,neck_closeup' --purpose $purpose
if ($LASTEXITCODE -ne 0) { throw "Formal capture failed ($LASTEXITCODE)" }

$regressionArgs = @('--out', $formal, '--label', $Label, '--blend', $source,
                    '--sha256', $Sha256, '--report-dir', $report)
if ($CpuPair) { $regressionArgs += @('--cpu-baseline-out', $baselineFormal) }
if ($NeckBack) {
    if ($CpuPair) {
        & $Blender @blenderArgs @baselineCommon --out $baselineBack --views 'neck_back_closeup' --purpose $neckPurpose
        if ($LASTEXITCODE -ne 0) { throw "CPU baseline supplemental capture failed ($LASTEXITCODE)" }
        $regressionArgs += @('--cpu-baseline-neck-back-out', $baselineBack)
    }
    & $Blender @blenderArgs @common --out $back --views 'neck_back_closeup' --purpose $neckPurpose
    if ($LASTEXITCODE -ne 0) { throw "Supplemental capture failed ($LASTEXITCODE)" }
    $regressionArgs += @('--neck-back-out', $back)
}
& $Python -B $regression @regressionArgs
if ($LASTEXITCODE -ne 0) { throw "Evidence verification failed ($LASTEXITCODE)" }
