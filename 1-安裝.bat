@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==============================
echo   AI 畫圖懶人包：安裝
echo ==============================
echo.
if not exist "tools\muse.py" (
  echo [錯誤] 找不到 tools 資料夾。你可能是在 zip 裡面雙擊的：請先「全部解壓縮」，再到解壓縮出來的資料夾雙擊。
  pause
  exit /b 1
)
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul
if errorlevel 1 (
  echo [1/3] 安裝 uv（從 astral.sh 官方）...
  powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
) else (
  echo [1/3] 已經有 uv，跳過
)
where uv >nul 2>nul
if errorlevel 1 (
  echo [錯誤] uv 沒有裝好。請把畫面截圖，或關掉這個視窗再雙擊一次。
  pause
  exit /b 1
)
echo.
echo [2/3] 安裝 muse-cli ...
uv tool install --upgrade muse-cli
if errorlevel 1 (
  echo [錯誤] muse-cli 沒有裝好。請確認網路，再雙擊一次。
  pause
  exit /b 1
)
uv tool update-shell >nul 2>nul
echo.
echo [3/3] 先下載畫圖要用的套件（第一次比較久）...
uv run tools\muse.py --help >nul
uv run tools\gemini.py --help >nul
echo.
echo ==============================
echo   安裝完成
echo   下一步：雙擊「2-登入.bat」
echo   已經打開的終端機、OpenCode 請關掉再開
echo ==============================
pause
