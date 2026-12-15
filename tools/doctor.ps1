# 檢查這台電腦能不能用懶人包（kit.ps1 doctor；setup 一開始和失敗時也會跑）。
#
# 全部用 PowerShell 寫：公司電腦擋住 uv 或 Python 時，這支還是跑得起來、說得出原因。
# 每個問題都用白話說「怎麼了、要做什麼」；公司鎖住的就說要請 IT 開放什麼。
# 不需要管理員權限，也不改任何設定。

# 程式被公司（AppLocker、WDAC）或 Windows 的「智慧型應用程式控制」擋住時，錯誤訊息裡會有這些字
$script:BlockWords = "group policy|群組原則|blocked by|已遭.{0,10}封鎖|已封鎖|Device Guard|Application Control|應用程式控制|Smart App Control|智慧型應用程式控制|os error 1260|os error 4551|os error 4556"

function Find-Chrome {
  foreach ($p in @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
                   "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
                   "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe")) {
    if ($p -and (Test-Path -LiteralPath $p)) { return $p }
  }
  return $null
}

# 跑一個程式，回傳 @{ Ok = 成功; Blocked = 被擋; Text = 輸出 }
function Invoke-Probe([string]$Exe, [string[]]$ProbeArgs) {
  $code = -1
  try {
    $out = (& $Exe @ProbeArgs 2>&1 | Out-String)
    $code = $LASTEXITCODE
  } catch {
    $out = $_.Exception.Message
  }
  if ($null -eq $out) { $out = "" }
  return @{ Ok = ($code -eq 0); Blocked = ($out -match $script:BlockWords); Text = $out.Trim() }
}

# 公司給 Chrome 的設定（群組原則）裡，有沒有禁止遠端偵錯。回傳問題說明（沒有問題回 $null）
function Get-ChromePolicyBlock([string[]]$Roots = @("HKLM:\SOFTWARE\Policies\Google\Chrome", "HKCU:\SOFTWARE\Policies\Google\Chrome")) {
  foreach ($root in $Roots) {
    $props = Get-ItemProperty -Path $root -ErrorAction SilentlyContinue
    if (-not $props) { continue }
    if ($props.PSObject.Properties["RemoteDebuggingAllowed"] -and $props.RemoteDebuggingAllowed -eq 0) {
      return "公司的設定禁止 Chrome「遠端偵錯」（$root 的 RemoteDebuggingAllowed = 0）"
    }
    if ($props.PSObject.Properties["DeveloperToolsAvailability"] -and $props.DeveloperToolsAvailability -eq 2) {
      return "公司的設定關掉了 Chrome 的開發人員工具（$root 的 DeveloperToolsAvailability = 2），遠端偵錯也會一起被關掉"
    }
  }
  return $null
}

# 用一個暫時的 Chrome 身分在背景開 Chrome，看讀不讀得到（跟讀登入狀態的方法一樣）。回傳 $true／$false
function Test-ChromeDebug([string]$Chrome) {
  $dir = Join-Path $env:TEMP ("ai-kit-doctor-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
  New-Item -ItemType Directory -Path $dir -Force | Out-Null
  $ok = $false
  $p = $null
  try {
    $p = Start-Process -FilePath $Chrome -PassThru -WindowStyle Hidden -ArgumentList @(
      "--headless=new", "--user-data-dir=`"$dir`"", "--remote-debugging-port=0",
      "--no-first-run", "--no-default-browser-check", "about:blank")
    $portFile = Join-Path $dir "DevToolsActivePort"
    for ($i = 0; $i -lt 100; $i++) {
      if (Test-Path -LiteralPath $portFile) { $ok = $true; break }
      if ($p.HasExited) { break }
      Start-Sleep -Milliseconds 200
    }
    if ($ok) {
      # 好好關掉 Chrome（強制結束會讓暫存資料夾裡的檔案鎖住、刪不掉）
      try {
        $port = (Get-Content -LiteralPath $portFile -TotalCount 1).Trim()
        $info = Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/version" -TimeoutSec 5
        $ws = New-Object System.Net.WebSockets.ClientWebSocket
        $none = [Threading.CancellationToken]::None
        if ($ws.ConnectAsync([Uri]$info.webSocketDebuggerUrl, $none).Wait(5000)) {
          $bytes = [Text.Encoding]::UTF8.GetBytes('{"id":1,"method":"Browser.close"}')
          [void]$ws.SendAsync((New-Object System.ArraySegment[byte] -ArgumentList @(, $bytes)),
                              [System.Net.WebSockets.WebSocketMessageType]::Text, $true, $none).Wait(5000)
        }
        $ws.Dispose()
      } catch { }
    }
  } catch {
    $ok = $false
  } finally {
    if ($p -and -not $p.HasExited) {
      if (-not $p.WaitForExit(10000)) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
    }
    Start-Sleep -Milliseconds 500
    Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue
  }
  return $ok
}

# 同時連每個網站（最多等 15 秒）。回傳 @{ 網址 = $null（連得上）或 原因 }
function Test-Sites([string[]]$Urls) {
  Add-Type -AssemblyName System.Net.Http
  [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
  try { [System.Net.WebRequest]::DefaultWebProxy.Credentials = [System.Net.CredentialCache]::DefaultNetworkCredentials } catch { }
  $client = New-Object System.Net.Http.HttpClient
  $client.Timeout = [TimeSpan]::FromSeconds(12)
  $client.DefaultRequestHeaders.UserAgent.ParseAdd("ai-image-kit-doctor")
  $tasks = [ordered]@{}
  foreach ($u in $Urls) { $tasks[$u] = $client.GetAsync($u, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead) }
  try { [void][Threading.Tasks.Task]::WaitAll([Threading.Tasks.Task[]]@($tasks.Values), 15000) } catch { }
  $result = [ordered]@{}
  foreach ($u in $Urls) {
    $t = $tasks[$u]
    if ($t.Status -eq "RanToCompletion") {
      $code = [int]$t.Result.StatusCode
      $result[$u] = if ($code -eq 407) { "proxy 要帳號密碼（407）" } else { $null }  # 其他狀態碼都代表連得上
    } elseif ($t.IsFaulted) {
      $e = $t.Exception  # 最裡面那層才有「無法解析名稱」「連線被拒」這類看得懂的原因
      while ($e.InnerException) { $e = $e.InnerException }
      $result[$u] = $e.Message
    } else {
      $result[$u] = "逾時"
    }
  }
  $client.Dispose()
  return $result
}

# 主程式。-Quiet：只印有問題的（setup 用）。跑完 $script:DoctorProblems 是「會讓懶人包不能用」的問題有幾個，
# $script:DoctorItems 是每個問題的 problem（怎麼了）和 fix（要做什麼），給 kit doctor --json（視窗程式）用；
# id、params 給視窗翻成別的語言（tools/ui/i18n 的 doctor.<id>、doctor.<id>_fix）
# （不用 return：PowerShell 會把 Write-Output 的字也混進回傳值）
function Invoke-Doctor([switch]$Quiet) {
  $script:DoctorProblems = 0
  $script:DoctorItems = @()
  function Say-Ok([string]$Msg) { if (-not $Quiet) { Write-Output "  ✓ $Msg" } }
  function Say-Note([string]$Msg) { Write-Output "  ・$Msg" }
  function Say-Bad([string]$Msg, [string]$Fix, [string]$Id = "", [hashtable]$Params = @{}) {
    $script:DoctorProblems++
    $script:DoctorItems += [pscustomobject]@{ problem = $Msg; fix = $Fix; id = $Id; params = $Params }
    Write-Output "  ✗ $Msg"
    Write-Output "    → $Fix"
  }

  # 1. PowerShell 執行原則（這支跑得起來就代表可以執行，只說明公司有沒有鎖）
  $list = Get-ExecutionPolicy -List
  $locked = $list | Where-Object { $_.Scope -in @("MachinePolicy", "UserPolicy") -and $_.ExecutionPolicy -ne "Undefined" }
  if ($locked) {
    Say-Note ("公司有設定 PowerShell 執行原則（" + (($locked | ForEach-Object { "$($_.Scope) = $($_.ExecutionPolicy)" }) -join "、") + "），目前懶人包還是可以執行")
  } else {
    Say-Ok "PowerShell：可以執行懶人包的指令"
  }

  # 2. Chrome
  $chrome = Find-Chrome
  if (-not $chrome) {
    Say-Bad "這台電腦沒有 Google Chrome（懶人包要用 Chrome 讀登入狀態）" `
      "到 https://www.google.com/chrome/ 下載安裝。沒有管理員權限的帳號，安裝程式會裝在你自己的資料夾；如果跳出要管理員密碼的視窗、又沒有密碼，就請 IT 幫忙安裝 Chrome" `
      "no_chrome"
  } else {
    Say-Ok "Chrome：有裝"
    $policy = Get-ChromePolicyBlock
    if ($policy) {
      Say-Bad $policy "這台電腦被公司鎖住了，懶人包讀不到登入狀態。需要請 IT 開放 Chrome 的「RemoteDebuggingAllowed」設定" `
        "chrome_policy" @{ setting = ($policy -replace '^.*的 (\w+ = \d+).*$', '$1') }
    } elseif (Test-ChromeDebug $chrome) {
      Say-Ok "Chrome：可以在背景讀登入狀態"
    } else {
      Say-Bad "在背景開 Chrome 讀登入狀態失敗" `
        "先把所有 Chrome 視窗關掉再試一次（kit doctor）；還是不行的話，可能是公司的設定或防毒軟體擋住了 Chrome 的「遠端偵錯」，需要請 IT 開放" `
        "chrome_debug"
    }
  }

  # 3. uv、Python、muse-cli 能不能執行（公司可能禁止執行使用者資料夾裡的程式）
  $uv = Find-Uv
  if (-not $uv) {
    Say-Note "還沒裝 uv（kit setup 會裝）"
  } else {
    $r = Invoke-Probe $uv @("--version")
    if ($r.Blocked) {
      Say-Bad "uv 被擋住、不能執行（$uv）" "這台電腦被公司鎖住了，不能執行裝在使用者資料夾的程式。需要請 IT 開放執行 $uv 和 %APPDATA%\uv 底下的程式" `
        "blocked" @{ what = "uv"; path = "$uv"; dirs = "$uv, %APPDATA%\uv" }
    } elseif (-not $r.Ok) {
      Say-Bad "uv 執行失敗（$($r.Text)）" "重新執行 kit setup" "failed" @{ what = "uv"; detail = "$($r.Text)" }
    } else {
      Say-Ok "uv：可以執行（$($r.Text)）"
      $find = Invoke-Probe $uv @("python", "find")
      $py = ($find.Text -split "`r?`n" | Where-Object { $_ -match "python(\.exe)?$" } | Select-Object -Last 1)
      if ($find.Ok -and $py -and (Test-Path -LiteralPath $py.Trim())) {
        $r = Invoke-Probe $py.Trim() @("-c", "print('ok')")
        if ($r.Blocked) {
          Say-Bad "Python 被擋住、不能執行（$($py.Trim())）" "這台電腦被公司鎖住了，不能執行裝在使用者資料夾的程式。需要請 IT 開放執行 %APPDATA%\uv 底下的程式" `
            "blocked" @{ what = "Python"; path = "$($py.Trim())"; dirs = "%APPDATA%\uv" }
        } elseif (-not $r.Ok) {
          Say-Bad "Python 執行失敗（$($r.Text)）" "重新執行 kit setup" "failed" @{ what = "Python"; detail = "$($r.Text)" }
        } else {
          Say-Ok "Python：可以執行"
        }
      } else {
        Say-Note "還沒裝 Python（kit setup 會裝）"
      }
    }
    $muse = Join-Path $env:USERPROFILE ".local\bin\muse-cli.exe"
    if (Test-Path -LiteralPath $muse) {
      $r = Invoke-Probe $muse @("--version")
      if ($r.Blocked) {
        Say-Bad "muse-cli 被擋住、不能執行（$muse）" "這台電腦被公司鎖住了，不能執行裝在使用者資料夾的程式。需要請 IT 開放執行 %USERPROFILE%\.local\bin 底下的程式" `
          "blocked" @{ what = "muse-cli"; path = "$muse"; dirs = "%USERPROFILE%\.local\bin" }
      } elseif ($r.Ok) {
        Say-Ok "muse-cli：可以執行（$($r.Text)）"
      } else {
        Say-Bad "muse-cli 執行失敗（$($r.Text)）" "重新執行 kit setup" "failed" @{ what = "muse-cli"; detail = "$($r.Text)" }
      }
    }
  }

  # 4. 網路
  $sites = [ordered]@{
    "https://pypi.org/simple/"       = @("安裝、更新畫圖工具", $true, "tools")
    "https://files.pythonhosted.org/" = @("安裝、更新畫圖工具", $true, "tools")
    "https://github.com/"            = @("下載 Python、更新懶人包", $true, "python")
    "https://api.github.com/"        = @("檢查懶人包有沒有新版", $false, "")
    "https://muse.ai/"               = @("用 Muse 畫圖", $true, "muse")
    "https://gemini.google.com/"     = @("用 Gemini 畫圖", $true, "gemini")
  }
  if (-not (Get-Command winget -ErrorAction SilentlyContinue) -and -not $uv) {
    $sites["https://astral.sh/"] = @("安裝 uv（這台電腦沒有 winget）", $true, "uv")
  }
  $net = Test-Sites @($sites.Keys)
  $bad = @($net.Keys | Where-Object { $net[$_] })
  if (-not $bad) {
    Say-Ok "網路：需要的網站都連得上"
  } else {
    $proxy = $null
    try {
      $u = [Uri]"https://pypi.org/"
      $via = [System.Net.WebRequest]::GetSystemWebProxy().GetProxy($u)
      if ($via.Host -ne $u.Host) { $proxy = $via.Authority }
    } catch { }
    foreach ($u in $bad) {
      $host_ = ([Uri]$u).Host
      $why = $sites[$u][0]
      $fix = "這台電腦的網路連不上 $host_（$($why)時要用）。先確認有沒有網路；公司電腦的話，需要請 IT 開放 $host_"
      if ($proxy) { $fix += "（這台電腦透過 proxy $proxy 上網，也可能是 proxy 擋住的）" }
      if ($sites[$u][1]) {
        Say-Bad "連不上 $host_（$($net[$u])）" $fix "site" @{ host = $host_; err = "$($net[$u])"; why = $sites[$u][2]; proxy = "$proxy" }
      } else {
        Say-Note "連不上 $host_：暫時不能$($why)，其他照常"
      }
    }
  }

  if ($script:DoctorProblems -eq 0) {
    if (-not $Quiet) { Write-Output "沒有發現問題。" }
  } else {
    Write-Output "有 $($script:DoctorProblems) 個問題（看上面 ✗ 的說明）。"
  }
}
