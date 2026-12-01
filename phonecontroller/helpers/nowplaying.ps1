# PhoneController - ayudante de "que suena ahora".
# Lee la sesion multimedia actual de Windows (GlobalSystemMediaTransportControls)
# y escribe una linea JSON por segundo en la salida estandar. Solo lectura.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($operation, [Type]$resultType) {
    $task = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($operation))
    if (-not $task.Wait(4000)) { throw 'tiempo de espera agotado' }
    return $task.Result
}

$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]

$manager = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) `
    ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])

$lastKey = $null
while ($true) {
    $out = @{ ok = $true }
    try {
        $session = $manager.GetCurrentSession()
        if ($null -ne $session) {
            $props = Await ($session.TryGetMediaPropertiesAsync()) `
                ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
            $playback = $session.GetPlaybackInfo()
            $timeline = $session.GetTimelineProperties()
            $out.title = [string]$props.Title
            $out.artist = [string]$props.Artist
            $out.album = [string]$props.AlbumTitle
            $out.app = [string]$session.SourceAppUserModelId
            $out.status = [string]$playback.PlaybackStatus
            $out.position = [double]$timeline.Position.TotalSeconds
            $out.duration = [double]($timeline.EndTime - $timeline.StartTime).TotalSeconds
            $out.updated = [long]$timeline.LastUpdatedTime.ToUnixTimeMilliseconds()

            $key = "$($out.app)|$($out.title)|$($out.artist)|$($out.album)"
            if ($key -ne $lastKey) {
                $out.art = ''
                if ($null -ne $props.Thumbnail) {
                    try {
                        $stream = Await ($props.Thumbnail.OpenReadAsync()) `
                            ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
                        $size = [uint32]$stream.Size
                        if ($size -gt 0 -and $size -lt 4MB) {
                            $reader = New-Object Windows.Storage.Streams.DataReader($stream)
                            $null = Await ($reader.LoadAsync($size)) ([uint32])
                            $bytes = New-Object byte[] $size
                            $reader.ReadBytes($bytes)
                            $out.art = [Convert]::ToBase64String($bytes)
                            $out.artType = [string]$stream.ContentType
                            $reader.Dispose()
                        }
                        $stream.Dispose()
                    } catch {
                        $out.art = ''
                    }
                }
                # Algunas apps publican la caratula un poco despues del titulo
                if ($out.art -ne '' -or $null -eq $props.Thumbnail) { $lastKey = $key }
            }
        }
    } catch {
        $out = @{ ok = $false; error = [string]$_.Exception.Message }
    }
    [Console]::Out.WriteLine(($out | ConvertTo-Json -Compress))
    [Console]::Out.Flush()
    Start-Sleep -Milliseconds 1000
}
