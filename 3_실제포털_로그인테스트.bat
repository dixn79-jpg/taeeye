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
    echo [안내] .env 파일이 없습니다. 1_최초설치.bat 실행 후 .env에 계정을 입력하세요.
    pause
    exit /b 1
)

echo ============================================================
echo  실제 포털 자동 로그인 테스트 (--login-only, 장바구니 미조작)
echo  2단계 이메일/OTP 인증 화면이 뜨면 완료 후 이 창에서 Enter를 누르세요.
echo ============================================================
".venv\Scripts\python.exe" app.py --login-only --headed
echo.
pause
