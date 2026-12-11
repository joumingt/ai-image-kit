@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
echo ==============================
echo   AI 畫圖懶人包：確認登入
echo ==============================
echo.
echo 檢查 Muse ...
uv run tools\muse.py status >nul
if errorlevel 1 (
  echo Muse：沒有成功，照上面的訊息做
) else (
  echo Muse：登入成功
)
echo.
echo 檢查 Gemini ...
uv run tools\gemini.py check >nul
if errorlevel 1 (
  echo Gemini：沒有成功，照上面的訊息做（只用 Muse 的話可以不管）
) else (
  echo Gemini：登入成功
)
echo.
pause
