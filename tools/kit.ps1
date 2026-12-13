# AI 畫圖懶人包：給 AI 助手執行的總入口（使用者不用自己跑）。
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 <指令> [參數]
#
#   setup            安裝 uv 和 muse-cli，先下載畫圖要用的套件（已經有的會跳過）
#   login [N|new]    打開「專用的 Chrome 視窗」，讓使用者登入 Muse 和 Google（N＝第幾個帳號，沒寫是第 1 個；new＝新增一個帳號）
#   check            確認每個帳號的 Muse、Gemini 有沒有登入
#   accounts …       帳號管理：列出、取名（name）、停用（disable）、恢復（enable）、移除（remove，要加 --yes）
#   status [--json]  每個帳號還剩多少額度、什麼時候恢復（--json 給程式讀；--cached 只看上次記下的）
#   draw "描述"      叫 Muse 畫一張圖（有好幾個帳號時，額度用完或沒給圖自動換下一個）
#   gemini "描述"    叫 Gemini 畫一張圖（同上）
#   open [檔案]      打開一張圖（沒給檔名就打開 img 裡最新的那張）
#   muse [--account N] <其他指令>  muse-cli 的其他功能（例如 muse history --limit 3）
#   update           現在就看懶人包、muse-cli、gemini-webapi 有沒有新版（平常每天自動在背景看一次；先試用，能用才換）
#   version          懶人包和畫圖工具現在的版本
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

# 自動更新試用過、確定能用的套件版本（tools/updater.py 寫的；沒有這個檔就用腳本預設的版本）
function Get-RunArgs {
  $data = if ($env:AI_KIT_HOME) { $env:AI_KIT_HOME } else { Join-Path $env:USERPROFILE ".ai-image-kit" }
  $pins = Join-Path $data "pins.txt"
  if (Test-Path $pins) { return @("run", "-q", "--with-requirements", $pins) }
  return @("run", "-q")
}

# 其他指令都交給 tools/kit.py（Python 那邊才有服務清單、換帳號這些邏輯）
function Invoke-Kit([string[]]$KitArgs) {
  $uv = Find-Uv
  if (-not $uv) { Write-Output "找不到 uv：請先執行 setup（powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 setup）"; exit 3 }
  $env:AI_KIT_UV = $uv
  $runArgs = Get-RunArgs
  & $uv @runArgs tools\kit.py @KitArgs
  exit $LASTEXITCODE
}

switch ($Cmd) {
  "setup" {
    if (-not (Test-Path "tools\kit.py")) { Write-Output "[錯誤] 這裡不是懶人包資料夾（找不到 tools\kit.py）。"; exit 1 }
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
    $runArgs = Get-RunArgs
    & $uv @runArgs tools\kit.py --help 2>&1 | Out-Null
    Write-Output "安裝完成。下一步：login（打開專用的 Chrome 視窗登入）"
    exit 0
  }
  "login" { Invoke-Kit (@("login") + $Rest) }
  "check" { Invoke-Kit @("check") }
  "status" { Invoke-Kit (@("status") + $Rest) }
  "accounts" { Invoke-Kit (@("accounts") + $Rest) }
  "open" {
    $f = if ($Rest.Count -gt 0) { Get-Item -LiteralPath $Rest[0] -ErrorAction SilentlyContinue } else {
      Get-ChildItem img -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne ".gitkeep" } | Sort-Object LastWriteTime -Descending | Select-Object -First 1 }
    if (-not $f) { Write-Output "img 資料夾裡還沒有圖。"; exit 1 }
    Invoke-Item -LiteralPath $f.FullName
    Write-Output "已經打開：$($f.FullName)"
    exit 0
  }
  "draw" { Invoke-Kit (@("draw") + $Rest) }
  "gemini" { Invoke-Kit (@("draw", "--via", "gemini") + $Rest) }
  "muse" { Invoke-Kit (@("muse") + $Rest) }
  "update" { Invoke-Kit (@("update") + $Rest) }
  "version" { Invoke-Kit @("version") }
  default {
    Write-Output "用法：powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 <setup|login [N|new]|check|status|accounts|draw|gemini|open|muse|update|version> [參數]"
    exit 0
  }
}
