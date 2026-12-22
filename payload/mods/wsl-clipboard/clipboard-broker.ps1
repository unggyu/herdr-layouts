$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $pathKey = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($PSScriptRoot.ToLowerInvariant())))
} finally { $sha.Dispose() }
$mutex = [Threading.Mutex]::new($false, 'Local\HerdrWslClipboard-' + $pathKey)
try {
    try { $occupied = -not $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $occupied = $false }
    if ($occupied) { exit }
    $inbox = Join-Path $PSScriptRoot 'clipboard-requests'
    $images = Join-Path $env:LOCALAPPDATA 'Temp\herdr-clipboard'
    New-Item -ItemType Directory -Force $inbox, $images | Out-Null
    $heartbeat = Join-Path $inbox 'worker.alive'
    $until = [DateTime]::UtcNow
    $lastRequest = $until
    while ([DateTime]::UtcNow.Subtract($lastRequest).TotalMinutes -lt 20) {
        if ([DateTime]::UtcNow -ge $until) {
            [IO.File]::WriteAllText($heartbeat, [DateTime]::UtcNow.Ticks.ToString())
            $until = [DateTime]::UtcNow.AddSeconds(2)
        }
        foreach ($request in Get-ChildItem -LiteralPath $inbox -File -Filter '*.request') {
            if ($request.BaseName -notmatch '^[0-9a-f]{32}$') { continue }
            $lastRequest = [DateTime]::UtcNow
            $reply = Join-Path $inbox ($request.BaseName + '.json')
            $temporary = $reply + '.tmp'
            try {
                if ([DateTime]::UtcNow.Subtract($request.LastWriteTimeUtc).TotalSeconds -gt 15) { continue }
                $image = [Windows.Forms.Clipboard]::GetImage()
                if ($null -eq $image) {
                    if ([Windows.Forms.Clipboard]::ContainsText() -or [Windows.Forms.Clipboard]::ContainsFileDropList()) {
                        $answer = @{kind = 'text'}
                    } else {
                        $answer = @{kind = 'empty'}
                    }
                } else {
                    $file = Join-Path $images ('image-' + $request.BaseName + '.png')
                    try { $image.Save($file, [Drawing.Imaging.ImageFormat]::Png) } finally { $image.Dispose() }
                    $answer = @{kind = 'image'; windowsPath = $file}
                }
            } catch {
                $answer = @{error = $_.Exception.Message}
            } finally {
                Remove-Item -LiteralPath $request.FullName -ErrorAction SilentlyContinue
            }
            if ($null -ne $answer) {
                [IO.File]::WriteAllText($temporary, ($answer | ConvertTo-Json -Compress))
                [IO.File]::Move($temporary, $reply)
                $answer = $null
            }
        }
        Start-Sleep -Milliseconds 250
    }
} finally { $mutex.Dispose() }
