# Windows built-in OCR (Windows.Media.Ocr) -> JSON of lines with word bounding boxes.
# No install: this ships with Windows 10/11. Runs entirely offline, on-device.
# Emits ONE json object on stdout. Any failure -> {"ok":false,"error":...} and exit 3,
# so the caller can never mistake a failure for an empty invoice.
param([Parameter(Mandatory=$true)][string]$ImagePath, [string]$Lang = "")

$ErrorActionPreference = 'Stop'
function Fail($msg) {
  [Console]::Out.Write((ConvertTo-Json @{ ok = $false; error = "$msg" } -Compress))
  exit 3
}

try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Storage.FileAccessMode, Windows.Foundation, ContentType = WindowsRuntime]

  # WinRT IAsyncOperation<T> -> blocking wait, the standard PS 5.1 shim
  $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
      $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
      $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
  function Await($op, $type) {
    $t = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
    if (-not $t.Wait(120000)) { throw "WinRT operation timed out" }
    $t.Result
  }

  if (-not (Test-Path -LiteralPath $ImagePath)) { Fail "image not found: $ImagePath" }
  $full = (Resolve-Path -LiteralPath $ImagePath).Path

  if ($Lang) {
    $l = New-Object Windows.Globalization.Language($Lang)
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($l)
  } else {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
  }
  if ($null -eq $engine) { Fail "no OCR language pack available" }

  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($full)) ([Windows.Storage.StorageFile])
  $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

  $lines = @()
  foreach ($ln in $result.Lines) {
    $words = @()
    foreach ($w in $ln.Words) {
      $r = $w.BoundingRect
      $words += @{ t = $w.Text; x = [math]::Round($r.X, 1); y = [math]::Round($r.Y, 1)
                   w = [math]::Round($r.Width, 1); h = [math]::Round($r.Height, 1) }
    }
    $lines += @{ text = $ln.Text; words = $words }
  }
  $out = @{ ok = $true; engine = "windows.media.ocr"
            lang = $engine.RecognizerLanguage.LanguageTag
            width = $decoder.PixelWidth; height = $decoder.PixelHeight
            angle = $result.TextAngle; lines = $lines }
  [Console]::Out.Write((ConvertTo-Json $out -Depth 6 -Compress))
  $stream.Dispose()
} catch {
  Fail $_.Exception.Message
}
