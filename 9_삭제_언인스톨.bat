@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================================
echo  IOL 주문 자동화 - Windows 언인스톨 / 설치 환경 정리
echo ============================================================
echo.
echo [기본 삭제 대상]
echo  - .venv\          (Python 가상환경 및 설치된 패키지)
echo  - .sessions\      (저장된 포털 로그인 세션/쿠키)
echo  - __pycache__\    (Python 캐시)
echo.
set /p "CONFIRM=설치된 가상환경과 세션을 삭제하시겠습니까? (Y/N): "
if /i not "%CONFIRM%"=="Y" (
    echo 취소되었습니다.
    pause
    exit /b 0
)

if exist ".venv" (
    echo [1/3] .venv 삭제 중...
    rmdir /s /q ".venv"
)
if exist ".sessions" (
    echo [2/3] .sessions 삭제 중...
    rmdir /s /q ".sessions"
)
if exist "__pycache__" (
    echo [3/3] __pycache__ 삭제 중...
    rmdir /s /q "__pycache__"
)

echo.
set /p "DEL_BROWSER=Playwright Chromium 브라우저 캐시(%LOCALAPPDATA%\ms-playwright)도 삭제할까요? (Y/N): "
if /i "%DEL_BROWSER%"=="Y" (
    if exist "%LOCALAPPDATA%\ms-playwright" (
        echo Chromium 브라우저 캐시 삭제 중...
        rmdir /s /q "%LOCALAPPDATA%\ms-playwright"
    ) else (
        echo 삭제할 Chromium 브라우저 캐시가 없습니다.
    )
)

echo.
set /p "DEL_DATA=계정(.env), 스크린샷(screenshots), 로그(order_log.csv)도 삭제할까요? (Y/N): "
if /i "%DEL_DATA%"=="Y" (
    if exist ".env" del /f /q ".env"
    if exist "order_log.csv" del /f /q "order_log.csv"
    if exist "screenshots" rmdir /s /q "screenshots"
    echo .env / screenshots / order_log.csv 삭제 완료
)

echo.
echo ============================================================
echo  언인스톨 정리가 완료되었습니다!
echo  프로그램 폴더 전체를 완전히 지우려면 이 창을 닫은 뒤
echo  현재 폴더를 휴지통으로 삭제해 주세요.
echo ============================================================
pause
