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
| [image-use](https://github.com/leeguooooo/image-use) | ChatGPT | 424★／12/12／MIT | ✓ | ✓ 天天更新、有 CI、Windows 有修過 | 圖 ✓、影片 ✗ | ✗ 只認得「用完了」的訊息 | △ | △ | △ | **有條件合格**：先驗證登入 |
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

## Grok

- 兩個工具功能都很合（圖、影片，grokcli 還讀得到剩多少），登入是 xAI 的 OAuth（打開瀏覽器登入，不用貼東西）。
- 但都只有幾十顆星，壞了不一定有人修；而且要付費的 SuperGrok 或 X Premium+。
- 半年後再看一次：星數、更新頻率、有沒有比較多人用的工具出現。

## 結論

- **ChatGPT（image-use）**：開票，先做可行性驗證（兩種登入哪一種能配合專用 Chrome、多帳號），能做才接進來，不能就在票裡寫清楚為什麼。
- **Grok**：先不做，半年後重查。
- 其他：不收（停了、封存、要架伺服器或要貼 sessionid）。
