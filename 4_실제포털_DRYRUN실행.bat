@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [안내] 먼저 1_최초설치.bat 를 실행해 환경을 설치해 주세요.
    pause
    exit /b 1
)

if not exist ".env" (
    echo [안내] .env 파일이 없습니다. .env.example을 복사해 계정을 입력해 주세요.
    pause
    exit /b 1
)

echo ============================================================
echo  실제 포털 DRY_RUN 실행 (장바구니 대조까지만 진행, 주문 확정 차단)
echo ============================================================
".venv\Scripts\python.exe" app.py --dry-run --headed
echo.
pause
