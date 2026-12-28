param(
    [Parameter(Mandatory)][string]$Work,
    [string]$Zig = "D:/FogVoyageBuild/NativeSdk/zig-windows-x86_64-0.13.0/zig.exe"
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if (!(Test-Path -LiteralPath $Zig)) { $Zig = (Get-Command zig -CommandType Application).Source }
$targets = [ordered]@{
    'arm64-v8a' = 'aarch64-linux-none'
    'x86_64' = 'x86_64-linux-none'
    'armeabi-v7a' = 'arm-linux-gnueabi'
    'x86' = 'x86-linux-none'
}
$previous = $env:ZIG_GLOBAL_CACHE_DIR
try {
    $env:ZIG_GLOBAL_CACHE_DIR = (New-Item -ItemType Directory -Force "$Work/zig-cache").FullName
    foreach ($abi in $targets.Keys) {
        $dir = (New-Item -ItemType Directory -Force "$Work/lib/$abi").FullName
        $obj = "$Work/combat-$abi.o"
        & $Zig cc -target $targets[$abi] -std=c11 -ffreestanding -fPIC -fno-stack-protector -O2 -c "$PSScriptRoot/combat.c" -o $obj
        & $Zig ld.lld -shared --no-undefined -soname libcombat.so -z max-page-size=16384 -z noexecstack -s $obj -o "$dir/libcombat.so"
    }
} finally {
    $env:ZIG_GLOBAL_CACHE_DIR = $previous
}
