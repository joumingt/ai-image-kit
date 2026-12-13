# 評估：其他 AI 的非官方畫圖、影片工具（#13）

2026-12-13 查的。看了 GitHub 上的星數、最近更新、授權、README，和主要候選的程式碼（Windows 支援、登入、剩多少）。
**都還沒用真的帳號實測**（要使用者的帳號）。網站和工具變得很快，半年後要重查。

## 標準（#13）

1. 不是官方工具：用一般網頁帳號（訂閱）登入，不用 API 金鑰、不用綁信用卡。官方 CLI 不收。
2. 很多人在用、最近還有更新，壞了會有人修。
3. 能畫圖或做影片。
4. 最好讀得到剩餘額度。
5. 可以多帳號（一個帳號一份登入資料）。
6. 登入方式能配合懶人包：最好沿用專用 Chrome 身分；不能要使用者複製、貼上 cookie 或金鑰。
7. 授權允許這樣用；也要評估帳號被停權的風險。

對照：現在用的 [muse-cli](https://github.com/nikships/muse-cli)（202★、MIT、12/11 還有更新）、[Gemini-API](https://github.com/HanaokaYuzu/Gemini-API)（gemini-webapi，3910★、AGPL-3.0、11/16）。

## 比較

| 候選 | 服務 | ★／最近更新／授權 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 結論 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [image-use](https://github.com/leeguooooo/image-use) | ChatGPT | 424★／12/12／MIT | ✓ | ✓ 天天更新、有 CI、Windows 有修過 | 圖 ✓、影片 ✗ | ✗ 只認得「用完了」的訊息 | △ | △ | △ | 有條件合格 → **驗證後先不接**（#17，見下面） |
| [codex-imagegen-cli](https://github.com/jdmnk/codex-imagegen-cli) | ChatGPT | 50★／11/23／Apache-2.0 | ✓ | △ 人少 | 圖 | ✗ | △ | △ 要 codex login | △ | 跟 image-use 同一條路，比較少人用 |
| [gpt-image-cli](https://github.com/hffmnnj/gpt-image-cli)、fuckinggen | ChatGPT | 0★ | ✓ | ✗ | 圖 | ✗ | △ | △ | ？ | 不收 |
| [grok-cli（Moore）](https://github.com/Moore-developers/grok-cli) | Grok | 52★／8/13／MIT | ✓ | ✗ 人少 | 圖 ✓ 影片 ✓ | △ 有 usage | △ | △ OAuth | △ | 觀察中 |
| [grokcli（ele-yufo）](https://github.com/ele-yufo/grokcli) | Grok | 11★／10/21／MIT | ✓ | ✗ 人少 | 圖 ✓ 影片 ✓ | ✓ quota 指令 | △ | △ OAuth | △ | 觀察中（功能最合，但太少人用） |
| [jimeng-api](https://github.com/iptag/jimeng-api) 和它的 fork | 即夢／Dreamina | 1042★，**已封存**（3/2）；fork 個位數★／GPL-3.0 | ✓ | ✗ | 圖 ✓ 影片 ✓ | ✗ | ✓ | △ 要 sessionid | ✗ 要架伺服器 | 不收 |
| [doubao-free-api](https://github.com/Bitsea1/doubao-free-api) | 豆包 | 226★／2025-12／GPL-3.0 | ✓ | ✗ 一年沒更新 | 圖 | ✗ | ✓ | △ | ✗ | 不收 |
| [meta-ai-api](https://github.com/Strvm/meta-ai-api) | Meta AI | 410★／2024-11 | ✓ | ✗ 停了 | 圖 | ✗ | ？ | ？ | ？ | 不收 |
| [BingImageCreator](https://github.com/acheong08/BingImageCreator) | Bing／Copilot | 302★，**已封存**（2023） | ✓ | ✗ | 圖 | ✗ | ✓ | ？ | — | 不收 |
| 可靈、海螺 | — | 找不到還有人維護的 | | | | | | | | 不收 |

## ChatGPT（image-use）細節

- 兩種畫法：
  - **web**：開 chatgpt.com 照一般方式畫，免費帳號也能畫，不花 Codex 額度。要靠同一個作者的 [chrome-use](https://github.com/leeguooooo/chrome-use)（Chrome 擴充功能＋native messaging）去操作**已經登入的 Chrome**。
    懶人包的專用 Chrome 是另外的資料夾、平常是關著的，要裝擴充功能、而且畫圖時要開著，不知道能不能配合。
  - **codex**：不用開瀏覽器，直接打 ChatGPT 內部的 `backend-api/codex`。登入資料讀 `~/.codex/auth.json`（固定在使用者資料夾，多帳號要每個帳號換一個家目錄來跑），
    這個檔案要先用**官方的 Codex CLI** `codex login` 產生，而且大概要付費方案（Plus 以上）。
- 讀不到剩多少：只有被擋的時候認得出「用完了」。
- README 寫明：打的是沒有公開的內部端點，OpenAI 隨時可能改；不要拿訂閱去做公開的畫圖服務。懶人包是使用者自己用自己的帳號，風險跟 Muse、Gemini 差不多。
- 沒有影片（Sora 沒有這類工具）。

## ChatGPT（image-use）驗證結果（#17）

2026-12-13 驗證：讀了 image-use 0.35.2 和 chrome-use 1.5.310 的程式碼和說明。**沒有執行**（要在使用者電腦裝兩個第三方程式去操作已經登入的 Chrome，
也要使用者的 ChatGPT 帳號），所以下面是「照程式碼看」的結果。

**codex 畫法：不收。** `~/.codex/auth.json` 只能用官方 Codex CLI 的 `codex login` 產生。懶人包自己在專用 Chrome 跑那個 OAuth 流程，
等於假裝成 Codex 程式去登入，不做。這條也要付費方案、每張圖都扣 Codex 額度。

**web 畫法：技術上大概可以，但先不接。**

- 可以不用擴充功能：chrome-use 的 `--profile <資料夾>` 會自己用那個 Chrome 身分開一個 Chrome 來操作，
  跟懶人包讀登入狀態用的是同一種方式（專用身分、遠端偵錯），不會碰到使用者平常的 Chrome。
  image-use 會把 `--profile` 傳給 chrome-use；它在 Windows 上不會自己找 Chrome 身分（只認得 macOS、Linux 的資料夾），所以要由懶人包傳專用身分的路徑。
- 擴充功能那條路比較麻煩：每個帳號要手動到 Chrome 線上應用程式商店按一次安裝，還要在登錄檔（HKCU，不用管理員）登記 native messaging；公司電腦常擋擴充功能。

先不接的原因：

1. **要多裝、多維護兩個第三方程式**：chrome-use（Rust 執行檔，幾乎每天一版）和 image-use（一個 7000 多行的 Python 檔，也是天天更新）。
   自動更新、先試用才換，都要再多做兩套；兩個任何一個改壞，ChatGPT 就不能畫。
2. **每畫一張都會跳出一個看得到的 Chrome 視窗**：不能藏起來（無頭模式會被 Cloudflare 擋），畫圖的一兩分鐘使用者不能碰它；那個帳號的專用 Chrome 也要讓給它。
   這對沒有程式背景的使用者很容易誤會、誤關。
3. **不能同時畫**：image-use 一台電腦同時只開一個 chatgpt.com 視窗（它自己的鎖），好幾個 ChatGPT 帳號也只能排隊，跟 #16 的「分給不同帳號同時畫」不合。
4. **會改到使用者的 ChatGPT 帳號**：它會在帳號裡建一個叫「imagegen」的專案來放畫圖的對話。
5. **讀不到剩多少**：`kit status` 只能顯示「看不到剩多少」；免費帳號一天能畫的張數很少，用完的時間也看不到，挑帳號、換帳號只能等被擋才知道。

換來的是一個讀不到剩多少、不能同時畫、每張都要開視窗的服務，維護成本比好處大。

**什麼情況再考慮**：使用者真的需要 ChatGPT 的圖（例如 Muse、Gemini 都畫不出想要的），或 image-use 出現不用開視窗的網頁畫法，
或有比較多人用、能讀剩多少的工具出現。到時候先在一個帳號實測（使用者在專用 Chrome 登入 ChatGPT、同意裝這兩個程式），過了才做 #17 列的那些
（`tools/services/chatgpt.py`、`kit login` 的 ChatGPT 分頁、`kit setup`、自動更新、視窗、說明）。

## Grok

- 兩個工具功能都很合（圖、影片，grokcli 還讀得到剩多少），登入是 xAI 的 OAuth（打開瀏覽器登入，不用貼東西）。
- 但都只有幾十顆星，壞了不一定有人修；而且要付費的 SuperGrok 或 X Premium+。
- 半年後再看一次：星數、更新頻率、有沒有比較多人用的工具出現。

## 結論

- **ChatGPT（image-use）**：#17 驗證過了，**先不接**：codex 要官方 CLI 登入；web 每張都要開看得到的 Chrome 視窗、不能同時畫、讀不到剩多少，
  還要多維護兩個天天更新的工具。什麼情況再考慮見上面「驗證結果」。
- **Grok**：先不做，半年後重查。
- 其他：不收（停了、封存、要架伺服器或要貼 sessionid）。
