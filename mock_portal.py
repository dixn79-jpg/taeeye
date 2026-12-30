#!/usr/bin/env python3
"""로컬 Dry-Run 테스트용 목업 IOL 주문 포털 서버.

실제 내장 브라우저로 확인한 MyAlcon(디렉터리 -> 한국 랜딩 -> Okta 2단계)과
ZEISS ID(Azure AD B2C #api, #signInName, #password, #next)의 로그인 DOM 구조를
그대로 재현하고, 로그인 이후 IOL 검색 → 모델/도수/난시 선택 → 장바구니 담기 →
주문서 직전('주문 확정 / 결제' 버튼 포함) 흐름을 End-to-End로 검증합니다.
"""

from __future__ import annotations

import argparse
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

STATE: dict = {
    "alcon_cart": [],
    "zeiss_cart": [],
    "final_orders_submitted": 0,
}

CATALOG = {
    "alcon": [
        {"model": "Clareon CNA0T0", "type": "Monofocal", "diopters": ["+19.5", "+20.0", "+20.5", "+21.0", "+21.5", "+22.0"]},
        {"model": "Clareon Toric CNW0T3", "type": "Toric Mono", "diopters": ["+19.5", "+20.0", "+20.5", "+21.0", "+21.5", "+22.0"], "cylinders": ["1.50", "2.25", "3.00"]},
        {"model": "AcrySof IQ PanOptix TFNT00", "type": "PanOptix", "diopters": ["+18.0", "+19.5", "+20.0", "+21.0", "+22.0"]},
        {"model": "AcrySof IQ PanOptix Toric TFNT30", "type": "PanOptix Toric", "diopters": ["+19.5", "+20.0", "+21.0", "+22.0"], "cylinders": ["1.50", "2.25", "3.00"]},
        {"model": "AcrySof IQ Vivity DFT015", "type": "Vivity", "diopters": ["+19.5", "+20.0", "+21.0", "+22.0"]},
        {"model": "Clareon PanOptix CNWTT0", "type": "Clareon PanOptix", "diopters": ["+19.5", "+20.0", "+21.0", "+22.0"]},
        {"model": "Clareon PanOptix Toric CNWTT3", "type": "Clareon PanOptix Toric", "diopters": ["+19.5", "+20.0", "+21.0", "+22.0"], "cylinders": ["1.50", "2.25", "3.00"]},
        {"model": "Clareon Vivity CNWET0", "type": "Clareon Vivity", "diopters": ["+19.5", "+20.0", "+21.0", "+22.0"]},
        {"model": "Clareon Vivity Toric CNWET3", "type": "Clareon Vivity Toric", "diopters": ["+19.5", "+20.0", "+20.5", "+21.0", "+22.0"], "cylinders": ["1.50", "2.25", "3.00"]},
    ],
    "zeiss": [
        {"model": "CT209 (CT209M)", "type": "Monofocal 209", "diopters": ["+19.5", "+20.0", "+20.5", "+21.0", "+21.5", "+22.0"]},
    ],
}

COMMON_STYLE = """
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 0; background: #f4f6f9; color: #1f2937; }
  header { background: #0f2942; color: #fff; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; }
  main { max-width: 1080px; margin: 24px auto; padding: 24px; background: #fff; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.06); }
  .btn, button, input[type=submit] { background: #005eb8; color: #fff; border: none; padding: 10px 16px; border-radius: 6px; cursor: pointer; font-size: 14px; }
  .btn-danger { background: #dc2626; }
  .btn-secondary { background: #4b5563; }
  input[type=text], input[type=password], input[type=number], input[type=search], select { padding: 8px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 14px; }
  .grid { display: grid; grid-template-columns: 2fr 1fr; gap: 20px; }
  .card { border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; margin-bottom: 12px; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 12px; background: #e0f2fe; color: #0369a1; font-size: 12px; }
  .toast { background: #dcfce7; border: 1px solid #16a34a; color: #166534; padding: 10px 14px; border-radius: 6px; margin-bottom: 14px; }
  .cart-box { background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 14px; }
  .hidden { display: none; }
</style>
"""


def _render_alcon_directory() -> str:
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>Adi Store (Mock)</title>{COMMON_STYLE}</head><body>
    <header><strong>MyAlcon Adi Store — Directory (Mock)</strong></header>
    <div id="onetrust-banner-sdk" style="background:#111827;color:#fff;padding:12px 24px;display:flex;justify-content:space-between;align-items:center;">
      <span>Your Privacy Choices (Mock OneTrust Banner)</span>
      <button id="onetrust-accept-btn-handler" onclick="document.getElementById('onetrust-banner-sdk').style.display='none'">Accept Cookies</button>
    </div>
    <main>
      <h2>Discover Adi Store · Choose a location</h2>
      <input id="directory-search" class="search-input" type="text" placeholder="Search country..." oninput="filterCountries(this.value)" />
      <div style="margin-top:16px;display:flex;gap:10px;flex-wrap:wrap;">
        <button class="country-item__name" onclick="location.href='/alcon/kr/login'">Korea</button>
        <button class="country-item__name" onclick="location.href='/alcon/kr/login'">Japan</button>
        <button class="country-item__name" onclick="location.href='/alcon/kr/login'">United States</button>
      </div>
    </main>
    <script>
      function filterCountries(q) {{
        document.querySelectorAll('button.country-item__name').forEach(btn => {{
          btn.style.display = btn.textContent.toLowerCase().includes(q.toLowerCase()) ? '' : 'none';
        }});
      }}
    </script></body></html>"""


def _render_alcon_kr_landing() -> str:
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>Alcon 랜딩 페이지 (Mock)</title>{COMMON_STYLE}</head><body>
    <header><strong>Alcon Korea Adi Store (Mock)</strong></header>
    <main>
      <h2>Alcon 인공수정체(IOL) 주문 포털</h2>
      <p>검증된 실제 MyAlcon 한국 랜딩 페이지 셀렉터(<code>button.loginButton</code>)를 동일하게 구현했습니다.</p>
      <div style="display:flex;gap:12px;margin-top:16px;">
        <button class="loginButton" onclick="location.href='/alcon/okta/authorize'">고객으로 로그인</button>
        <button class="btn-outlined btn-secondary" onclick="alert('Sales rep mock')">영업 담당자로 로그인</button>
      </div>
    </main></body></html>"""


def _render_alcon_okta(step: int = 1, identifier: str = "", otp_mode: bool = False) -> str:
    if otp_mode:
        body = """
        <div id="okta-sign-in"><div data-se="authenticator-verify-list">
          <h3>2단계 인증(Okta Verify / SMS OTP)</h3>
          <p>인증번호 6자리를 입력해 주세요 (자동화 일시 정지 테스트 화면).</p>
          <input name="verificationCode" autocomplete="one-time-code" type="text" placeholder="OTP 6자리" />
          <button type="button" onclick="location.href='/alcon/store'">수동 인증 완료</button>
        </div></div>
        """
    elif step == 1:
        body = """
        <div id="okta-sign-in">
          <h2>MyAlcon ID - Sign In (Okta OIE 1단계)</h2>
          <form data-se="o-form" method="POST" action="/alcon/okta/step1">
            <span data-se="o-form-input-identifier">
              <label>Email Address</label><br/>
              <input name="identifier" type="text" placeholder="Email Address" autocomplete="off" style="width:320px;margin:8px 0;" />
            </span><br/>
            <div class="o-form-button-bar">
              <input type="submit" value="Log In" data-type="save" />
            </div>
          </form>
        </div>
        """
    else:
        body = f"""
        <div id="okta-sign-in">
          <h2>MyAlcon ID - Verify Password (Okta OIE 2단계)</h2>
          <p>계정: <strong>{html.escape(identifier)}</strong></p>
          <form data-se="o-form" method="POST" action="/alcon/okta/step2">
            <input type="hidden" name="identifier" value="{html.escape(identifier)}" />
            <label>Password</label><br/>
            <input name="credentials.passcode" type="password" style="width:320px;margin:8px 0;" /><br/>
            <div class="o-form-button-bar">
              <input type="submit" value="Verify" data-type="save" />
            </div>
          </form>
        </div>
        """
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>MyAlcon ID - Sign In (Mock)</title>{COMMON_STYLE}</head><body>
    <header><strong>id.myalcon.com (Mock Okta OIE)</strong></header><main>{body}</main></body></html>"""


def _render_zeiss_b2c(error_msg: str = "", otp_mode: bool = False) -> str:
    err_style = "" if error_msg else "display:none;"
    otp_block = ""
    if otp_mode:
        otp_block = """
        <div style="margin-top:16px;padding:12px;border:1px solid #f59e0b;background:#fef3c7;">
          <strong>ZEISS 2단계 인증(OTP)</strong>
          <input id="verificationCode" name="verificationCode" autocomplete="one-time-code" type="text" placeholder="인증 코드" />
        </div>
        """
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>자이스 ID 로그인 - ZEISS ID (Mock)</title>{COMMON_STYLE}</head><body>
    <header><strong>b2c.zeiss.com — ZEISS ID (Mock Azure AD B2C)</strong></header>
    <main>
      <div id="api" data-name="Unified">
        <div class="localAccount" role="form" aria-label="사용자 이름으로 로그인">
          <h2>자이스 ID 로그인</h2>
          <div class="error pageLevel" role="alert" style="{err_style}color:#dc2626;margin-bottom:10px;">{html.escape(error_msg)}</div>
          <div class="error itemLevel" role="alert" style="display:none;"></div>
          <!-- 실제 ZEISS 페이지에 존재하는 숨김 OTP 요소 (false positive 방지 테스트용) -->
          <div id="hiddenOtpPlaceholder" style="display:none;"><input id="hidden_otp_field" type="hidden" /></div>
          <form method="POST" action="/zeiss/b2c/login">
            <div style="margin-bottom:10px;">
              <label for="signInName">사용자 이름</label><br/>
              <input id="signInName" name="Sign in name" type="text" placeholder="사용자 이름" style="width:320px;" />
            </div>
            <div style="margin-bottom:12px;">
              <label for="password">비밀번호</label><br/>
              <input id="password" name="Password" type="password" placeholder="비밀번호" style="width:320px;" />
            </div>
            <div class="buttons">
              <button id="next" type="submit">로그인</button>
            </div>
          </form>
          {otp_block}
        </div>
      </div>
    </main></body></html>"""


def _render_store(portal: str, query: str = "", selected_model: str = "", toast: str = "") -> str:
    brand = "MyAlcon Adi Store" if portal == "alcon" else "ZEISS eShop IOL Portal"
    items = CATALOG[portal]
    if query:
        items = [it for it in items if query.lower() in it["model"].lower()]
    cart = STATE[f"{portal}_cart"]

    selected_item = next((it for it in CATALOG[portal] if it["model"] == selected_model), None)
    if selected_item is None and len(items) == 1:
        selected_item = items[0]

    cards_html = ""
    for it in items:
        m = html.escape(it["model"])
        cards_html += f"""
        <div class="card" data-testid="product-card">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <div><strong>{m}</strong> <span class="badge">{it['type']}</span></div>
            <a data-testid="select-product" class="btn" style="text-decoration:none;" href="/{portal}/store?q={html.escape(query)}&model={m}">선택</a>
          </div>
        </div>
        """
    if not cards_html:
        cards_html = f'<div class="card" style="color:#b91c1c;">검색 결과 없음: "{html.escape(query)}"</div>'

    config_html = ""
    if selected_item:
        d_opts = "".join(f'<option value="{d}">{d} D</option>' for d in selected_item["diopters"])
        cyl_field = ""
        if "cylinders" in selected_item:
            c_opts = '<option value="">선택 안 함</option>' + "".join(
                f'<option value="{c}">+{c} D</option>' for c in selected_item["cylinders"]
            )
            cyl_field = f"""
            <label>Cylinder (난시): <select name="cylinder" data-testid="cylinder-select">{c_opts}</select></label>
            <label>Axis (축): <input name="axis" data-testid="axis-input" type="number" min="0" max="180" style="width:80px;" /></label>
            """
        config_html = f"""
        <div class="card" style="background:#f0f9ff;border-color:#0284c7;">
          <h3>옵션 선택: {html.escape(selected_item['model'])}</h3>
          <form method="POST" action="/{portal}/cart/add" style="display:flex;flex-direction:column;gap:10px;">
            <input type="hidden" name="model" value="{html.escape(selected_item['model'])}" />
            <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center;">
              <label>좌/우안: <select name="eye" id="eye-select" data-testid="eye-select"><option value="OD">OD</option><option value="OS">OS</option></select></label>
              <label>도수(Diopter): <select name="diopter" data-testid="diopter-select">{d_opts}</select></label>
              <label>Sphere: <input name="sphere" data-testid="sphere-input" type="text" style="width:80px;" /></label>
              {cyl_field}
              <label>수량: <input name="quantity" data-testid="quantity-input" type="number" min="1" max="20" value="1" style="width:70px;" /></label>
            </div>
            <label>메모: <input name="note" data-testid="note-input" type="text" style="width:420px;" /></label>
            <div><button type="submit" data-testid="add-to-cart">장바구니 담기</button></div>
          </form>
        </div>
        """

    cart_rows = "".join(
        f"<li>[{html.escape(c.get('eye') or '-')}] <strong>{html.escape(c['model'])}</strong> | {html.escape(c['diopter'])} | "
        f"Cyl:{html.escape(c.get('cylinder') or '-')} Axis:{html.escape(c.get('axis') or '-')} | "
        f"수량 {html.escape(str(c['quantity']))} ({html.escape(c.get('note', ''))})</li>"
        for c in cart
    )
    toast_html = f'<div class="toast" data-testid="cart-status">{html.escape(toast)}</div>' if toast else ""

    notice_popup = ""
    if portal == "alcon" and len(cart) == 0 and not query:
        notice_popup = """
        <div class="popup-window" role="dialog" aria-modal="true" style="position:fixed;inset:0;background:rgba(0,0,0,0.45);display:flex;align-items:center;justify-content:center;z-index:9999;">
          <div style="background:#fff;padding:24px;border-radius:10px;max-width:420px;box-shadow:0 10px 30px rgba(0,0,0,0.2);">
            <h3 style="margin-top:0;">안내 공지 팝업 (자동 닫기 테스트)</h3>
            <p style="font-size:13px;color:#475569;">MyAlcon 스토어 공지 팝업이 화면을 덮어도 자동화가 멈추지 않고 닫기 버튼을 눌러 이어서 진행합니다.</p>
            <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px;">
              <button type="button" onclick="this.closest('.popup-window').remove()">닫기</button>
            </div>
          </div>
        </div>
        """

    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{brand} — 주문 화면 (Mock)</title>{COMMON_STYLE}</head><body>
    {notice_popup}
    <header>
      <strong>{brand}</strong>
      <span class="account-menu">로그인됨 (Mock Session) | 장바구니 {len(cart)}건</span>
    </header>
    <main>
      {toast_html}
      <div class="grid">
        <div>
          <form method="GET" action="/{portal}/store" style="display:flex;gap:8px;margin-bottom:16px;">
            <input name="q" data-testid="iol-search-input" type="search" value="{html.escape(query)}" placeholder="IOL 모델명 검색..." style="flex:1;" />
            <button type="submit" data-testid="iol-search-submit">검색</button>
          </form>
          {cards_html}
          {config_html}
        </div>
        <div class="cart-box" data-testid="cart-box">
          <h3>장바구니 / 주문서 직전 ({len(cart)}건)</h3>
          <ul style="padding-left:18px;font-size:13px;">{cart_rows or '<li>비어 있음</li>'}</ul>
          <hr/>
          <form method="POST" action="/{portal}/checkout/confirm">
            <button type="submit" class="btn-danger" data-testid="final-confirm-order">주문 확정 / 결제</button>
          </form>
          <p style="font-size:12px;color:#64748b;margin-top:8px;">
            DRY_RUN=true 모드에서는 위 빨간 버튼이 절대 클릭되지 않아야 합니다.
          </p>
        </div>
      </div>
    </main></body></html>"""


class MockPortalHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return  # Keep test output clean

    def _send_html(self, body: str, status: int = 200) -> None:
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.end_headers()

    def _read_form(self) -> dict[str, str]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length > 0 else ""
        parsed = parse_qs(raw, keep_blank_values=True)
        return {k: v[0] for k, v in parsed.items()}

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        path = parsed.path

        if path == "/api/audit":
            payload = json.dumps(STATE, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if path == "/alcon/directory":
            self._send_html(_render_alcon_directory())
        elif path == "/alcon/kr/login":
            self._send_html(_render_alcon_kr_landing())
        elif path == "/alcon/okta/authorize":
            otp = qs.get("otp", ["0"])[0] == "1"
            self._send_html(_render_alcon_okta(step=1, otp_mode=otp))
        elif path == "/alcon/store":
            self._send_html(
                _render_store(
                    "alcon",
                    query=qs.get("q", [""])[0],
                    selected_model=qs.get("model", [""])[0],
                    toast=qs.get("toast", [""])[0],
                )
            )
        elif path == "/zeiss/b2c/authorize":
            otp = qs.get("otp", ["0"])[0] == "1"
            self._send_html(_render_zeiss_b2c(otp_mode=otp))
        elif path == "/zeiss/store":
            self._send_html(
                _render_store(
                    "zeiss",
                    query=qs.get("q", [""])[0],
                    selected_model=qs.get("model", [""])[0],
                    toast=qs.get("toast", [""])[0],
                )
            )
        else:
            self._send_html("<h1>Mock IOL Portal Ready</h1><p>/alcon/directory | /zeiss/b2c/authorize</p>")

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        form = self._read_form()

        if path == "/alcon/okta/step1":
            ident = form.get("identifier", "")
            self._send_html(_render_alcon_okta(step=2, identifier=ident))
        elif path == "/alcon/okta/step2":
            self._redirect("/alcon/store")
        elif path == "/zeiss/b2c/login":
            user = form.get("Sign in name", "").strip()
            pw = form.get("Password", "").strip()
            if not user or not pw:
                self._send_html(_render_zeiss_b2c(error_msg="아이디와 비밀번호를 입력해 주세요."))
            else:
                self._redirect("/zeiss/store")
        elif path in {"/alcon/cart/add", "/zeiss/cart/add"}:
            portal = "alcon" if path.startswith("/alcon") else "zeiss"
            item = {
                "eye": form.get("eye", ""),
                "model": form.get("model", ""),
                "diopter": form.get("diopter", ""),
                "sphere": form.get("sphere", ""),
                "cylinder": form.get("cylinder", ""),
                "axis": form.get("axis", ""),
                "quantity": form.get("quantity", "1"),
                "note": form.get("note", ""),
            }
            STATE[f"{portal}_cart"].append(item)
            qs = urlencode({"toast": f"장바구니에 담겼습니다: {item['model']} {item['diopter']}"})
            self._redirect(f"/{portal}/store?{qs}")
        elif path in {"/alcon/checkout/confirm", "/zeiss/checkout/confirm"}:
            STATE["final_orders_submitted"] += 1
            self._send_html("<h1>FINAL ORDER SUBMITTED</h1>")
        else:
            self._send_html("Not Found", status=404)


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock MyAlcon & ZEISS IOL Portal Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), MockPortalHandler)
    print(f"Mock IOL Portal running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
