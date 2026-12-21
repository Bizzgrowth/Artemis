# Local text reading of a picture on Windows (Windows.Media.Ocr: built into Windows, free, offline: the picture
# never leaves the PC). Started by ocr.py when an app publishes nothing by accessibility (games, custom toolkits).
#
# stdin:  one JSON line {"id": n, "w":, "h":, "size": bytes} followed by the raw BGRA bytes (top-down, stride w*4)
# stdout: {"ready": true, "lang": "es-MX"} once, then per picture one JSON line
#         {"id": n, "lines": [[[text, x, y, w, h], ...words], ...], "ms":} or {"id": n, "error": "..."}
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0].MakeGenericMethod([Windows.Media.Ocr.OcrResult])

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    foreach ($tag in 'es-MX', 'es-ES', 'en-US') {
        $l = New-Object Windows.Globalization.Language $tag
        if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($l)) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($l); break }
    }
}
$out = [Console]::Out
if ($null -eq $engine) { $out.WriteLine('{"ready": false, "error": "sin idioma de OCR instalado"}'); $out.Flush(); exit 1 }
$out.WriteLine((@{ ready = $true; lang = $engine.RecognizerLanguage.LanguageTag } | ConvertTo-Json -Compress))
$out.Flush()

$src = [Console]::OpenStandardInput()
function Read-Line {
    $ms = New-Object IO.MemoryStream
    while ($true) {
        $b = $src.ReadByte()
        if ($b -lt 0) { return $null }
        if ($b -eq 10) { break }
        $ms.WriteByte([byte]$b)
    }
    return [Text.Encoding]::UTF8.GetString($ms.ToArray())
}

while ($true) {
    $line = Read-Line
    if ($null -eq $line) { break }
    if (-not $line.Trim()) { continue }
    $m = $line | ConvertFrom-Json
    $buf = New-Object byte[] ([int]$m.size)
    $got = 0
    while ($got -lt $buf.Length) {
        $n = $src.Read($buf, $got, $buf.Length - $got)
        if ($n -le 0) { exit 0 }
        $got += $n
    }
    $t0 = [Diagnostics.Stopwatch]::StartNew()
    try {
        $bmp = [Windows.Graphics.Imaging.SoftwareBitmap]::CreateCopyFromBuffer(
            [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($buf),
            [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [int]$m.w, [int]$m.h,
            [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)
        $task = $asTask.Invoke($null, @($engine.RecognizeAsync($bmp)))
        $null = $task.Wait(-1)
        $res = $task.Result
        $lines = New-Object Collections.ArrayList
        foreach ($ln in $res.Lines) {
            $words = New-Object Collections.ArrayList
            foreach ($w in $ln.Words) {
                $r = $w.BoundingRect
                $null = $words.Add(@($w.Text, [int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height))
            }
            $null = $lines.Add($words)
        }
        $bmp.Dispose()
        $rep = @{ id = $m.id; lines = $lines; ms = [int]$t0.ElapsedMilliseconds }
    } catch {
        $rep = @{ id = $m.id; error = ("" + $_.Exception.Message).Substring(0, [Math]::Min(200, ("" + $_.Exception.Message).Length)) }
    }
    $out.WriteLine(($rep | ConvertTo-Json -Compress -Depth 6))
    $out.Flush()
}
