# R5 asset review batch driver
$b = 'D:\Blender 5.3\blender.exe'
$script = 'tests/acceptance/v9/r5/review_asset.py'
$assets = [ordered]@{
  'tripo-real-head'      = 'tests/acceptance/evidence/v9/tripo-input/tripo_head_meshopt.glb'
  'tripo-real-body'      = 'tests/acceptance/evidence/v9/tripo-input/tripo_realistic_body_meshopt.glb'
  'tripo-anime-head'     = 'tests/acceptance/evidence/v9/tripo-input/tripo_anime_head_meshopt.glb'
  'tripo-anime-body'     = 'tests/acceptance/evidence/v9/tripo-input/tripo_anime_body_meshopt.glb'
  'hunyuan-real-head'    = 'tests/acceptance/runs/v9-r5-head-gen-v2/realistic/head.glb'
  'hunyuan-anime-head'   = 'tests/acceptance/runs/v9-r5-head-gen-v2/anime/head.glb'
  'hunyuan-anime-painted'= 'tests/acceptance/runs/v9-r5-anime-npr-v5/textured/textured.glb'
  'r3-real-painted'      = 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb'
  'r3-anime-painted'     = 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'
  'r2-head-bust'         = 'tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb'
  'proc-real'            = 'tests/acceptance/runs/v9-realistic-I04/candidate.blend'
  'proc-anime'           = 'tests/acceptance/runs/v9-anime-I02/candidate.blend'
}
$log = 'tests/acceptance/runs/v9-r5-asset-review-v1/batch.log'
New-Item -ItemType Directory -Force -Path 'tests/acceptance/runs/v9-r5-asset-review-v1' | Out-Null
foreach ($k in $assets.Keys) {
  $p = $assets[$k]
  $t0 = Get-Date
  $out = & $b -b --factory-startup --python-exit-code 1 --python $script -- --key $k --path $p 2>&1
  $ok = ($out | Where-Object { $_ -like 'REVIEW_OK*' -or $_ -like 'REVIEW_FAIL*' })
  $dt = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
  Add-Content -LiteralPath $log -Value ("[{0}] {1}s {2}" -f $k, $dt, ($ok -join ' '))
  Write-Output ("[{0}] {1}s {2}" -f $k, $dt, ($ok -join ' '))
}
