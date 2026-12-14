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
#   draw --count 4 "描述"  一次畫好幾張，分給不同帳號同時畫（不同描述用 --and 隔開，最多 10 張）
#   gemini "描述"    叫 Gemini 畫一張圖（同上）
#   draw --image 圖檔 "描述"  附上參考圖畫（可以給好幾個 --image，最多 4 張；gemini 也可以）
#   transcribe "錄音檔" [另外的要求]  把錄音（m4a、mp3、wav…）轉成逐字稿，存成錄音旁邊同名的 .txt（很長的切成 20 分鐘一段轉）
#                    （先用 Gemini，都沒轉出來再換 Muse；--via muse 指定服務；錄音越長要等越久）
#   video "描述"     做一段影片（存在 img，一支大約要 1 到 3 分鐘）；video --via muse "描述" 指定服務
#   open [檔案]      打開一張圖（沒給檔名就打開 img 裡最新的那張）
#   muse [--account N] <其他指令>  muse-cli 的其他功能（例如 muse history --limit 3）
#   update           現在就看懶人包、muse-cli、gemini-webapi 有沒有新版（平常每天自動在背景看一次；先試用，能用才換）
#   version          懶人包和畫圖工具現在的版本
#   doctor [--json]  檢查這台電腦能不能用懶人包（公司電腦被鎖住、沒有 Chrome、網路被擋…；--json 給視窗程式讀）
#   app              打開「AI 畫圖」視窗（新增帳號、看還剩多少；已經開著就帶到前面）
#   shortcut         在桌面建立「AI 畫圖」圖示（setup 會自己建；圖示不見了或懶人包搬了位置再執行）
#   mcp [setup|remove]  讓別的專案的 AI 也能用懶人包畫圖：把 MCP 服務登記到 Claude Code、OpenCode（mcp 只看登記了沒）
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

. (Join-Path $PSScriptRoot "doctor.ps1")  # Invoke-Doctor、Find-Chrome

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

# uvw.exe：跟 uv 一樣，但不會跳出黑色視窗（uv 0.13 起跟 uv.exe 放在一起）
function Find-Uvw {
  $uv = Find-Uv
  if (-not $uv) { return $null }
  $w = Join-Path (Split-Path -Parent $uv) "uvw.exe"
  if (Test-Path -LiteralPath $w) { return $w }
  $c = Get-Command uvw -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  return $null
}

# 在桌面建立「AI 畫圖」捷徑，回傳捷徑的路徑（沒建成回 $null）。在自己電腦上建的捷徑，點了不會跳 Windows 的藍色警告
function New-DesktopShortcut {
  $desktop = if ($env:AI_KIT_DESKTOP) { $env:AI_KIT_DESKTOP } else { [Environment]::GetFolderPath("Desktop") }
  if (-not $desktop -or -not (Test-Path -LiteralPath $desktop)) { return $null }
  $lnk = Join-Path $desktop "AI 畫圖.lnk"
  try {
    $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
    $uvw = Find-Uvw
    if ($uvw) {
      $s.TargetPath = $uvw
      $s.Arguments = "run -q `"$Kit\tools\app.py`""
    } else {  # 舊版 uv 沒有 uvw：改用 PowerShell（會閃一下黑色視窗）
      $s.TargetPath = Join-Path $PSHOME "powershell.exe"
      $s.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Kit\tools\kit.ps1`" app"
      $s.WindowStyle = 7
    }
    $s.WorkingDirectory = $Kit
    $s.IconLocation = "$Kit\tools\ui\icon.ico,0"
    $s.Description = "AI 畫圖：新增帳號、看每個帳號還剩多少"
    $s.Save()
    return $lnk
  } catch {
    return $null
  }
}

# setup 失敗時：印出錯誤的最後幾行，再檢查一次這台電腦，說明可能的原因
function Show-SetupFailure([string]$Detail = "") {
  if ($Detail) {
    $tail = ($Detail -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 3) -join "`n      "
    Write-Output "      $tail"
  }
  Write-Output "檢查這台電腦，看是什麼原因..."
  Invoke-Doctor
  if ($script:DoctorProblems -eq 0) { Write-Output "沒有找到明顯的原因：請確認網路，再執行一次 setup。" }
  exit 1
}

switch ($Cmd) {
  "setup" {
    if (-not (Test-Path "tools\kit.py")) { Write-Output "[錯誤] 這裡不是懶人包資料夾（找不到 tools\kit.py）。"; exit 1 }
    Write-Output "[0/4] 先檢查這台電腦（大約 10 秒）..."
    Invoke-Doctor -Quiet
    if ($script:DoctorProblems -eq 0) { Write-Output "      沒問題" }
    $blocked = $script:DoctorProblems
    if (Find-Uv) {
      Write-Output "[1/4] 已經有 uv，跳過"
    } else {
      Write-Output "[1/4] 安裝 uv（用 Windows 內建的 winget，從官方來源）..."
      $winget = Get-Command winget -ErrorAction SilentlyContinue
      if ($winget) {
        & winget install --id astral-sh.uv -e --silent --accept-package-agreements --accept-source-agreements | Out-Null
      }
      if (-not (Find-Uv)) {
        Write-Output "      winget 不能用，改用 uv 官方的安裝程式（astral.sh）..."
        powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex" | Out-Null
      }
      if (-not (Find-Uv)) { Write-Output "[錯誤] uv 沒有裝好。"; Show-SetupFailure }
    }
    $uv = Find-Uv
    Write-Output "[2/4] 安裝 muse-cli（開源，非 Muse 官方）..."
    $r = Invoke-Probe $uv @("tool", "install", "--upgrade", "muse-cli")
    if (-not $r.Ok) { Write-Output "[錯誤] muse-cli 沒有裝好。"; Show-SetupFailure $r.Text }
    & $uv tool update-shell 2>&1 | Out-Null
    Write-Output "[3/4] 先下載畫圖要用的套件（第一次比較久）..."
    $runArgs = Get-RunArgs
    $r = Invoke-Probe $uv (@($runArgs) + @("tools\kit.py", "--help"))
    if (-not $r.Ok) { Write-Output "[錯誤] 畫圖要用的套件沒有裝好。"; Show-SetupFailure $r.Text }
    $r = Invoke-Probe $uv @("run", "-q", "tools\app.py", "--check")
    if (-not $r.Ok) { Write-Output "[錯誤] 視窗要用的套件沒有裝好。"; Show-SetupFailure $r.Text }
    Write-Output "[4/4] 在桌面建立「AI 畫圖」圖示..."
    $lnk = New-DesktopShortcut
    if ($lnk) { Write-Output "      好了：$lnk" } else { Write-Output "      沒有建成（不影響畫圖；之後可以執行 shortcut 再試）" }
    if ($blocked) {
      Write-Output "安裝完成，但上面有 $blocked 個問題要先解決，懶人包才能用（看 ✗ 的說明）。"
      exit 1
    }
    Write-Output "安裝完成。下一步：login（打開專用的 Chrome 視窗登入）。之後也可以點桌面上的「AI 畫圖」圖示新增帳號、看還剩多少。"
    exit 0
  }
  "doctor" {
    if ($Rest -contains "--json") {  # 給視窗程式讀：{"problems": [{"problem": 怎麼了, "fix": 要做什麼}]}
      Invoke-Doctor -Quiet | Out-Null
      ConvertTo-Json -InputObject @{ problems = @($script:DoctorItems) } -Depth 4 -Compress
      exit ([int]($script:DoctorProblems -gt 0))
    }
    Write-Output "檢查這台電腦能不能用懶人包（大約 10 到 20 秒）..."
    Invoke-Doctor
    exit ([int]($script:DoctorProblems -gt 0))
  }
  "app" {
    $uv = Find-Uv
    if (-not $uv) { Write-Output "找不到 uv：請先執行 setup"; exit 3 }
    $env:AI_KIT_UV = $uv
    $appArgs = @("run", "-q", "`"$Kit\tools\app.py`"")
    $uvw = Find-Uvw
    if ($uvw) {
      Start-Process -FilePath $uvw -ArgumentList $appArgs -WorkingDirectory $Kit
    } else {  # 舊版 uv 沒有 uvw：用 uv，把它的黑色視窗藏起來
      Start-Process -FilePath $uv -ArgumentList $appArgs -WorkingDirectory $Kit -WindowStyle Hidden
    }
    Write-Output "已經打開「AI 畫圖」視窗（已經開著的話，會把它帶到前面）。"
    exit 0
  }
  "shortcut" {
    $lnk = New-DesktopShortcut
    if (-not $lnk) { Write-Output "沒有建成桌面圖示（找不到桌面資料夾，或沒有權限）"; exit 1 }
    Write-Output "好了：桌面上有「AI 畫圖」圖示了（$lnk）"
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
  "video" { Invoke-Kit (@("video") + $Rest) }
  "transcribe" { Invoke-Kit (@("transcribe") + $Rest) }
  "muse" { Invoke-Kit (@("muse") + $Rest) }
  "update" { Invoke-Kit (@("update") + $Rest) }
  "version" { Invoke-Kit @("version") }
  "mcp" { Invoke-Kit (@("mcp") + $Rest) }
  default {
    Write-Output "用法：powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 <setup|login [N|new]|check|status|accounts|draw|gemini|video|transcribe|open|muse|update|version|doctor|app|shortcut|mcp> [參數]"
    exit 0
  }
}
