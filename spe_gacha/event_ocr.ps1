$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetGenericArguments().Count -eq 1} | Select-Object -First 1
function Wait-Result($op,$type){$asTask.MakeGenericMethod($type).Invoke($null,@($op)).GetAwaiter().GetResult()}
$lang=[Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | Where-Object LanguageTag -like 'zh*' | Select-Object -First 1
if (!$lang) { exit 2 }
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
$ms=New-Object IO.MemoryStream
[Console]::OpenStandardInput().CopyTo($ms)
$ms.Position=0
$rs=[IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($ms)
$decoder=Wait-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($rs)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap=Wait-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result=Wait-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines=foreach($line in $result.Lines){
    $box=($line.Words | Select-Object -First 1).BoundingRect
    [pscustomobject]@{x=$box.X / $bitmap.PixelWidth; y=$box.Y; h=$box.Height; value=($line.Text.Normalize([Text.NormalizationForm]::FormKC) -replace '\s','')}
}
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
ConvertTo-Json -InputObject @($lines) -Compress
$bitmap.Dispose(); $rs.Dispose(); $ms.Dispose()
