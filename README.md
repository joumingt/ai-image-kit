# AI 畫圖懶人包：免費、不用 API，用中文叫 AI 幫你用 Muse 和 Gemini 畫圖

這個資料夾讓你的 AI 助手（OpenCode、Claude Code…）可以幫你叫 **Muse** 和 **Gemini** 畫圖。
你只要用中文說「畫一張…」，圖就會存進 `img` 資料夾。

- **不用申請 API**、不用 API 金鑰：用的是你在網頁上登入的帳號，跟你自己打開網頁畫圖一樣。
- **不用寫程式、不用點任何程式檔**：下載、安裝、登入都由 AI 幫你做，你只要照它說的登入、按「允許」。
- **不會動到你平常用的 Chrome**：另外開一個專門給 AI 用的 Chrome 身分。

> 只支援 **Windows 10、11**，要有 **Google Chrome**。

---

## 目錄

1. [開始之前：先準備三樣東西](#1-開始之前先準備三樣東西)
2. [叫 AI 下載懶人包](#2-叫-ai-下載懶人包)
3. [在 OpenCode 打開懶人包資料夾](#3-在-opencode-打開懶人包資料夾)
4. [叫 AI 幫你設定（安裝、登入）](#4-叫-ai-幫你設定安裝登入)
5. [開始畫圖](#5-開始畫圖)
6. [常見問題：卡住了看這裡](#6-常見問題卡住了看這裡)
7. [這些程式在做什麼](#7-這些程式在做什麼)
8. [不想下載？叫你的 AI 自己寫一份](#8-不想下載叫你的-ai-自己寫一份)
9. [風險和授權](#9-風險和授權)

---

## 1. 開始之前：先準備三樣東西

1. **Muse 帳號**：到 <https://muse.ai/> 註冊。有邀請碼的話，**註冊後 48 小時內**到設定兌換，你和邀請你的人各得 10 億個 token（每個帳號只能兌換一次，超過 48 小時入口就不見了）：
   - 電腦網頁：左下角的選單 → **設定** → **一般** → **使用量** → **兌換邀請代碼**（英文介面是 Redeem invite code）
   - 手機 App：左上角的選單 → **設定** → **Redeem token**
2. **Google 帳號**：要用 Gemini 畫圖的話，用你平常的 Google 帳號就可以（只用 Muse 可以不用）。
3. **OpenCode 桌面版**（免費的 AI 助手）：
   - 到 <https://opencode.ai/> 往下捲，在 **Desktop** 按「**下載 Windows 版**」。大部分的電腦直接按就好；Snapdragon 處理器的筆電才要從旁邊的箭頭選 ARM64。
   - 點兩下下載的安裝檔，照預設一直按「下一步」，最後按「完成」。之後從桌面或開始功能表的 **OpenCode** 圖示點兩下打開。
   - 打開後，點對話框下面的**模型名稱**，在「選擇模型」清單裡挑一個寫著「**免費**」的。不用登入。
   - 有 Claude Code 的話也可以用，做法一樣。

> ⚠ Muse 和 Gemini 的小工具都**不是官方做的**。請先看 [第 9 節](#9-風險和授權)。

## 2. 叫 AI 下載懶人包

打開 OpenCode，把下面這句話整句複製，貼到對話框，按送出：

> 請幫我下載這個檔案：https://github.com/joumingt/ai-image-kit/releases/latest/download/ai-image-kit.zip ，解壓縮到 C:\ai-image-kit（打開這個資料夾就要看到 README.md），做完告訴我。

- 它問你可不可以執行、可不可以存取 `C:\ai-image-kit` 的話，按「**允許**」。
- 做完之後，`C:\ai-image-kit` 裡會有：

```
C:\ai-image-kit\
├─ AGENTS.md         給 AI 看的說明（OpenCode 會讀）
├─ CLAUDE.md         給 AI 看的說明（Claude Code 會讀）
├─ README.md         就是你正在看的這份
├─ 自己寫的提示詞.md  不想下載程式的人用
├─ img\              畫好的圖會放這裡
└─ tools\            程式（不用打開）
```

<details>
<summary>不想叫 AI 下載的話：自己下載</summary>

1. 下載 <https://github.com/joumingt/ai-image-kit/releases/latest/download/ai-image-kit.zip>（不要用網頁上綠色的 Code → Download ZIP，那個解出來的資料夾名稱不一樣）。
2. 在 zip 上按右鍵 →「全部解壓縮」，位置改成 **`C:\ai-image-kit`**，按「解壓縮」。不要放在 OneDrive、桌面、「文件」裡。

</details>

## 3. 在 OpenCode 打開懶人包資料夾

AI 要在這個資料夾裡，才讀得到 `AGENTS.md`、知道怎麼畫圖。

1. 在 OpenCode 對話框**下面**，點專案名稱（一開始是「**預設專案**」）。
2. 選「**新增專案**」。
3. 在跳出來的視窗，選 **C 槽**的 **`ai-image-kit`** 資料夾，按「**選擇資料夾**」。
4. 對話框下面的專案名稱變成 `ai-image-kit` 就對了。之後打開 OpenCode，從這裡切到 `ai-image-kit` 就好。

## 4. 叫 AI 幫你設定（安裝、登入）

在 `ai-image-kit` 這個專案裡，跟 AI 說：

> 幫我設定

AI 會照 `AGENTS.md` 一步一步做，每一步都會跟你說結果：

1. **安裝**：裝 uv（用 Windows 內建的 winget）和 muse-cli。它問你可不可以執行，按「**允許**」。第一次大約 1 到 3 分鐘。
2. **登入**：它會打開一個**新的 Chrome 視窗**，有 Muse 和 Gemini 兩個分頁。
   - 這是另一個「專門給 AI 用的 Chrome 身分」，跟你平常的 Chrome 分開，所以裡面什麼都沒登入，這是正常的。
   - 在 **Muse 分頁**登入 muse.ai。
   - 要用 Gemini 的話，在 **Gemini 分頁**登入 Google。跳出「要登入 Chrome 嗎？」「開啟同步？」：按**不用了**。
   - **兩個都登入好之後，把這個 Chrome 視窗整個關掉**（按右上角的 ✕）。⚠ 這一步最多人忘記：視窗開著的時候，程式讀不到登入狀態。
   - 回到 OpenCode，跟它說「**好了**」。
3. **確認**：它會檢查，看到「**Muse：登入成功**」就可以畫圖了。

> 登入只要做一次。過幾週如果出現「登入過期」，跟 AI 說「幫我重新登入」就好。

### 有好幾個 Muse 或 Google 帳號？

跟 AI 說「**我還有第二個帳號，幫我登入**」。它會再打開一個「第二個帳號專用」的 Chrome 視窗：在 Muse 分頁登入另一個 Muse 帳號、在 Gemini 分頁登入另一個 Google 帳號
（只有一種有第二個帳號的話，另一個分頁不用登入），登入好把視窗關掉、跟它說「好了」。第三個帳號也一樣。

之後畫圖時，**會先用剩最多的帳號；一個帳號的額度用完、或沒給圖，會自己換下一個帳號**，不用你做什麼。用完的帳號到它恢復的時間（Muse 每週、Gemini 5 小時或每週）就會再拿來用。

帳號多了以後，也可以跟 AI 說：

- 「**幫 2 號帳號取名叫公司的**」：之後訊息會寫「帳號 2（公司的）」，比較好認。
- 「**2 號帳號先不要用**」／「**2 號帳號恢復使用**」：暫時停用、再打開。
- 「**把 2 號帳號移除**」：AI 會先跟你確認。移除的是那個帳號專用的 Chrome 身分（丟到資源回收筒，後悔可以還原），畫好的圖不會動到。
- 「**列出我的帳號**」：每個帳號的編號、名字、有沒有登入。

### 想知道每個帳號還剩多少？

跟 AI 說「**還剩多少**」。它會一個帳號一個帳號查（一個帳號大約 15 秒），告訴你 Muse、Gemini 各還剩幾 %、什麼時候恢復。

### 不想打字？點桌面的「AI 畫圖」圖示

設定好之後，桌面上會有一個「**AI 畫圖**」圖示。點它會打開一個視窗：

- 每個帳號一張卡片，**條越滿代表剩越多**，旁邊寫「還很多／剩不多／用完了」和什麼時候恢復。打開時先顯示上次的數字，再在背景一個一個更新。
- 按「**＋ 新增帳號**」：會跳出新的 Chrome 視窗，照畫面上的三個步驟登入，**登入好把那個 Chrome 視窗關掉**，視窗會自己檢查、告訴你成功了沒。
- 按卡片右上角的「⋯」：取名字、重新登入、暫時不用、移除（會再問你一次）。

圖示不見了，跟 AI 說「**幫我建桌面圖示**」；想從 AI 打開視窗，跟它說「**打開畫面**」。
視窗開著的時候，AI 照樣可以畫圖。（畫圖、影片之後也會加進這個視窗。）

### 會自己更新嗎？怎麼看版本？

會。懶人包自己、和畫圖用的兩個工具（muse-cli、gemini-webapi；Muse 和 Gemini 的網站常改版，它們也常出新版），每天會自己在背景看一次：
有新版就**先試用**，確定能用才換；新版有問題就繼續用原本的，不會讓你突然畫不出圖。懶人包更新只換程式和說明，**`img` 裡的圖不會動**，帳號也不用重新登入。

- 想馬上更新：跟 AI 說「**幫我更新**」。
- 想知道現在是哪一版：跟 AI 說「**現在是哪一版**」。
- 2026 年 12 月 11 日下載的 v1.0.0 還沒有自動更新：請照第 2 節**重新下載一次**（先把 `img` 裡的圖搬到別的地方），之後就會自己更新。

## 5. 開始畫圖

在 `ai-image-kit` 這個專案裡，用中文跟 AI 說，例如：

> 用 Muse 畫一張：一隻橘貓趴在窗邊曬太陽，溫暖寫實，橫式 16:9，畫面裡不要有文字。

- 它會跑畫圖的程式，大約等 30 秒到 1 分鐘，圖會存在 `C:\ai-image-kit\img`。
- 想看的話，跟它說「**打開來看**」，它會幫你打開。
- 不滿意就直接說哪裡要改，例如「貓改成坐著，背景加一盆植物」，它會再畫一張。
- 要用 Gemini 就說「改用 Gemini 畫」。

### 做影片

跟 AI 說「**做一段影片：一隻柴犬在海邊沙灘上奔跑，夕陽，寫實，橫式 16:9**」。大約等 1 到 3 分鐘，影片（`.mp4`，大約 10 秒、有聲音）會存在 `img` 裡。

- Muse 免費方案也能做，一支大約用掉每週額度的 2%（跟畫圖算在一起）。
- Gemini 要說「用 Gemini 做影片」。Gemini 的影片另外算次數：Google 說 Pro 方案一天 3 支，免費方案很少或沒有。

### 不想用 AI，自己下指令也可以

在 `C:\ai-image-kit` 打開 PowerShell：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 setup
powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 login
powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 check
powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 draw "一隻橘貓趴在窗邊曬太陽，溫暖寫實，橫式 16:9"
powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 gemini "一隻橘貓趴在窗邊曬太陽，溫暖寫實，橫式 16:9"
powershell -NoProfile -ExecutionPolicy Bypass -File tools/kit.ps1 video "一隻柴犬在海邊沙灘上奔跑，夕陽，寫實，橫式 16:9"
```

### 描述怎麼寫比較好

- 寫清楚：**畫什麼、什麼風格（寫實、插畫、水彩…）、直的還是橫的（9:16、16:9）**。
- 不要文字的話，寫「**畫面裡不要有文字和商標**」：AI 畫的字常常是錯字。
- **不要畫真實的人**（明星、政治人物）和品牌商標：會被拒絕，也有法律問題。

### Muse 和 Gemini 怎麼選

| | Muse | Gemini |
|---|---|---|
| 額度 | 用 token（邀請碼送的） | 每天有免費額度 |
| 速度 | 一張大約 40 秒 | 一張大約 20 到 60 秒 |
| 圖檔 | `.webp` | `.jpg`（2048×2048） |

一個額度用完，就換另一個。跟 AI 說「Muse 不行就改用 Gemini」，它會自己換。

## 6. 常見問題：卡住了看這裡

| 看到的訊息或狀況 | 怎麼辦 |
|---|---|
| AI 說它不知道怎麼叫 Muse | OpenCode 開的不是 `ai-image-kit` 這個專案。照第 3 節，從對話框下面切到 `ai-image-kit` |
| 「專用的 Chrome 視窗還開著」 | 把 AI 開出來的那個 Chrome 視窗關掉，跟 AI 說「好了」 |
| 「還沒登入（或登入過期了）」 | 跟 AI 說「幫我重新登入」，在**那個新視窗**裡登入（不是你平常的 Chrome），登入好關掉 |
| AI 叫你貼 cookie、或要你打開「遠端偵錯」 | **不要照做**。跟它說「照 AGENTS.md 的做法，用 tools 裡的程式」 |
| AI 問可不可以執行指令、可不可以存取資料夾 | 按「允許」。它跑的都是 `tools/kit.ps1`，在做什麼看第 7 節 |
| 「找不到 Chrome」 | 先安裝 Google Chrome |
| 桌面上沒有「AI 畫圖」圖示、點了沒反應 | 跟 AI 說「幫我建桌面圖示」；懶人包搬到別的資料夾之後也要重建一次 |
| 「找不到 uv」「找不到 muse-cli」 | 跟 AI 說「幫我設定」 |
| 裝不起來、公司的電腦、看不懂的錯誤 | 跟 AI 說「**幫我檢查這台電腦**」。它會檢查 Chrome、網路、公司有沒有鎖住，告訴你要做什麼、或要請 IT 開放什麼（不需要管理員權限） |
| Muse 回了一段話，但沒有圖 | 描述寫清楚「畫一張圖」；或額度用完了，改用 Gemini |
| Gemini 說沒辦法畫 | 今天的免費額度可能用完了，或描述被拒絕（真人、品牌）。改描述或改用 Muse |
| 第一次跑很久 | 第一次要下載套件，等一下就好，之後就快了 |
| 出現「（自動更新：已經把 Muse 工具更新到 …）」 | 不用做什麼，畫圖工具自己更新好了 |
| PowerPoint 放不進 `.webp` 的圖 | 舊版 PowerPoint 不支援。跟 AI 說「把 img 裡的 webp 轉成 png」 |
| 防毒軟體擋住 | 這些程式只連 muse.ai、google.com 和安裝來源。不放心的話，看第 7 節它們在做什麼 |
| 免費模型不照做、一直出錯 | 換一個標「免費」的模型再試；或把第 2、4 節的步驟，一句一句跟它說 |

## 7. 這些程式在做什麼

全部都是開放原始碼，用記事本打開就看得到。

| 檔案 | 做什麼 |
|---|---|
| `tools/kit.ps1` | AI 執行的總入口。`setup`：沒有 uv 就用 winget（或 uv 官網的安裝程式）裝 uv，再用 uv 裝 muse-cli，最後在桌面建「AI 畫圖」捷徑（`shortcut` 可以重建）；`app`：打開視窗；其他指令（`login`、`check`、`draw`、`gemini`、`video`、`update`…）都交給 `tools/kit.py`（有自動更新試用過的版本時，用 `--with-requirements` 帶上） |
| `tools/doctor.ps1` | `doctor`：檢查這台電腦能不能用（PowerShell 執行原則、有沒有 Chrome、公司有沒有禁止 Chrome 遠端偵錯、程式會不會被擋、需要的網站連不連得上），只讀不改。`setup` 一開始也會跑 |
| `tools/kit.py` | Python 這邊的入口。`login`：用一個獨立的資料夾（`%USERPROFILE%\.ai-chrome`）開 Chrome，打開每個服務的登入頁（`login new` 新增一個帳號，第二個帳號的資料夾是 `.ai-chrome-2`）；`check`：確認每個帳號都讀得到登入狀態；`draw`：畫圖；`status`：剩多少；`accounts`：帳號取名、停用、移除 |
| `tools/app.py`、`tools/ui/` | 「AI 畫圖」視窗。一個只給這台電腦用的小網頁服務（只綁 127.0.0.1，別台電腦連不到、不用管理員權限），用 Chrome 的 App 模式打開，用它自己的 Chrome 身分（`%USERPROFILE%\.ai-image-kit\app-chrome`）。讀剩多少、檢查登入都是呼叫 `kit.py status`，跟 AI 下的指令同一套。別的網頁叫不動它（要有打開視窗時給的通行碼）。視窗關掉它就結束 |
| `tools/chrome_login.py` | **重點在這支**。在背景開那個專用的 Chrome 身分，從 Chrome 裡讀出網站的登入狀態（cookie），讀完就關掉。cookie 只放在記憶體裡 |
| `tools/accounts.py` | 有哪些帳號、各還剩多少、哪個帳號用完了到什麼時候恢復（記在 `.ai-chrome-state.json`，只有帳號編號、名字、數字和時間，沒有登入資料）；移除帳號時把專用 Chrome 身分丟到資源回收筒 |
| `tools/runner.py` | 畫圖時挑帳號：先用剩最多的；額度用完、或沒給圖，就換下一個 |
| `tools/status.py` | `kit status`：每個帳號還剩多少。Muse 是在背景打開 Muse 網頁的「訂閱」頁讀「已使用 N%」；Gemini 是登入時 Gemini 本來就會回傳用量 |
| `tools/services/` | 一個服務一個檔案。`muse.py`：把登入狀態交給 muse-cli 叫 Muse 畫圖、做影片（muse-cli 一定要從檔案讀 cookie，所以每次開一個暫存資料夾給它，**跑完整個刪掉**）；`gemini.py`：把登入狀態交給 gemini-webapi 叫 Gemini 畫圖、做影片（Google 不讓別的程式直接下載畫好的圖和影片，所以改用那個帳號的專用 Chrome 去拿） |
| `tools/updater.py` | 自動更新。懶人包自己：每天看一次這個 repo 的 Releases，有新版就下載、比對 SHA-256、解壓縮到暫存資料夾試跑，過了才換（先備份，換完不能跑就換回來；不碰 `img`）。畫圖工具：每天最多看一次 PyPI，有新版先用 uv 暫時下載來試（不花額度的檢查），能用才換、換不上去就裝回原本的版本。紀錄在 `%USERPROFILE%\.ai-image-kit\` |
| `VERSION`、`.github/workflows/release.yml` | 懶人包的版本。推 `v` 開頭的 tag 時，GitHub 自動打包 `ai-image-kit.zip` 和它的 SHA-256 發到 Releases；使用者的懶人包從這裡下載、比對 SHA-256、試跑過才換 |
| `tools/locks.py` | 好幾個程式同時跑時（例如背景更新和畫圖）排隊用同一個 Chrome 身分、同一個紀錄檔 |
| `tools/muse.py`、`tools/gemini.py` | 舊的用法（`uv run tools/muse.py draw …`）還能跑，內容轉給上面的程式 |
| `AGENTS.md`、`CLAUDE.md` | 給 AI 看的使用說明：要畫圖時跑哪個程式、不准叫你貼 cookie、出錯時怎麼跟你說 |

### 為什麼要「專用的 Chrome 身分」

- Windows 的 Chrome 會把登入資料**加密**。別的程式（包括 muse-cli、gemini-webapi）不能直接讀你平常那個 Chrome。
- 網路上其他做法：
  - 叫你手動複製 cookie：容易把登入資料外流，等於把帳號鑰匙交出去。
  - 在平常的 Chrome 打開「遠端偵錯」：開著的時候，電腦上的任何程式都能操作你的 Chrome，包括你登入的銀行和信箱。
- 這裡的做法：另外開一個**只登入 Muse 和 Google** 的 Chrome 身分。程式只碰這個身分，你平常的 Chrome 完全不碰。

## 8. 不想下載？叫你的 AI 自己寫一份

打開 **`自己寫的提示詞.md`**，把裡面的提示詞整段複製，貼給你的 AI 助手（OpenCode、Claude Code、Cursor…都可以）。
它會照著寫出一樣功能的程式。提示詞裡寫了每個會踩到的坑，AI 照著做就不會走冤枉路。

## 9. 風險和授權

- **muse-cli**（MIT 授權）和 **gemini-webapi**（AGPL-3.0 授權）都是社群做的開源工具，**不是 Muse、Google 官方的**。它們是模仿網頁的方式連線，平台可能認為違反使用條款，**帳號有被限制的風險，請自己評估**。
- 這個懶人包**不包含**它們的程式碼：安裝時從官方來源（PyPI）下載。uv 從 winget（微軟的套件來源）或 uv 官網安裝。
- **不要把專用 Chrome 身分的資料夾（`%USERPROFILE%\.ai-chrome`，還有第二個帳號的 `.ai-chrome-2`…）給別人**：裡面有你的登入狀態。
- 畫出來的圖要商業使用前，先看 Muse、Google 的使用條款。
- 不要拿來畫真實人物、冒充別人，或侵犯別人的商標和著作權。

## 授權

這個懶人包是 MIT 授權（見 `LICENSE`），© 2026 創意123。可以自由使用、修改、分享。
