@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [안내] 먼저 1_최초설치.bat 를 실행해 환경을 설치해 주세요.
    pause
    exit /b 1
)

echo ============================================================
echo  IOL 주문 자동화 - 원클릭 목업 시연 (DRY_RUN=true)
echo  크롬 창이 자동으로 열리며 실제 결제/주문은 실행되지 않습니다.
echo ============================================================
".venv\Scripts\python.exe" demo.py --slow
echo.
pause
