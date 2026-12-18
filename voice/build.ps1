# Builds HanamiVoice.exe (the noise-removal engine) with MSYS2 UCRT64 GCC, no cmake or make.
#
#   powershell -ExecutionPolicy Bypass -File voice\build.ps1 [-Out <folder>] [-Obj <folder>]
#
# Out (default %LOCALAPPDATA%\HanamiBuild\voice) receives HanamiVoice.exe, fe.q8 and the
# faster-enhancer licence files. Objects go to -Obj (default %LOCALAPPDATA%\HanamiBuild\voice-obj,
# never inside Out's parent: build_app.ps1 may point Out into dist\Hanami, which is shipped).
# Objects are rebuilt when their source, any header or the flags change.
#
# The int8 kernels need per-file ISA flags. The AVX-512 files must NOT get -mavxvnni: GCC would
# then emit the VEX form of vpdpbusd (AVX-VNNI), which Zen 4 lacks (illegal instruction).

param(
    [string]$Out = (Join-Path $env:LOCALAPPDATA 'HanamiBuild\voice'),
    [string]$Obj = (Join-Path $env:LOCALAPPDATA 'HanamiBuild\voice-obj'),
    [string]$Gcc = 'C:\Users\haoch\AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Local\GrabbitBuild\msys64\ucrt64\bin'
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { (Get-Process -Id $PID).PriorityClass = 'BelowNormal' } catch { }   # the compilers inherit it

function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

$Here = $PSScriptRoot
$Fe = Join-Path $Here 'third_party\faster-enhancer'
$Engine = Join-Path $Here 'engine'
$cc = Join-Path $Gcc 'gcc.exe'
$cxx = Join-Path $Gcc 'g++.exe'
$ar = Join-Path $Gcc 'gcc-ar.exe'
$windres = Join-Path $Gcc 'windres.exe'
foreach ($tool in $cc, $cxx, $ar, $windres) { if (-not (Test-Path $tool)) { Fail "$tool is missing (MSYS2 UCRT64)" } }
$env:PATH = "$Gcc;$env:PATH"

New-Item -ItemType Directory -Force $Out | Out-Null
New-Item -ItemType Directory -Force $Obj | Out-Null

$feInc = @("-I$Fe\include", "-I$Fe\src", "-I$Fe\src\internal", "-I$Fe\src\qgemm")
$common = @('-O3', '-std=c11', '-Wall', '-Wno-unused-parameter', '-fno-math-errno', '-fno-trapping-math',
            '-ffinite-math-only', '-fmerge-all-constants', '-fno-stack-protector', '-DNDEBUG') + $feInc
$avx2 = @('-mavx2', '-mfma', '-mf16c')
$cxxFlags = @('-O2', '-std=c++17', '-Wall', '-Wextra', '-Wno-unused-parameter', '-DUNICODE', '-D_UNICODE',
              '-municode') + $feInc

function IsaFlags($rel) {
    switch ($rel) {
        { $_ -in 'src/qgemm/x86/qgemm_avx2.c', 'src/fft/fft_avx2.c' } { return @('-mavx2', '-mfma') }
        'src/qgemm/x86/qgemm_avxvnni.c' { return @('-mavx2', '-mfma', '-mavxvnni') }
        { $_ -in 'src/qgemm/x86/qgemm_avx512vnni.c', 'src/fft/fft_avx512.c' } {
            return @('-mavx2', '-mfma', '-mavx512f', '-mavx512bw', '-mavx512vl', '-mavx512vnni') }
        { $_ -in 'src/winograd/fe_winograd.c', 'src/qgemm/qgemm_quant.c', 'src/nn/fe_activations.c',
                 'src/nn/fe_attention.c', 'src/fe_engine.c', 'src/nn/fe_gru.c', 'src/nn/fe_qgemm.c',
                 'src/nn/fe_sgemm.c', 'src/fe_stft.c', 'src/nn/fe_vec.c' } { return $avx2 }
        default { return @() }
    }
}

# The x86-64 sources, as the reference build compiles them (no ARM, no NEON FFT).
$feSources = @()
foreach ($dir in 'src', 'src\nn', 'src\qgemm', 'src\winograd', 'src\qgemm\x86') {
    $feSources += Get-ChildItem (Join-Path $Fe $dir) -Filter *.c -File
}
$feSources += Get-Item (Join-Path $Fe 'src\fft\fft_avx2.c'), (Join-Path $Fe 'src\fft\fft_avx512.c')
$engineSources = Get-ChildItem $Engine -Filter *.cpp -File

# Rebuild everything when the flags or the compiler change.
$stamp = Join-Path $Obj 'flags.txt'
$flagsText = (($common + $avx2 + $cxxFlags) -join ' ') + "`n" + (Get-Item $cc).LastWriteTimeUtc.Ticks
if (-not (Test-Path $stamp) -or (Get-Content $stamp -Raw) -ne $flagsText) {
    Get-ChildItem $Obj -Filter *.o -File | Remove-Item -Force
    Set-Content -Path $stamp -Value $flagsText -NoNewline -Encoding ascii
}
$headers = @(Get-ChildItem $Fe -Recurse -File -Include *.h, *.inl) + @(Get-ChildItem $Engine -File -Filter *.h)
$newestHeader = ($headers | Measure-Object -Property LastWriteTimeUtc -Maximum).Maximum

function Quote($a) { if ($a -match '[\s"]') { '"' + ($a -replace '"', '\"') + '"' } else { $a } }

# Compile in parallel, a few at a time.
$jobs = @()
foreach ($f in $feSources) {
    $rel = $f.FullName.Substring($Fe.Length + 1).Replace('\', '/')
    $o = Join-Path $Obj (($rel -replace '/', '_') -replace '\.c$', '.o')
    $jobs += [pscustomobject]@{ Tool = $cc; Src = $f; Obj = $o; Args = $common + (IsaFlags $rel) + @('-c', $f.FullName, '-o', $o) }
}
foreach ($f in $engineSources) {
    $o = Join-Path $Obj ('engine_' + ($f.BaseName) + '.o')
    $jobs += [pscustomobject]@{ Tool = $cxx; Src = $f; Obj = $o; Args = $cxxFlags + @('-c', $f.FullName, '-o', $o) }
}
$todo = @($jobs | Where-Object {
    -not (Test-Path $_.Obj) -or (Get-Item $_.Obj).LastWriteTimeUtc -lt $_.Src.LastWriteTimeUtc -or
    (Get-Item $_.Obj).LastWriteTimeUtc -lt $newestHeader })

$width = [Math]::Max(1, [Math]::Min(6, [Environment]::ProcessorCount / 2))
$running = @()
$failed = @()
$i = 0
while ($i -lt $todo.Count -or $running.Count -gt 0) {
    while ($i -lt $todo.Count -and $running.Count -lt $width) {
        $job = $todo[$i]
        $log = $job.Obj + '.log'
        if (Test-Path $job.Obj) { Remove-Item $job.Obj -Force }
        $argLine = ($job.Args | ForEach-Object { Quote $_ }) -join ' '
        $p = Start-Process -FilePath $job.Tool -ArgumentList $argLine -NoNewWindow -PassThru `
            -RedirectStandardError $log -RedirectStandardOutput ($log + '.out')
        $running += [pscustomobject]@{ Proc = $p; Job = $job; Log = $log }
        $i++
    }
    Start-Sleep -Milliseconds 100
    $still = @()
    foreach ($r in $running) {
        if ($r.Proc.HasExited) {
            $r.Proc.WaitForExit()
            $text = if (Test-Path $r.Log) { (Get-Content $r.Log -Raw) } else { '' }
            if ($text) { Write-Host $text }
            if (-not (Test-Path $r.Job.Obj)) { $failed += $r.Job.Src.Name }
            Remove-Item $r.Log, ($r.Log + '.out') -Force -ErrorAction SilentlyContinue
        } else {
            $still += $r
        }
    }
    $running = $still
}
if ($failed.Count) { Fail ('did not compile: ' + ($failed -join ', ')) }

$lib = Join-Path $Obj 'libfe.a'
$feObjs = @($jobs | Where-Object { $_.Tool -eq $cc } | ForEach-Object { $_.Obj })
if (Test-Path $lib) { Remove-Item $lib -Force }
& $ar rcs $lib @feObjs
if ($LASTEXITCODE -ne 0) { Fail 'libfe.a was not made' }

$res = Join-Path $Obj 'version.o'
& $windres (Join-Path $Engine 'version.rc') -O coff -o $res
if ($LASTEXITCODE -ne 0) { Fail 'the version resource did not compile' }

$exe = Join-Path $Out 'HanamiVoice.exe'
$engineObjs = @($jobs | Where-Object { $_.Tool -eq $cxx } | ForEach-Object { $_.Obj })
& $cxx -O2 -municode -mwindows -static -static-libgcc -static-libstdc++ -s -o $exe @engineObjs $res $lib `
    -lole32 -luuid -lavrt -lpropsys -lkernel32 -luser32
if ($LASTEXITCODE -ne 0) { Fail 'HanamiVoice.exe did not link' }

Copy-Item (Join-Path $Fe 'fe.q8') (Join-Path $Out 'fe.q8') -Force
Copy-Item (Join-Path $Fe 'LICENSE') (Join-Path $Out 'faster-enhancer-LICENSE.txt') -Force
Copy-Item (Join-Path $Fe 'NOTICE') (Join-Path $Out 'faster-enhancer-NOTICE.txt') -Force
Copy-Item (Join-Path $Fe 'TRAINING-DATA.txt') (Join-Path $Out 'fe-training-data.txt') -Force
Write-Host "built $exe"
