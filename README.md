# IOL(인공수정체) 주문 포털 자동화 (Playwright)

MyAlcon(Adi Store / Okta Identity Engine)과 ZEISS ID(Azure AD B2C) 주문 포털을 대상으로 CSV 기반 인공수정체(IOL) 주문 준비를 자동화하는 Python + Playwright 프로젝트입니다.

## 프로젝트 구조

- `orders.xlsx` — Excel 드롭다운 주문서 템플릿 (`좌우안, 회사, 렌즈명(한글), 모델명(한글+숫자), 렌즈코드, 디옵터, 난시디옵터, 축, 주문수량, 비고`, 기본 입력 파일)
- `create_orders_excel.py` — `orders.xlsx` 템플릿 생성기
- `orders.csv` — CSV 형식 주문 목록 (`eye, manufacturer, lens_key, portal_model_code, diopter, cylinder, axis, quantity, patient_or_chart_note` — `orders.xlsx`가 없을 때 또는 `--csv` 지정 시 사용)
- `lenses.py` — 허용 렌즈 화이트리스트(`ALLOWED_LENSES`), 기본 포털 코드(`DEFAULT_PORTAL_MODEL_CODES`, `ZEISS_209` → `CT209`), 검색 후보(`PORTAL_CODE_HINTS`) 및 토릭 여부 정의
- `.env.example` — 환경변수 템플릿 (`PORTAL_URL`, `PORTAL_ID`, `PORTAL_PW`, `HEADLESS=false`, `DRY_RUN=true`, `MAX_RETRIES=1`, `TWO_FA_TIMEOUT_SEC=180`)
- `app.py` — CSV 유효성 검증, 요약표 출력, Playwright 브라우저 실행, 타임아웃 재시도, 스크린샷 저장 및 `LOGIN_OK`/`PENDING_CONFIRM`/`SKIP`/`ERROR` 로그 기록
- `validator.py` — 좌/우안(`OD`/`OS`)·허용 렌즈·토릭 정합성·도수/수량 범위 검증 및 CSV·당일 로그 중복 주문 탐지
- `portals.py` — MyAlcon / ZEISS 로그인 어댑터, 이메일/OTP/캡차/보안팝업 수동 대기, 장바구니 대조 검증(`model_code`/`eye`/`diopter`), `DRY_RUN` 최종 주문 차단 안전장치
- `selectors.json` — 실제 내장 브라우저로 검증한 로그인 셀렉터 및 커스터마이징 가능한 주문/장바구니 셀렉터
- `order_log.csv` — 실행 일시, 행 번호, 좌/우안(`eye`), 제조사, 렌즈, 포털코드, 도수, 난시, 축, 수량, 상태(`LOGIN_OK`/`SUCCESS`/`SKIP`/`ERROR`/`PENDING_CONFIRM`), 스크린샷 경로, 메시지 기록
- `mock_portal.py` — 실제 MyAlcon/ZEISS 로그인 DOM을 그대로 재현한 로컬 dry-run 테스트용 목업 포털

## 내장 브라우저로 확인한 실제 로그인 셀렉터

### 1. MyAlcon (`digital.myalcon.com` → `id.myalcon.com`)
- **디렉터리 (`https://digital.myalcon.com/directory`)**
  - OneTrust 쿠키 동의: `#onetrust-banner-sdk` → `button#onetrust-accept-btn-handler`
  - 국가 검색/선택: `input#directory-search`, `button.country-item__name:has-text("Korea")`
- **한국 스토어 랜딩 (`https://digital.myalcon.com/alconKR/ko_KR/KRW/login`)**
  - 고객 로그인 버튼: `button.loginButton` (`"고객으로 로그인"`)
- **MyAlcon ID (Okta Identity Engine 2단계 로그인, `id.myalcon.com`)**
  - 1단계 아이디 입력: `input[name="identifier"]` (동적 `#input27` 대신 안정 속성 사용)
  - 제출 버튼: `input[type="submit"][data-type="save"]`
  - 2단계 비밀번호 입력: `input[name="credentials.passcode"], input[type="password"]`

### 2. ZEISS ID (`b2c.zeiss.com`)
- **Azure AD B2C 단일 단계 로그인 (`#api[data-name="Unified"]`, `div.localAccount[role="form"]`)**
  - 아이디 입력: `#signInName` (`input#signInName[name="Sign in name"]`)
  - 비밀번호 입력: `#password` (`input#password[name="Password"]`)
  - 로그인 버튼: `#next` (`"로그인"`)
  - 오류 메시지: `.error.pageLevel[role="alert"]`, `.error.itemLevel[role="alert"]`
  - 참고: 페이지 내 숨겨진 OTP 요소가 존재하므로 `portals.py`는 **화면에 실제 표시된(`is_visible()`)** 요소만 수동 대기로 감지합니다.
  - 참고: ZEISS 한국 MED 온라인 샵 진입 URL은 `https://med-shop.zeiss.co.kr/`이며, 로그인 시 `b2c.zeiss.com`으로 자동 리다이렉트됩니다.

## 설치 및 실행

```bash
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
# .env 파일에 실제 PORTAL_ID / PORTAL_PW를 입력 (.env는 .gitignore 처리됨)
```

### 1) CSV 사전 검증만 실행
```bash
python3 app.py --validate-only
```

### 2) 자동 로그인 및 세션 저장만 먼저 확인 (2단계 인증 포함)
```bash
python3 app.py --login-only
```
- `.env`의 `PORTAL_ID` / `PORTAL_PW`로 자동 입력·로그인을 진행하며, MyAlcon 이메일 2단계 인증(OTP/확인 링크) 등이 뜨면 자동 제출하지 않고 일시 정지합니다. 인증 완료 후 `.sessions/*.json`에 세션을 저장합니다.

### 3) 실제 포털 Dry-Run 실행 (기본값 `DRY_RUN=true`)
```bash
python3 app.py
```
- `DRY_RUN=true`에서는 **검색 → 모델/도수 선택 → 장바구니 담기(주문서 직전)**까지만 진행하며, 최종 `'주문 확정/결제'` 버튼은 코드 차원에서 클릭이 차단됩니다.
- 2단계 인증(OTP/SMS), 캡차, 국내 보안프로그램 팝업이 나타나면 자동 제출하지 않고 현재 스크린샷을 저장한 뒤 사용자가 직접 완료할 때까지 일시 정지합니다.

### 3) 로컬 목업 포털로 End-to-End Dry-Run 검증
```bash
# 터미널 1
python3 mock_portal.py --port 8765

# 터미널 2
ALCON_PORTAL_URL=http://127.0.0.1:8765/alcon/directory \
ALCON_PORTAL_ID=demo@clinic.kr ALCON_PORTAL_PW=demo-pass \
ZEISS_PORTAL_URL=http://127.0.0.1:8765/zeiss/b2c/authorize \
ZEISS_PORTAL_ID=demo@clinic.kr ZEISS_PORTAL_PW=demo-pass \
HEADLESS=true DRY_RUN=true MIN_DELAY_SEC=0.3 MAX_DELAY_SEC=0.6 \
python3 app.py --no-session
```
