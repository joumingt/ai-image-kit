# 換電腦要帶走的檔案：打包／還原（由根目錄的 打包帶走.bat、還原帶走的檔案.bat 呼叫）
<#
不進版控、git clone 拿不到，但換電腦會不見的檔案，清單在下面的 $Items。
這是開發用的工具：.gitattributes 設了 export-ignore，不會放進發給使用者的 zip。

- 打包（-Mode pack）：照原本的資料夾結構收進桌面的 ai-image-kit帶走_<電腦名稱>_<時間>.zip（附清單.txt）
  打包前順便看 git：還沒 commit、還沒推上 GitHub 的改動，以及不上版、清單又沒列到的檔案，都會提醒
- 還原（-Mode restore）：新電腦 clone 好之後執行，找到那個 zip、蓋回原位；
  新電腦上原本就有、內容又不一樣的檔案，先備份到 %TEMP%\ai-image-kit-restore-backup-<時間>
  -DryRun 只列出會做什麼，不寫入；-Zip 指定 zip；-OutDir 指定打包放哪（預設桌面）

zip 裡的資料夾各對到一個地方（還原時照這台電腦重算，路徑不同也放得對）：

| zip 裡的資料夾 | 對到 |
| 專案           | repo 根目錄 |
| 使用者資料夾   | %USERPROFILE%（C:\Users\<你>） |
| Claude記憶     | Claude Code 這個專案的記憶資料夾（名稱由 repo 的路徑算出來） |

新增要帶的檔案：加進 $Items，並更新 docs/換電腦.md 的表。確定不用帶的加進 $Skip（打包時就不會再提醒）。
#>
param(
    [ValidateSet('pack', 'restore')][string]$Mode = 'pack',
    [string]$Zip = '',
    [string]$OutDir = '',
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$Root = (Get-Item (Join-Path $PSScriptRoot '..\..')).FullName.TrimEnd('\')
$Stamp = Get-Date -Format 'yyyyMMdd-HHmm'
$Prefix = 'ai-image-kit帶走_'

$Items = @(
    @{ Base = '專案'; Path = 'img'; Note = '畫好的圖和影片（img/ 不上版）' }
    @{ Base = '使用者資料夾'; Path = '.ai-chrome-state.json'; Note = '帳號的名字、停用、用量紀錄（只有編號、數字、時間，沒有登入資料）' }
    @{ Base = '使用者資料夾'; Path = '.ai-image-kit\settings.json'; Note = '視窗選的語言' }
    @{ Base = '使用者資料夾'; Path = '.ai-image-kit\pins.txt'; Note = '確定能用的 gemini-webapi 版本（自動更新試用過的）' }
    @{ Base = 'Claude記憶'; Path = ''; Note = 'Claude Code 對這個專案的記憶' }
)

# 不上版、也不用帶的（打包時不提醒）：重新產生就有，或是測試用的暫存
$Skip = @('.pytest_cache', '.ruff_cache', '__pycache__', 'temp', 'docs/設計稿/_截圖檢查')

function Get-ClaudeMemoryDir {
    # Claude Code 用專案路徑當資料夾名稱：英數以外的字都換成 -（D:\Source\ai-image-kit → D--Source-ai-image-kit；Windows 不分大小寫）
    $name = $Root -replace '[^A-Za-z0-9]', '-'
    Join-Path $env:USERPROFILE ".claude\projects\$name\memory"
}

function Get-BaseDir([string]$Base) {
    switch ($Base) {
        '專案' { return $Root }
        '使用者資料夾' { return $env:USERPROFILE.TrimEnd('\') }
        'Claude記憶' { return Get-ClaudeMemoryDir }
    }
    throw "不認得的資料夾：$Base"
}

function Get-Sha256([string]$Path) {
    # 不用 Get-FileHash：從 PowerShell 7 的視窗叫起來時，繼承來的 PSModulePath 會讓 5.1 載不到它
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($Path)
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)) } finally { $stream.Dispose(); $sha.Dispose() }
}

function Format-Size([long]$Bytes) {
    if ($Bytes -ge 1MB) { return '{0:N1} MB' -f ($Bytes / 1MB) }
    return '{0:N0} KB' -f [math]::Ceiling($Bytes / 1KB)
}

function Get-AccountLines([string]$StatePath, [int[]]$Numbers) {
    # 有哪幾個帳號、上次檢查有沒有登入：新電腦要照編號一個一個重新登入（Chrome 的登入狀態搬不過來）
    # 打包時編號看專用 Chrome 身分的資料夾；還原時看帶過來的 .ai-chrome-state.json（移除的帳號會從裡面清掉）
    $state = $null
    if (Test-Path -LiteralPath $StatePath) {
        try { $state = Get-Content -LiteralPath $StatePath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $state = $null }
    }
    function Get-Key($obj, [string]$key) { if ($obj) { $p = $obj.PSObject.Properties[$key]; if ($p) { return $p.Value } }; return $null }
    if (-not $Numbers -and $state) {
        $keys = @()
        foreach ($group in @((Get-Key $state.login 'muse'), (Get-Key $state.login 'gemini'), $state.names)) {
            if ($group) { $keys += $group.PSObject.Properties.Name }
        }
        $Numbers = @($keys | Where-Object { $_ -match '^\d$' } | ForEach-Object { [int]$_ } | Sort-Object -Unique)
    }
    $lines = @()
    foreach ($n in $Numbers) {
        $name = Get-Key $state.names "$n"
        $label = if ($name) { "帳號 $n（$name）" } else { "帳號 $n" }
        $marks = @()
        $any = $false
        foreach ($svc in @(@('muse', 'Muse'), @('gemini', 'Gemini'))) {
            $login = Get-Key (Get-Key $state.login $svc[0]) "$n"
            $mark = if (-not $login) { '？' } elseif ($login.ok) { $any = $true; '✓' } else { '✗' }
            $marks += "$($svc[1]) $mark"
        }
        $note = if (@($state.disabled) -contains $n) { '（停用中）' } elseif (-not $any) { '（用不到可以不登入）' } else { '' }
        $cmd = if ($n -eq 1) { 'kit login' } else { "kit login $n" }
        $lines += "${label}：舊電腦上 $($marks -join '、')$note → $cmd"
    }
    return $lines
}

function Get-GitWarnings {
    # clone 拿不到的還有兩種：還沒 commit／還沒推上 GitHub 的改動，和不上版、清單又沒列到的檔案
    $warn = @()
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { return $warn }
    $ErrorActionPreference = 'Continue'  # 5.1 在 Stop 底下，git 寫到 stderr 就會被當成錯誤
    $oldEncoding = [Console]::OutputEncoding
    [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
    try {
        $dirty = @(git -C $Root -c core.quotepath=off status --porcelain 2>$null)
        if ($dirty.Count) {
            $warn += "還沒 commit 的改動 $($dirty.Count) 個（clone 拿不到，先 commit、push）："
            $warn += $dirty | Select-Object -First 10 | ForEach-Object { "    $_" }
            if ($dirty.Count -gt 10) { $warn += '    …' }
        }
        $ahead = git -C $Root rev-list --count '@{u}..HEAD' 2>$null
        if ($LASTEXITCODE -eq 0 -and [int]$ahead -gt 0) { $warn += "還沒推上 GitHub 的 commit $ahead 個（先 git push）" }

        $covered = @($Items | Where-Object { $_.Base -eq '專案' } | ForEach-Object { $_.Path.Replace('\', '/') }) + $Skip
        $extra = @(git -C $Root -c core.quotepath=off ls-files --others --ignored --exclude-standard --directory 2>$null |
            Where-Object {
                $p = $_.TrimEnd('/')
                $parts = $p -split '/'
                -not ($covered | Where-Object { $p -eq $_ -or $p.StartsWith("$_/") -or $parts -contains $_ })
            })
        if ($extra.Count) {
            $warn += "不上版、清單也沒列到的（要帶就加進 tools\carry\carry.ps1 的 `$Items，不用帶就加進 `$Skip）："
            $warn += $extra | ForEach-Object { "    $_" }
        }
    } finally { [Console]::OutputEncoding = $oldEncoding }
    return $warn
}

function Invoke-Pack {
    $stage = Join-Path $env:TEMP "ai-image-kit-carry-$Stamp"
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    New-Item -ItemType Directory $stage | Out-Null

    $packed = @()
    $missing = @()
    foreach ($it in $Items) {
        $baseDir = Get-BaseDir $it.Base
        $src = if ($it.Path) { Join-Path $baseDir $it.Path } else { $baseDir }
        if (-not (Test-Path -LiteralPath $src)) {
            $missing += "  $($it.Base)\$($it.Path)：$($it.Note)"
            continue
        }
        $item = Get-Item -LiteralPath $src -Force
        $files = if ($item.PSIsContainer) {
            Get-ChildItem -LiteralPath $src -Recurse -File -Force |
                Where-Object { $_.FullName -notmatch '\\__pycache__\\' -and $_.Name -ne '.gitkeep' }
        } else { @($item) }
        foreach ($f in $files) {
            $rel = $f.FullName.Substring($baseDir.Length).TrimStart('\')
            $dest = Join-Path (Join-Path $stage $it.Base) $rel
            New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
            Copy-Item -LiteralPath $f.FullName -Destination $dest -Force
            $packed += [pscustomobject]@{ Base = $it.Base; Rel = $rel; Size = $f.Length; Note = $it.Note }
        }
    }
    $warn = @(Get-GitWarnings)
    $numbers = @(1..9 | Where-Object {
            $dir = if ($_ -eq 1) { '.ai-chrome' } else { ".ai-chrome-$_" }
            Test-Path -LiteralPath (Join-Path $env:USERPROFILE $dir) -PathType Container
        })
    $acct = if ($numbers) { @(Get-AccountLines (Join-Path $env:USERPROFILE '.ai-chrome-state.json') $numbers) } else { @() }

    # zip 裡附一份清單：每個檔案原本在哪、要蓋回哪
    $lines = @(
        'ai-image-kit 換電腦要帶走的檔案'
        "打包時間：$(Get-Date -Format 'yyyy-MM-dd HH:mm')　電腦：$env:COMPUTERNAME　專案位置：$Root"
        ''
        '還原：新電腦 clone 好之後，雙擊專案根目錄的「還原帶走的檔案.bat」（或把這個 zip 拖到它上面）。'
        '手動還原：專案 → 蓋到專案資料夾；使用者資料夾 → C:\Users\<你>；'
        '          Claude記憶 → C:\Users\<你>\.claude\projects\<專案路徑把英數以外換成 - 的名稱>\memory'
        '之後的步驟（kit setup、每個帳號重新登入…）見 docs\換電腦.md。'
        ''
        '★ 裡面有你畫的圖和 Claude 的記憶（沒有密碼、沒有登入資料）：不要公開分享，用完刪掉。'
        ''
    )
    foreach ($g in ($packed | Group-Object Note)) {
        $first = $g.Group[0]
        $lines += "[$($first.Base)] $($g.Name)"
        if ($g.Count -gt 20) {
            $size = ($g.Group | Measure-Object Size -Sum).Sum
            $lines += "    $($g.Count) 個檔案（$(Format-Size $size)）"
        } else {
            foreach ($p in $g.Group) { $lines += "    $($p.Rel)  ($(Format-Size $p.Size))" }
        }
    }
    if ($acct) {
        $lines += ''
        $lines += '舊電腦的帳號（上次檢查的登入結果）。Chrome 的登入搬不過來，新電腦照編號一個一個重新登入：'
        $lines += $acct | ForEach-Object { "  $_" }
    }
    if ($missing) { $lines += ''; $lines += '這台電腦上沒有、沒打包到的：'; $lines += $missing }
    if ($warn) { $lines += ''; $lines += '打包時 git 的提醒：'; $lines += $warn }
    [IO.File]::WriteAllLines((Join-Path $stage '清單.txt'), [string[]]$lines, (New-Object Text.UTF8Encoding $true))

    $dir = if ($OutDir) { $OutDir } else { [Environment]::GetFolderPath('Desktop') }
    $zipPath = Join-Path $dir "$Prefix$($env:COMPUTERNAME)_$Stamp.zip"
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
    [IO.Compression.ZipFile]::CreateFromDirectory($stage, $zipPath, [IO.Compression.CompressionLevel]::Optimal, $false)
    Remove-Item $stage -Recurse -Force

    Write-Host ''
    Write-Host "打包好了：$zipPath" -ForegroundColor Green
    Write-Host ("共 {0} 個檔案、壓縮後 {1}" -f $packed.Count, (Format-Size (Get-Item $zipPath).Length))
    foreach ($g in ($packed | Group-Object Base)) { Write-Host ("  {0}：{1} 個檔案" -f $g.Name, $g.Count) }
    if ($acct) {
        Write-Host ''
        Write-Host '舊電腦的帳號（新電腦要照編號一個一個重新登入，清單.txt 裡也有）：'
        $acct | ForEach-Object { Write-Host "  $_" }
    }
    if ($missing) {
        Write-Host ''
        Write-Host '這台電腦上沒有、沒打包到的（沒有就是還沒用到，不用管）：' -ForegroundColor Yellow
        $missing | ForEach-Object { Write-Host $_ -ForegroundColor Yellow }
    }
    if ($warn) {
        Write-Host ''
        Write-Host '還要注意：' -ForegroundColor Yellow
        $warn | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
    }
    Write-Host ''
    Write-Host '★ 裡面有你畫的圖和 Claude 的記憶（沒有密碼、沒有登入資料）：不要公開分享，用完刪掉。' -ForegroundColor Yellow
}

function Find-Zip {
    if ($Zip) {
        if (-not (Test-Path -LiteralPath $Zip -PathType Leaf)) { throw "找不到這個檔案：$Zip" }
        return (Get-Item -LiteralPath $Zip).FullName
    }
    $dirs = @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:USERPROFILE 'Downloads'), $Root, (Split-Path $Root))
    $found = $dirs | Where-Object { Test-Path $_ } |
        ForEach-Object { Get-ChildItem -LiteralPath $_ -Filter "$Prefix*.zip" -File } |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $found) {
        throw "找不到 $Prefix*.zip：把它放到桌面、下載或專案資料夾，或直接把 zip 拖到「還原帶走的檔案.bat」上"
    }
    return $found.FullName
}

function Invoke-Restore {
    $zipPath = Find-Zip
    Write-Host "要還原的 zip：$zipPath"
    $stage = Join-Path $env:TEMP "ai-image-kit-restore-$Stamp"
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    [IO.Compression.ZipFile]::ExtractToDirectory($zipPath, $stage)
    $backup = Join-Path $env:TEMP "ai-image-kit-restore-backup-$Stamp"

    $stats = @{ 新增 = 0; 覆蓋 = 0; 相同 = 0 }
    foreach ($baseFolder in (Get-ChildItem -LiteralPath $stage -Directory)) {
        $target = Get-BaseDir $baseFolder.Name
        Write-Host ''
        Write-Host "[$($baseFolder.Name)] → $target" -ForegroundColor Cyan
        $shown = 0
        foreach ($f in (Get-ChildItem -LiteralPath $baseFolder.FullName -Recurse -File -Force)) {
            $rel = $f.FullName.Substring($baseFolder.FullName.Length).TrimStart('\')
            $dest = Join-Path $target $rel
            if (Test-Path -LiteralPath $dest) {
                if ((Get-Sha256 $dest) -eq (Get-Sha256 $f.FullName)) {
                    $stats['相同']++
                    continue
                }
                $action = '覆蓋'
            } else { $action = '新增' }
            $stats[$action]++
            # 圖很多：新增的只列前 20 個，覆蓋的每個都列（舊檔有備份）
            if ($action -eq '覆蓋' -or $shown -lt 20) { Write-Host "  $action  $rel"; $shown++ }
            elseif ($shown -eq 20) { Write-Host '  …（其他新增的不一一列出）'; $shown++ }
            if ($DryRun) { continue }
            if ($action -eq '覆蓋') {
                $saved = Join-Path (Join-Path $backup $baseFolder.Name) $rel
                New-Item -ItemType Directory -Force (Split-Path $saved) | Out-Null
                Copy-Item -LiteralPath $dest -Destination $saved -Force
            }
            New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
            Copy-Item -LiteralPath $f.FullName -Destination $dest -Force
        }
    }
    $acct = @(Get-AccountLines (Join-Path $stage '使用者資料夾\.ai-chrome-state.json') @())
    Remove-Item $stage -Recurse -Force

    Write-Host ''
    $label = if ($DryRun) { '預覽（沒有寫入）' } else { '還原完成' }
    Write-Host ("{0}：新增 {1}、覆蓋 {2}、內容一樣略過 {3}" -f $label, $stats['新增'], $stats['覆蓋'], $stats['相同']) -ForegroundColor Green
    if ($stats['覆蓋'] -gt 0 -and -not $DryRun) { Write-Host "被蓋掉的舊檔備份在：$backup" }
    Write-Host ''
    Write-Host '還要自己做的（Chrome 的登入狀態綁在舊電腦，搬不過來）：'
    Write-Host '  1. kit setup：裝 uv、muse-cli，建桌面的「AI 畫圖」圖示'
    Write-Host '  2. kit login：每個帳號重新登入一次（第 2 個以後用 kit login 2、kit login 3…，編號跟舊電腦一樣）'
    $acct | ForEach-Object { Write-Host "       $_" }
    Write-Host '  3. kit check：確認每個帳號都登入成功'
    Write-Host '  4. 別的專案也要畫圖的話：kit mcp setup'
    Write-Host '  （詳細步驟見 docs\換電腦.md）'
}

try {
    if ($Mode -eq 'pack') { Invoke-Pack } else { Invoke-Restore }
} catch {
    Write-Host ''
    Write-Host "失敗：$($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
