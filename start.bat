@echo off
chcp 65001 >nul
rem BAIZE TG INDEX 一键启动（Windows，双击即可）
cd /d %~dp0
if exist .env.local for /f "usebackq tokens=1,* delims==" %%a in (".env.local") do set %%a=%%b
if "%BAIZE_ADMIN_KEY%"=="" (
  for /f %%i in ('python -c "import secrets,string;print(''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(24)))"') do set BAIZE_ADMIN_KEY=%%i
  echo BAIZE_ADMIN_KEY=%BAIZE_ADMIN_KEY%>>.env.local
  echo 已自动生成后台口令并保存到 .env.local（只在本机，别发任何人）
)
python baize_tg_index.py seed
echo.
echo ===============================================
echo  BAIZE TG INDEX 已启动
echo  用户页：  http://127.0.0.1:8766
echo  后台：    http://127.0.0.1:8766/admin
echo  后台口令：%BAIZE_ADMIN_KEY%
echo  停止：    关掉这个窗口
echo ===============================================
echo.
if not "%BOT_TOKEN%"=="" start "BAIZE Bot" python baize_tg_index.py bot
python baize_tg_index.py serve
pause
