# 給 AI 助手的說明：AI 畫圖懶人包

你在一個「AI 畫圖懶人包」資料夾裡。使用者多半**沒有程式背景**：說話要白話，一次只叫他做一件事，告訴他按哪裡。

## 使用者要畫圖時

1. **預設用 Muse**：

   ```
   uv run tools/muse.py draw "<描述>"
   ```

2. **Muse 失敗、沒收到圖、或使用者指定 Gemini**，改用 Gemini：

   ```
   uv run tools/gemini.py draw "<描述>"
   ```

3. 畫好的圖在 `img/`。跟使用者說檔名，告訴他到 `img` 資料夾看。
4. 一張要 20 到 60 秒，先跟使用者說「畫圖中，大約要等一分鐘」。指令的逾時至少給 6 分鐘。

### 描述怎麼寫

- 照使用者說的寫，用中文就可以。沒講清楚的補上：**風格**（寫實、插畫…）、**比例**（直式 9:16、橫式 16:9、方形 1:1）。
- 使用者沒說要文字的話，加上「畫面裡不要有文字和商標」。
- 不畫真實的人物（明星、政治人物）、不畫品牌商標。使用者要求的話，跟他說會被拒絕、也有法律問題，建議改成一般的描述。

## 登入：一定照這個做

登入狀態是從一個**專用的 Chrome 身分**（`%USERPROFILE%\.ai-chrome`）讀的，`tools/chrome_login.py` 會處理。

- ❌ **不要叫使用者複製、貼上 cookie**，也不要打開、印出 cookie。
- ❌ 不要跑 `muse-cli auth export`，不要叫使用者裝 Firefox、agent-browser，或在 Chrome 打開「遠端偵錯」。
- ❌ 不要直接跑 `muse-cli`：一定透過 `uv run tools/muse.py …`，它才會帶登入狀態。
- 程式說讀不到登入狀態時，**照錯誤訊息**跟使用者說要做什麼。常見的三種：
  - 「專用的 Chrome 視窗還開著」→ 請他把那個 Chrome 視窗關掉，再試一次。
  - 「還沒登入（或登入過期了）」→ 請他雙擊 `2-登入.bat`，在跳出來的**新 Chrome 視窗**裡登入（不是他平常的 Chrome），登入好把視窗關掉。
  - 「找不到 muse-cli」→ 請他雙擊 `1-安裝.bat`，裝好之後把終端機和你（AI 助手）都關掉再開。

## 其他指令

- 確認登入：`uv run tools/muse.py status`、`uv run tools/gemini.py check`
- muse-cli 的其他功能，一樣在前面加 `uv run tools/muse.py`，例如 `uv run tools/muse.py history --limit 3`

## 不要做的事

- 不要修改 `tools/` 裡的程式，除非使用者明確要你改。
- 不要刪除 `img/` 裡的圖，除非使用者明確要你刪。
- 圖是 `.webp`，使用者要放進舊版 PowerPoint 時，幫他轉成 `.png`。
