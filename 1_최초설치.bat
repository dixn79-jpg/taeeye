@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================================
echo  IOL 주문 자동화 - Windows 최초 환경 설치
echo ============================================================

set "PY_CMD="
where py >nul 2>nul && set "PY_CMD=py -3"
if not defined PY_CMD (
    where python >nul 2>nul && set "PY_CMD=python"
)

if not defined PY_CMD (
    echo [오류] Python 3가 설치되어 있지 않습니다.
    echo https://www.python.org/downloads/ 에서 Python 3.10 이상을 설치하고
    echo 설치 화면에서 "Add python.exe to PATH" 를 반드시 체크해 주세요.
    pause
    exit /b 1
)

echo [1/4] 가상환경(.venv) 생성 중...
if not exist ".venv\Scripts\python.exe" (
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [오류] 가상환경 생성 실패. Python 설치를 확인해 주세요.
        pause
        exit /b 1
    )
)

echo [2/4] 필수 패키지(playwright, python-dotenv) 설치 중...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [오류] 패키지 설치에 실패했습니다.
    pause
    exit /b 1
)

echo [3/4] Playwright Chromium 브라우저 설치 중...
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 (
    echo [오류] Chromium 설치에 실패했습니다.
    pause
    exit /b 1
)

echo [4/4] .env 설정 파일 준비...
if not exist ".env" (
    copy /Y ".env.example" ".env" >nul
    echo .env.example을 .env로 복사했습니다. 실제 실행 전 메모장으로 계정을 입력하세요.
) else (
    echo 기존 .env 파일이 이미 존재합니다.
)

echo.
echo ============================================================
echo  설치 완료! 이제 2_목업시연_실행.bat 를 더블클릭해 시연해 보세요.
echo ============================================================
pause
