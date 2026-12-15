# 設計稿

「AI 畫圖」視窗（`tools/app.py`、`tools/ui/`）每個畫面長什麼樣子。結構跟 SeaglowKitchen 的設計稿一樣。

- **先畫設計稿，再寫程式**；寫的時候照這裡的畫面。
- 設計稿是給做視窗的人（AI）照著做的，不需要 repo 擁有者審。
- 設計稿只放在這個資料夾，跟程式一起進版控。發版的 zip 不會帶 `docs/`。

看的方式（兩種都可以）：

- 網站：**https://joumingt.github.io/ai-image-kit/**（教科書在 `book/`）。推到 main 後由 `.github/workflows/design-site.yml` 自動更新，大約 1 分鐘。
  第一次要在 repo 的 Settings → Pages → Build and deployment → Source 選「GitHub Actions」（只要設一次）。
- 本機：直接用瀏覽器打開 **`設計稿.html`**（雙擊就好，不用架伺服器、不用登入）。

- 左邊照主題分類（畫圖與作品、做影片、帳號與剩多少、新增帳號與登入、空的狀態、錯誤與提醒）。最新的排前面。
- 每張稿子自己一個檔（`板/`），捲到畫面附近才載入。
- 上面「找稿子」打票號或名字，可以跨分類找；「大小」調縮放；點標題會在新分頁開那一張原尺寸。
- 沒參與的人想從頭讀：打開 `book/index.html`（設計稿教科書）。第 0 章是設計原則，後面照使用者會走的路分章。
- 規範本身（給誰用、用字、顏色、插圖）在 `docs/art-style.md`。

## 內容

| 位置 | 是什麼 |
| --- | --- |
| `設計稿.html` | **看這個**（目錄＋看稿）。由下面的原始檔產生（`tools/design/build_viewer.py`），不要手改 |
| `板/<名字>.html` | 每張稿子轉成的一般網頁（產生的，不要手改） |
| `book/` | 設計稿教科書：目錄、第 0 章設計原則（`docs/art-style.md`＋`說明/`）、照主題分章、一張一頁。`tools/design/build_book.py` 產生（add_board 會自動跑），不要手改 |
| `project/canvas.json` | 有哪些稿子、主題（`pages`）、順序 |
| `project/Main.dc.html` | 總覽 |
| `project/a_*.dc.html` | 已經做好的畫面，用視窗的實際截圖（假資料）排成一排 |
| `project/n01_*`～`n24_*.dc.html` | 一張一個畫面（視窗 1100×720，外面加上票號、標題、一句話，下面是給做的人的說明），左上角是 GitHub 的票號 |
| `素材/圖/` | 稿子用到的圖：插圖、Muse 畫的範例作品（都是 `kit draw` 畫的） |
| `素材/截圖/` | 已經做好的畫面的截圖（假資料） |
| `說明/` | 比較長的設計說明（為什麼這樣做），教科書第 0 章會收進去 |
| `blobs.json` | 稿子裡 `/_blob/<id>` 對應哪個素材檔（產生 `設計稿.html` 時換成相對路徑） |

票號就是 GitHub 的 issue。票裡寫規格，設計稿畫長相；兩邊不一樣時以最後決定的為準，並把另一邊改掉。

## 加一張、改一張

1. 改或新增 `project/<名字>.dc.html`，再用 `python tools/design/add_board.py <名字> <主題 id> "<票號> <標題>"` 登記。
   - 主題 id 見 `canvas.json` 的 `pages`：draw、video、transcribe、accounts、lang、login、empty、errors、ui。
   - 稿子檔案最後要有 `"$preview":{"width":…,"height":…}` 那段 script，截圖與看板才知道多大。
   - 用到新的圖：放進 `素材/圖/`，在 `blobs.json` 加一個 32 位十六進位的 id 對應它，稿子裡寫 `/_blob/<id>`。
2. 自己檢查：

   ```bash
   uv run tools/design/render_boards.py n07_drawing n08_done   # 不給名字＝全部 n*.dc.html
   ```

   截圖放在 `docs/設計稿/_截圖檢查/`（不進版控），會印出被截斷的文字，以及實際高度跟 `$preview` 不一樣的稿子。
   看過字夠大、沒有擠、沒有被蓋住才算畫完。
3. 重新產生 `設計稿.html`、`板/`、`book/`（add_board 會自動跑），連同原始檔一起 commit：

   ```bash
   python tools/design/build_viewer.py    # --check 只檢查是不是最新的
   python tools/design/build_book.py      # --check 同上
   ```

## 公開前把關

這個 repo 是公開的，設計稿網站也是公開的。commit 前跑一次（網站發布前也會自動跑，沒過就不發布）：

```bash
python tools/design_publish_check.py
```

它會掃 `設計稿.html`、`板/`、`book/`、`project/`、`說明/`、`docs/art-style.md`，找到下面這些就擋下：

- email（`example.com` 以外）
- 手機號碼、IP、內網主機名
- 帶使用者名稱的路徑（使用者資料夾底下的完整路徑；要寫路徑就寫 `%USERPROFILE%`）

稿子和截圖裡一律用假資料：

- 帳號只寫編號和假名字（「帳號 2（公司的）」）。
- 剩多少用假的數字。
- 不貼真的帳號、方案和用量。

## 為什麼原始檔是 .dc.html

這是 claude.ai「設計稿」（Design 類型的 Artifact）的格式：`<x-dc>` 裡面的 `<helmet>` 放樣式，後面是畫面。
跟 SeaglowKitchen 一樣保留這個格式，之後想放上線可以原封不動發佈。平常不用管這件事，用 `設計稿.html` 看就好。
