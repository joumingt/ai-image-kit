@echo off
chcp 65001 >nul
echo ==============================
echo   AI 畫圖懶人包：登入
echo ==============================
echo.
echo 等一下會跳出一個「新的 Chrome 視窗」，這是專門給 AI 用的 Chrome 身分，
echo 跟你平常的 Chrome 分開，所以裡面什麼都沒登入，這是正常的。
echo.
echo   1. 在 Muse 分頁登入 muse.ai
echo   2. 在 Gemini 分頁登入 Google（只用 Muse 可以跳過）
echo      跳出「要登入 Chrome 嗎」「開啟同步」，按「不用了」
echo   3. 兩個都登入好，把這個 Chrome 視窗整個關掉（右上角的 X）
echo      視窗開著的時候，程式讀不到登入狀態！
echo.
pause
start "" chrome --user-data-dir="%USERPROFILE%\.ai-chrome" --no-first-run --no-default-browser-check https://muse.ai/ https://gemini.google.com/app
if errorlevel 1 (
  echo [錯誤] 打不開 Chrome。請先安裝 Google Chrome。
  pause
  exit /b 1
)
echo.
echo 登入好、把那個 Chrome 視窗關掉之後，雙擊「3-確認登入.bat」。
pause
