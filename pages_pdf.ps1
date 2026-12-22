# Dessine les pages d'un PDF en PNG avec le lecteur integre a Windows (appele par fichiers.py).
# Reglages lus dans PDF_SOURCE, PDF_SORTIE, PDF_DERNIERE (0 = toutes) et PDF_RESOLUTION.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]

$methodes = [System.WindowsRuntimeSystemExtensions].GetMethods() |
  Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$operation = @($methodes | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$action = @($methodes | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' })[0]
function Wait-Resultat($objet, $type) {
  $tache = $operation.MakeGenericMethod($type).Invoke($null, @($objet)); $tache.Wait(); $tache.Result
}

$fichier = Wait-Resultat ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:PDF_SOURCE)) ([Windows.Storage.StorageFile])
$pdf = Wait-Resultat ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($fichier)) ([Windows.Data.Pdf.PdfDocument])
$total = [int]$pdf.PageCount
if ([int]$env:PDF_DERNIERE -gt 0) { $total = [Math]::Min($total, [int]$env:PDF_DERNIERE) }

for ($i = 0; $i -lt $total; $i++) {
  $page = $pdf.GetPage($i)
  $flux = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  $options = New-Object Windows.Data.Pdf.PdfPageRenderOptions
  $largeur = $page.Size.Width / 96 * [int]$env:PDF_RESOLUTION
  $plus = [Math]::Max($largeur, $page.Size.Height / 96 * [int]$env:PDF_RESOLUTION)
  if ($plus -gt 8000) { $largeur = $largeur * 8000 / $plus }
  $options.DestinationWidth = [uint32][Math]::Max(1, $largeur)
  $action.Invoke($null, @($page.RenderToStreamAsync($flux, $options))).Wait()
  $lecture = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($flux.GetInputStreamAt(0))
  $sortie = [IO.File]::Create((Join-Path $env:PDF_SORTIE ('page-{0:D5}.png' -f ($i + 1))))
  $lecture.CopyTo($sortie)
  $sortie.Close(); $lecture.Dispose(); $flux.Dispose(); $page.Dispose()
  [Console]::Out.WriteLine("page $($i + 1)/$total")
}
