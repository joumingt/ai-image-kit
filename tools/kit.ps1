# AI 畫圖懶人包：給 AI 助手執行的總入口（使用者不用自己跑）。
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 <指令> [參數]
#
#   setup            安裝 uv 和 muse-cli，先下載畫圖要用的套件（已經有的會跳過）
#   login [N]        打開「專用的 Chrome 視窗」，讓使用者登入 Muse 和 Google（N＝第幾個帳號，沒寫是第 1 個）
#   check            確認每個帳號的 Muse、Gemini 有沒有登入
#   draw "描述"      叫 Muse 畫一張圖（有好幾個帳號時，額度用完或沒給圖自動換下一個）
#   gemini "描述"    叫 Gemini 畫一張圖（同上）
#   open [檔案]      打開一張圖（沒給檔名就打開 img 裡最新的那張）
#   muse [--account N] <其他指令>  muse-cli 的其他功能（例如 muse history --limit 3）
#
# 多個帳號：一個帳號一個專用的 Chrome 身分（第 1 個 %USERPROFILE%\.ai-chrome、第 2 個 .ai-chrome-2…），
# 每個身分裡登入一組 Muse 和 Google 帳號；只有 Muse 或只有 Google 有第二個帳號也可以，另一個分頁不登入就好。
#
# 為什麼不用 .bat：雙擊下載來的 .bat 會跳 Windows 的藍色警告、還要按任意鍵；由 AI 執行這支就不會，也不用等人按鍵。
# 剛裝好的 uv 不在舊的 PATH 裡，這支會自己找到它，所以裝完不用把 OpenCode 關掉再開。
param(
  [Parameter(Position = 0)][string]$Cmd = "help",
  [Parameter(Position = 1, ValueFromRemainingArguments = $true)][string[]]$Rest = @()
)
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$Kit = Split-Path -Parent $PSScriptRoot
Set-Location $Kit
$env:Path = "$env:USERPROFILE\.local\bin;$env:LOCALAPPDATA\Microsoft\WinGet\Links;$env:Path"

function Find-Uv {
  $c = Get-Command uv -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  $w = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Filter uv.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($w) { $env:Path = "$($w.DirectoryName);$env:Path"; return $w.FullName }
  return $null
}

function Invoke-Uv([string[]]$UvArgs) {
  $uv = Find-Uv
  if (-not $uv) { Write-Output "找不到 uv：請先執行 setup（powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 setup）"; exit 3 }
  & $uv @UvArgs
  exit $LASTEXITCODE
}

switch ($Cmd) {
  "setup" {
    if (-not (Test-Path "tools\muse.py")) { Write-Output "[錯誤] 這裡不是懶人包資料夾（找不到 tools\muse.py）。"; exit 1 }
    if (Find-Uv) {
      Write-Output "[1/3] 已經有 uv，跳過"
    } else {
      Write-Output "[1/3] 安裝 uv（用 Windows 內建的 winget，從官方來源）..."
      $winget = Get-Command winget -ErrorAction SilentlyContinue
      if ($winget) {
        & winget install --id astral-sh.uv -e --silent --accept-package-agreements --accept-source-agreements | Out-Null
      }
      if (-not (Find-Uv)) {
        Write-Output "      winget 不能用，改用 uv 官方的安裝程式（astral.sh）..."
        powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex" | Out-Null
      }
      if (-not (Find-Uv)) { Write-Output "[錯誤] uv 沒有裝好。請確認網路，再試一次。"; exit 1 }
    }
    $uv = Find-Uv
    Write-Output "[2/3] 安裝 muse-cli（開源，非 Muse 官方）..."
    & $uv tool install --upgrade muse-cli 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Output "[錯誤] muse-cli 沒有裝好。請確認網路，再試一次。"; exit 1 }
    & $uv tool update-shell 2>&1 | Out-Null
    Write-Output "[3/3] 先下載畫圖要用的套件（第一次比較久）..."
    & $uv run tools\muse.py --help 2>&1 | Out-Null
    & $uv run tools\gemini.py --help 2>&1 | Out-Null
    Write-Output "安裝完成。下一步：login（打開專用的 Chrome 視窗登入）"
    exit 0
  }
  "login" {
    $n = 1
    if ($Rest.Count -gt 0) {
      if ($Rest[0] -notmatch '^[1-9]$') { Write-Output "[錯誤] login 後面接第幾個帳號（1 到 9），例如 login 2"; exit 1 }
      $n = [int]$Rest[0]
    }
    $base = if ($env:AI_CHROME_PROFILE) { $env:AI_CHROME_PROFILE } else { "$env:USERPROFILE\.ai-chrome" }
    $profile = if ($n -eq 1) { $base } else { "$base-$n" }
    $chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
      "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $chrome) { Write-Output "[錯誤] 找不到 Google Chrome。請使用者先安裝 Chrome。"; exit 1 }
    Start-Process $chrome -ArgumentList "--user-data-dir=`"$profile`"", "--no-first-run", "--no-default-browser-check", "https://muse.ai/", "https://gemini.google.com/app"
    if ($n -eq 1) {
      Write-Output "已經打開一個「新的 Chrome 視窗」（專門給 AI 用的 Chrome 身分，跟平常的 Chrome 分開，裡面什麼都沒登入是正常的）。請使用者："
      Write-Output "  1. 在 Muse 分頁登入 muse.ai"
      Write-Output "  2. 在 Gemini 分頁登入 Google（只用 Muse 可以跳過）；跳出「要登入 Chrome 嗎」「開啟同步」，按「不用了」"
    } else {
      Write-Output "已經打開「第 $n 個帳號」專用的 Chrome 視窗（跟第 1 個帳號、跟平常的 Chrome 都分開，裡面什麼都沒登入是正常的）。請使用者："
      Write-Output "  1. 在 Muse 分頁登入「另一個」Muse 帳號（沒有第 $n 個 Muse 帳號就跳過）"
      Write-Output "  2. 在 Gemini 分頁登入「另一個」Google 帳號（沒有就跳過）；跳出「要登入 Chrome 嗎」「開啟同步」，按「不用了」"
    }
    Write-Output "  3. 登入好，把這個 Chrome 視窗整個關掉（右上角的 X），再跟你說「好了」"
    Write-Output "使用者說好了之後，執行 check。"
    exit 0
  }
  "check" {
    $uv = Find-Uv
    if (-not $uv) { Write-Output "找不到 uv：請先執行 setup"; exit 3 }
    & $uv run tools\muse.py check 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match '^Muse' }
    $m = $LASTEXITCODE
    if ($m -ne 0) { Write-Output "Muse：沒有可以用的帳號，照上面的訊息做" }
    & $uv run tools\gemini.py check 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match '^Gemini' }
    if ($LASTEXITCODE -ne 0) { Write-Output "（Gemini 沒有登入的話，只用 Muse 可以不管）" }
    exit $m
  }
  "open" {
    $f = if ($Rest.Count -gt 0) { Get-Item -LiteralPath $Rest[0] -ErrorAction SilentlyContinue } else {
      Get-ChildItem img -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne ".gitkeep" } | Sort-Object LastWriteTime -Descending | Select-Object -First 1 }
    if (-not $f) { Write-Output "img 資料夾裡還沒有圖。"; exit 1 }
    Invoke-Item -LiteralPath $f.FullName
    Write-Output "已經打開：$($f.FullName)"
    exit 0
  }
  "draw" { Invoke-Uv (@("run", "tools\muse.py", "draw") + $Rest) }
  "gemini" { Invoke-Uv (@("run", "tools\gemini.py", "draw") + $Rest) }
  "muse" { Invoke-Uv (@("run", "tools\muse.py") + $Rest) }
  default {
    Write-Output "用法：powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 <setup|login [N]|check|draw|gemini|open|muse> [參數]"
    exit 0
  }
}
