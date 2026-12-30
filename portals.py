"""Portal adapters, login flows (MyAlcon Okta OIE & ZEISS Azure AD B2C),
manual security challenge pausing, and DRY_RUN safety guards.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from playwright.sync_api import Locator, Page, TimeoutError as PlaywrightTimeoutError

from validator import OrderRow

FORBIDDEN_CONFIRM_KEYWORDS = (
    "주문 확정",
    "결제하기",
    "결제 완료",
    "최종 결제",
    "place order",
    "submit order",
    "confirm order",
    "complete order",
    "pay now",
)


class PortalError(RuntimeError):
    """Raised when login or order automation fails for a portal or item."""


class SafetyGuardError(RuntimeError):
    """Raised if code attempts to click a forbidden final-order action in DRY_RUN mode."""


@dataclass
class PortalCredentials:
    portal_key: str
    url: str
    username: str
    password: str
    country: str = "Korea"


def _first_visible(page: Page, selector: str, timeout_ms: int = 1200) -> Optional[Locator]:
    """Return the first visible element matching selector (supports comma-separated lists)."""
    loc = page.locator(selector)
    try:
        loc.first.wait_for(state="visible", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        return None
    count = loc.count()
    for idx in range(count):
        candidate = loc.nth(idx)
        try:
            if candidate.is_visible():
                return candidate
        except Exception:
            continue
    return None


def _any_visible(page: Page, selectors: list[str]) -> Optional[str]:
    """Check whether any selector in the list has at least one *currently visible* element."""
    for sel in selectors:
        try:
            loc = page.locator(sel)
            count = min(loc.count(), 5)
            for i in range(count):
                if loc.nth(i).is_visible():
                    return sel
        except Exception:
            continue
    return None


def detect_manual_intervention(page: Page, common_cfg: dict[str, Any]) -> Optional[str]:
    """Detect visible CAPTCHA, 2FA/OTP/SMS, or Korean security program popups.

    Only *visible* elements trigger a pause so hidden DOM nodes (such as ZEISS's
    hidden OTP placeholder) do not cause false positives.
    """
    captcha_sel = _any_visible(page, common_cfg.get("captcha_selectors", []))
    if captcha_sel:
        return f"캡차(CAPTCHA) 감지 ({captcha_sel})"

    otp_sel = _any_visible(page, common_cfg.get("otp_mfa_selectors", []))
    if otp_sel:
        return f"2단계 인증(OTP/SMS/MFA) 감지 ({otp_sel})"

    # Check visible body text for Email 2FA / OTP prompts and Korean security popups
    otp_keywords = common_cfg.get("otp_mfa_keywords", [])
    sec_keywords = common_cfg.get("security_popup_keywords", [])
    if otp_keywords or sec_keywords:
        try:
            body_text = page.locator("body").inner_text(timeout=1500)
        except Exception:
            body_text = ""
        for kw in otp_keywords:
            if kw and kw in body_text:
                return f"2단계 인증(이메일/OTP/SMS) 감지 (문구: '{kw}')"
        for kw in sec_keywords:
            if kw and kw in body_text:
                return f"보안프로그램/인증서 팝업 감지 (키워드: '{kw}')"

    return None


def pause_for_manual_intervention(
    page: Page,
    reason: str,
    common_cfg: dict[str, Any],
    screenshot_dir: Path,
    timeout_sec: int = 300,
) -> None:
    """Pause automation without auto-submitting so the user can complete OTP/CAPTCHA/security popup."""
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    shot_path = screenshot_dir / f"manual_pause_{ts}.png"
    try:
        page.screenshot(path=str(shot_path), full_page=True)
    except Exception:
        shot_path = None

    print("\n" + "!" * 72)
    print(f"[수동 조치 필요 - 자동 제출 일시 정지] {reason}")
    if shot_path:
        print(f"현재 화면 스크린샷 저장됨: {shot_path}")
    print("브라우저에서 직접 인증/캡차/보안프로그램 처리를 완료해 주세요.")
    print("완료를 감지하면 별도 입력 없이 자동으로 다음 단계로 이어서 진행합니다.")
    print("주의: 자동화 스크립트는 인증번호나 캡차를 자동 제출하지 않습니다.")
    print("!" * 72)

    # Poll browser state until the manual challenge clears so the user never gets stuck waiting on CMD input
    deadline = time.monotonic() + max(5, timeout_sec)
    print(f"수동 완료 자동 감지 대기 중 (최대 {timeout_sec}초)...")
    while time.monotonic() < deadline:
        time.sleep(1.5)
        if not detect_manual_intervention(page, common_cfg):
            page.wait_for_timeout(500)
            if not detect_manual_intervention(page, common_cfg):
                print("수동 조치 완료가 감지되어 자동화를 자동 재개합니다.")
                return
    raise PortalError(f"수동 조치 대기 시간 초과 ({timeout_sec}초): {reason}")


def assert_safe_click(locator: Locator, dry_run: bool, confirm_live: bool) -> None:
    """Hard safety guard: prevent ever clicking a final order confirmation/payment button in DRY_RUN."""
    if not dry_run and confirm_live:
        return
    try:
        label = (
            (locator.inner_text(timeout=500) or "")
            + " "
            + (locator.get_attribute("value") or "")
            + " "
            + (locator.get_attribute("aria-label") or "")
        ).strip().lower()
    except Exception:
        label = ""

    for forbidden in FORBIDDEN_CONFIRM_KEYWORDS:
        if forbidden in label:
            raise SafetyGuardError(
                f"DRY_RUN 안전장치 차단: 최종 주문 확정/결제 버튼('{label}') 클릭이 금지되었습니다."
            )


def _format_diopter_candidates(val: float) -> list[str]:
    """Generate common diopter display strings used in IOL dropdowns."""
    return [
        f"{val:+.1f}",
        f"{val:.1f}",
        f"{val:+.2f}",
        f"{val:.2f}",
        f"{val:+.1f}D",
        f"{val:.1f}D",
        f"{val:+.1f} D",
        f"{val:.1f} D",
    ]


def _select_or_fill_value(
    page: Page,
    select_selector: str,
    input_selector: str,
    candidates: list[str],
    field_name: str,
    required: bool = True,
) -> bool:
    sel_el = _first_visible(page, select_selector, timeout_ms=1500)
    if sel_el:
        options = sel_el.locator("option").all()
        for cand in candidates:
            for opt in options:
                val = (opt.get_attribute("value") or "").strip()
                txt = (opt.inner_text() or "").strip()
                if cand == val or cand == txt or cand in txt:
                    sel_el.select_option(value=val)
                    return True
        if required:
            raise PortalError(f"{field_name} 선택 옵션을 찾을 수 없습니다: {candidates[0]}")
        return False

    inp_el = _first_visible(page, input_selector, timeout_ms=1500)
    if inp_el:
        inp_el.fill(candidates[0])
        return True

    if required:
        raise PortalError(f"{field_name} 입력/선택 필드를 찾을 수 없습니다.")
    return False


class BasePortalAdapter:
    def __init__(
        self,
        portal_key: str,
        selectors_root: dict[str, Any],
        creds: PortalCredentials,
        screenshot_dir: Path,
        manual_wait_timeout_sec: int = 300,
    ) -> None:
        self.portal_key = portal_key
        self.common_cfg = selectors_root.get("common", {})
        self.cfg = selectors_root.get(portal_key, {})
        self.creds = creds
        self.screenshot_dir = screenshot_dir
        self.manual_wait_timeout_sec = manual_wait_timeout_sec

    def _check_manual_challenge(self, page: Page) -> None:
        reason = detect_manual_intervention(page, self.common_cfg)
        if reason:
            pause_for_manual_intervention(
                page=page,
                reason=reason,
                common_cfg=self.common_cfg,
                screenshot_dir=self.screenshot_dir,
                timeout_sec=self.manual_wait_timeout_sec,
            )

    def _attach_dialog_guard(self, page: Page) -> None:
        """Attach a safe JS alert/confirm handler once per page so popups never freeze Playwright."""
        if getattr(page, "_taeeye_dialog_attached", False):
            return

        def _handle_dialog(dialog: Any) -> None:
            msg = (dialog.message or "").strip()
            msg_lower = msg.lower()
            is_dangerous = any(kw in msg_lower for kw in FORBIDDEN_CONFIRM_KEYWORDS)
            if dialog.type == "alert" and not is_dangerous:
                print(f"[팝업 자동 닫기] 브라우저 알림(alert): {msg}")
                try:
                    dialog.accept()
                except Exception:
                    pass
            else:
                print(f"[팝업 안전 취소] 브라우저 확인창({dialog.type}): {msg}")
                try:
                    dialog.dismiss()
                except Exception:
                    pass

        page.on("dialog", _handle_dialog)
        setattr(page, "_taeeye_dialog_attached", True)

    def _dismiss_blocking_popups(self, page: Page, rounds: int = 2) -> int:
        """Safely dismiss cookie, geo-redirect, and non-security notice modals without touching 2FA/CAPTCHA/payment."""
        if detect_manual_intervention(page, self.common_cfg):
            return 0

        selectors: list[str] = []
        cookie_sel = self.cfg.get("cookie_accept")
        if cookie_sel:
            selectors.append(cookie_sel)
        geo_sel = self.cfg.get("directory", {}).get("geo_close_button")
        if geo_sel:
            selectors.append(geo_sel)
        selectors.extend(self.common_cfg.get("popup_dismiss_selectors", []))

        dismissed = 0
        for _ in range(rounds):
            closed_this_round = False
            if detect_manual_intervention(page, self.common_cfg):
                break
            for sel in selectors:
                try:
                    loc = page.locator(sel)
                    cnt = min(loc.count(), 3)
                    btn = None
                    for i in range(cnt):
                        cand = loc.nth(i)
                        if cand.is_visible():
                            btn = cand
                            break
                except Exception:
                    continue
                if not btn:
                    continue
                try:
                    assert_safe_click(btn, dry_run=True, confirm_live=False)
                    btn.click(timeout=1500)
                    dismissed += 1
                    closed_this_round = True
                    page.wait_for_timeout(200)
                except SafetyGuardError:
                    continue
                except Exception:
                    continue
            if not closed_this_round:
                break

        if dismissed:
            print(f"[{self.portal_key}] 안내/쿠키/지역 팝업 {dismissed}건 자동 닫기 완료")
        return dismissed

    def _dismiss_cookie_banner(self, page: Page) -> None:
        self._attach_dialog_guard(page)
        self._dismiss_blocking_popups(page, rounds=2)

    def _safe_click(self, page: Page, locator: Locator, dry_run: bool = True, confirm_live: bool = False) -> None:
        """Click an element, automatically dismissing blocking non-security overlays and retrying once if intercepted."""
        assert_safe_click(locator, dry_run=dry_run, confirm_live=confirm_live)
        try:
            locator.click(timeout=5000)
        except Exception:
            self._dismiss_blocking_popups(page, rounds=2)
            self._check_manual_challenge(page)
            assert_safe_click(locator, dry_run=dry_run, confirm_live=confirm_live)
            locator.click(timeout=8000)

    def is_logged_in(self, page: Page) -> bool:
        indicator = self.cfg.get("logged_in_indicator")
        if not indicator:
            return False
        return _first_visible(page, indicator, timeout_ms=2000) is not None

    def ensure_logged_in(self, page: Page) -> None:
        raise NotImplementedError

    def process_order(
        self,
        page: Page,
        order: OrderRow,
        dry_run: bool,
        confirm_live: bool,
    ) -> tuple[str, str]:
        """Search model, select diopter/toric/quantity, add to cart, and respect DRY_RUN guard."""
        order_cfg = self.cfg.get("order", {})
        self._dismiss_cookie_banner(page)
        self._check_manual_challenge(page)

        # 1 & 2. Search using portal_model_code / PORTAL_CODE_HINTS and skip excluded card keywords
        search_input = _first_visible(page, order_cfg["search_input"], timeout_ms=5000)
        if not search_input:
            self._dismiss_blocking_popups(page, rounds=2)
            search_input = _first_visible(page, order_cfg["search_input"], timeout_ms=3000)
        if not search_input:
            raise PortalError("주문 검색창을 찾을 수 없습니다 (selectors.json의 search_input 확인 필요).")

        product_card: Optional[Locator] = None
        matched_hint: Optional[str] = None
        exclude_upper = tuple(kw.upper() for kw in order.exclude_keywords)

        for candidate in order.search_candidates:
            search_input = _first_visible(page, order_cfg["search_input"], timeout_ms=3000)
            if not search_input:
                break
            search_input.fill("")
            search_input.fill(candidate)

            search_submit = _first_visible(page, order_cfg.get("search_submit", ""), timeout_ms=1200)
            if search_submit:
                self._safe_click(page, search_submit, dry_run=dry_run, confirm_live=confirm_live)
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=8000)
                except PlaywrightTimeoutError:
                    pass
            else:
                search_input.press("Enter")

            page.wait_for_timeout(350)
            self._dismiss_blocking_popups(page, rounds=1)
            self._check_manual_challenge(page)

            card_selector = order_cfg["product_card_template"].format(model=candidate)
            cards = page.locator(card_selector)
            card_count = min(cards.count(), 20)
            for idx in range(card_count):
                cand_card = cards.nth(idx)
                try:
                    if not cand_card.is_visible():
                        continue
                    card_text_upper = (cand_card.inner_text(timeout=1000) or "").upper()
                except Exception:
                    continue
                if any(ex in card_text_upper for ex in exclude_upper):
                    continue
                product_card = cand_card
                matched_hint = candidate
                break

            if product_card is not None:
                break

        if product_card is None:
            raise PortalError(
                f"포털 검색 결과에서 '{order.model_display}' (후보: {', '.join(order.search_candidates)})을(를) 찾지 못했습니다."
            )

        select_btn_sel = order_cfg.get("select_product_button")
        if select_btn_sel:
            inner_btn = product_card.locator(select_btn_sel).first
            try:
                if inner_btn.is_visible(timeout=1500):
                    self._safe_click(page, inner_btn, dry_run=dry_run, confirm_live=confirm_live)
                    try:
                        page.wait_for_load_state("domcontentloaded", timeout=8000)
                    except PlaywrightTimeoutError:
                        pass
                    page.wait_for_timeout(250)
                    self._dismiss_blocking_popups(page, rounds=1)
            except Exception:
                pass

        # 3. Optional eye (OD / OS) selection
        if order.eye:
            eye_sel_cfg = order_cfg.get("eye_select", "")
            eye_inp_cfg = order_cfg.get("eye_input", "")
            if eye_sel_cfg or eye_inp_cfg:
                _select_or_fill_value(
                    page=page,
                    select_selector=eye_sel_cfg,
                    input_selector=eye_inp_cfg,
                    candidates=[order.eye, "우안" if order.eye == "OD" else "좌안"],
                    field_name="좌/우안(eye)",
                    required=False,
                )

        # 4. Select / enter diopter
        assert order.diopter is not None
        _select_or_fill_value(
            page=page,
            select_selector=order_cfg["diopter_select"],
            input_selector=order_cfg["diopter_input"],
            candidates=_format_diopter_candidates(order.diopter),
            field_name="도수(diopter)",
            required=True,
        )

        # 5. Optional sphere / cylinder / axis (Toric IOL)
        if order.sphere is not None:
            sphere_el = _first_visible(page, order_cfg.get("sphere_input", ""), timeout_ms=600)
            if sphere_el:
                sphere_el.fill(f"{order.sphere:.1f}")

        if order.cylinder is not None:
            abs_cyl = abs(order.cylinder)
            _select_or_fill_value(
                page=page,
                select_selector=order_cfg.get("cylinder_select", ""),
                input_selector=order_cfg.get("cylinder_input", ""),
                candidates=[
                    f"{abs_cyl:.2f}",
                    f"+{abs_cyl:.2f}",
                    f"{order.cylinder:+.2f}",
                    f"{abs_cyl:.1f}",
                ],
                field_name="난시(cylinder)",
                required=False,
            )

        if order.axis is not None:
            axis_el = _first_visible(page, order_cfg.get("axis_input", ""), timeout_ms=600)
            if axis_el:
                axis_el.fill(str(order.axis))

        # 6. Quantity & Note
        qty_el = _first_visible(page, order_cfg["quantity_input"], timeout_ms=2000)
        if not qty_el:
            raise PortalError("수량 입력 필드를 찾을 수 없습니다.")
        qty_el.fill(str(order.quantity))

        if order.note:
            note_el = _first_visible(page, order_cfg.get("note_input", ""), timeout_ms=600)
            if note_el:
                note_el.fill(order.note)

        # 7. Add to cart (NEVER final checkout/confirm in DRY_RUN)
        add_btn = _first_visible(page, order_cfg["add_to_cart_button"], timeout_ms=3000)
        if not add_btn:
            raise PortalError("장바구니 담기 버튼을 찾을 수 없습니다.")

        self._safe_click(page, add_btn, dry_run=dry_run, confirm_live=confirm_live)
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10000)
        except PlaywrightTimeoutError:
            pass
        self._dismiss_blocking_popups(page, rounds=1)

        confirm_sel = order_cfg.get("cart_confirmation")
        if confirm_sel:
            _first_visible(page, confirm_sel, timeout_ms=3000)

        self._check_manual_challenge(page)

        # 8. Cart verification (대조 검증: model_code, eye, diopter)
        cart_scope_sel = order_cfg.get("cart_verify_container", "")
        cart_text = ""
        if cart_scope_sel:
            cart_el = _first_visible(page, cart_scope_sel, timeout_ms=1500)
            if cart_el:
                try:
                    cart_text = cart_el.inner_text(timeout=1500) or ""
                except Exception:
                    cart_text = ""
        if not cart_text:
            try:
                cart_text = page.locator("body").inner_text(timeout=1500) or ""
            except Exception:
                cart_text = ""

        expected_code = matched_hint or order.portal_model_code
        diopter_tokens = {f"{order.diopter:.1f}", f"{order.diopter:+.1f}"}
        checks = {
            "model_code": (expected_code.lower() in cart_text.lower()) if expected_code else True,
            "eye": (order.eye.upper() in cart_text.upper()) if order.eye else True,
            "diopter": any(tok in cart_text for tok in diopter_tokens),
        }
        if not all(checks.values()):
            return "ERROR", f"장바구니 대조 불일치: {checks}"

        # 9. Final safety boundary
        if dry_run or not confirm_live:
            forbidden_found = _any_visible(
                page, self.common_cfg.get("forbidden_confirm_buttons", [])
            )
            hint_tag = f" [매칭:{matched_hint}]" if matched_hint else ""
            guard_note = (
                f"장바구니 대조 완료{hint_tag} (DRY_RUN: 최종 주문 확정/결제 버튼 미클릭)"
                if forbidden_found
                else f"장바구니 대조 완료{hint_tag} (DRY_RUN: 주문서 직전 단계에서 안전 중단)"
            )
            return "PENDING_CONFIRM", guard_note

        # Explicit live mode (requires BOTH DRY_RUN=false AND --confirm-live)
        confirm_selectors = self.common_cfg.get("forbidden_confirm_buttons", [])
        for sel in confirm_selectors:
            btn = _first_visible(page, sel, timeout_ms=1000)
            if btn:
                btn.click()
                page.wait_for_timeout(500)
                return "SUCCESS", "장바구니 대조 및 최종 주문 확정 클릭 완료 (LIVE)"
        raise PortalError("LIVE 모드에서 최종 주문 확정 버튼을 찾지 못했습니다.")


ALCON_COUNTRY_ALIASES = {
    "대한민국": "Korea",
    "한국": "Korea",
    "남한": "Korea",
    "korea": "Korea",
    "south korea": "Korea",
    "republic of korea": "Korea",
    "kr": "Korea",
}


def _normalize_alcon_country(country: str) -> str:
    cleaned = (country or "Korea").strip()
    return ALCON_COUNTRY_ALIASES.get(cleaned.lower(), cleaned)


class AlconPortalAdapter(BasePortalAdapter):
    """Adapter for MyAlcon Adi Store (directory -> KR landing -> Okta OIE 2-step login)."""

    def ensure_logged_in(self, page: Page) -> None:
        print(f"[Alcon] 포털 접속 중: {self.creds.url}")
        page.goto(self.creds.url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(600)
        self._dismiss_cookie_banner(page)
        self._check_manual_challenge(page)

        if self.is_logged_in(page):
            print("[Alcon] 기존 로그인 세션이 유지되어 있습니다.")
            return

        # Step A: If on /directory, choose configured country (default: 대한민국 -> Korea)
        dir_cfg = self.cfg.get("directory", {})
        geo_close = _first_visible(page, dir_cfg.get("geo_close_button", ""), timeout_ms=800)
        if geo_close:
            try:
                geo_close.click()
            except Exception:
                pass

        target_country = _normalize_alcon_country(self.creds.country)
        country_sel = dir_cfg.get("country_button_template", "").format(
            country=target_country
        )
        if country_sel and _first_visible(page, dir_cfg.get("search_input", ""), timeout_ms=1200):
            search_box = _first_visible(page, dir_cfg["search_input"], timeout_ms=1000)
            if search_box:
                search_box.fill(target_country)
                page.wait_for_timeout(300)
            country_btn = _first_visible(page, country_sel, timeout_ms=2500)
            if country_btn:
                print(f"[Alcon] 디렉터리에서 국가 선택: {self.creds.country} ({target_country})")
                self._safe_click(page, country_btn)
                page.wait_for_load_state("domcontentloaded", timeout=20000)
                page.wait_for_timeout(500)
                self._dismiss_cookie_banner(page)

        # Step B: Regional Landing Page ("고객으로 로그인" / "Log in as Customer")
        self._dismiss_blocking_popups(page, rounds=2)
        landing_cfg = self.cfg.get("landing", {})
        cust_login_btn = _first_visible(
            page, landing_cfg.get("customer_login_button", ""), timeout_ms=2500
        )
        if cust_login_btn:
            print("[Alcon] 고객 로그인(button.loginButton) 클릭 → MyAlcon ID 이동")
            self._safe_click(page, cust_login_btn)
            page.wait_for_load_state("domcontentloaded", timeout=25000)
            page.wait_for_timeout(600)

        self._dismiss_blocking_popups(page, rounds=1)
        self._check_manual_challenge(page)
        if self.is_logged_in(page):
            return

        # Step C: Okta Identity Engine 2-step login (id.myalcon.com)
        okta_cfg = self.cfg.get("okta", {})
        id_input = _first_visible(page, okta_cfg["identifier_input"], timeout_ms=8000)
        if not id_input:
            raise PortalError(
                "MyAlcon Okta 로그인 아이디 입력창(input[name='identifier'])을 찾을 수 없습니다."
            )

        if not self.creds.username or not self.creds.password:
            raise PortalError("Alcon 로그인 계정(.env의 ALCON_PORTAL_ID / PORTAL_ID 등)이 비어 있습니다.")

        print("[Alcon] Okta 1단계: 아이디 입력")
        id_input.fill(self.creds.username)
        self._check_manual_challenge(page)

        submit_btn = _first_visible(page, okta_cfg["submit_button"], timeout_ms=3000)
        if not submit_btn:
            raise PortalError("MyAlcon 로그인 제출 버튼을 찾을 수 없습니다.")
        self._safe_click(page, submit_btn)
        page.wait_for_timeout(700)
        self._check_manual_challenge(page)

        # Step D: Okta 2단계 비밀번호 입력 (MFA/OTP가 먼저 뜨면 _check_manual_challenge에서 정지)
        pw_input = _first_visible(page, okta_cfg["password_input"], timeout_ms=8000)
        if pw_input:
            print("[Alcon] Okta 2단계: 비밀번호 입력")
            pw_input.fill(self.creds.password)
            self._check_manual_challenge(page)
            submit_btn_2 = _first_visible(page, okta_cfg["submit_button"], timeout_ms=3000)
            if not submit_btn_2:
                raise PortalError("MyAlcon 비밀번호 제출 버튼을 찾을 수 없습니다.")
            self._safe_click(page, submit_btn_2)
            page.wait_for_load_state("domcontentloaded", timeout=25000)
            page.wait_for_timeout(700)

        # Post-submit MFA / CAPTCHA check & post-login notice popup dismissal
        self._check_manual_challenge(page)
        self._dismiss_blocking_popups(page, rounds=2)

        err_el = _first_visible(page, okta_cfg.get("error_alert", ""), timeout_ms=1000)
        if err_el:
            err_txt = (err_el.inner_text() or "").strip()
            if err_txt:
                raise PortalError(f"MyAlcon 로그인 실패: {err_txt}")

        if not self.is_logged_in(page):
            # Give user a chance if an unrecognized MFA/redirect screen appeared
            self._check_manual_challenge(page)
            if not self.is_logged_in(page):
                raise PortalError(
                    "MyAlcon 로그인 완료 후 주문 화면 진입을 확인하지 못했습니다 "
                    "(selectors.json의 logged_in_indicator 확인 필요)."
                )
        print("[Alcon] 로그인 완료 확인")


class ZeissPortalAdapter(BasePortalAdapter):
    """Adapter for ZEISS ID (Azure AD B2C single-step login: #signInName, #password, #next)."""

    def ensure_logged_in(self, page: Page) -> None:
        print(f"[ZEISS] 포털 접속 중: {self.creds.url}")
        page.goto(self.creds.url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(700)
        self._dismiss_cookie_banner(page)
        self._check_manual_challenge(page)

        if self.is_logged_in(page):
            print("[ZEISS] 기존 로그인 세션이 유지되어 있습니다.")
            return

        try:
            body_text = page.locator("body").inner_text(timeout=1500)
        except Exception:
            body_text = ""
        if "ZEISS Online Shop Maintenance" in body_text or "Online Shop Maintenance" in body_text:
            raise PortalError(
                "ZEISS 온라인 샵이 현재 정기 점검 중입니다 (사이트 안내: ZEISS Online Shop Maintenance)."
            )

        b2c_cfg = self.cfg.get("b2c", {})
        user_input = _first_visible(page, b2c_cfg["username_input"], timeout_ms=4000)
        if not user_input:
            login_trigger = _first_visible(
                page,
                "a:has-text('로그인'), button:has-text('로그인'), a:has-text('Sign in'), "
                "button:has-text('Sign in'), a:has-text('Log in'), button:has-text('Log in'), "
                "a[href*='login' i], a[href*='b2c.zeiss.com' i]",
                timeout_ms=3000,
            )
            if login_trigger:
                print("[ZEISS] 포털 로그인 버튼 클릭 → ZEISS ID 이동")
                self._safe_click(page, login_trigger)
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=25000)
                except PlaywrightTimeoutError:
                    pass
                page.wait_for_timeout(700)
                self._dismiss_cookie_banner(page)
                self._check_manual_challenge(page)
            user_input = _first_visible(page, b2c_cfg["username_input"], timeout_ms=8000)

        pw_input = _first_visible(page, b2c_cfg["password_input"], timeout_ms=8000)
        if not user_input or not pw_input:
            raise PortalError(
                "ZEISS ID 로그인 입력창(#signInName / #password)을 찾을 수 없습니다."
            )

        if not self.creds.username or not self.creds.password:
            raise PortalError("ZEISS 로그인 계정(.env의 ZEISS_PORTAL_ID / PORTAL_ID 등)이 비어 있습니다.")

        print("[ZEISS] Azure AD B2C 로그인 입력 (#signInName, #password)")
        user_input.fill(self.creds.username)
        pw_input.fill(self.creds.password)
        self._check_manual_challenge(page)

        next_btn = _first_visible(page, b2c_cfg["submit_button"], timeout_ms=3000)
        if not next_btn:
            raise PortalError("ZEISS ID 로그인 버튼(#next)을 찾을 수 없습니다.")
        self._safe_click(page, next_btn)
        page.wait_for_load_state("domcontentloaded", timeout=25000)
        page.wait_for_timeout(700)

        # Post-submit MFA / OTP / CAPTCHA check & post-login notice popup dismissal
        self._check_manual_challenge(page)
        self._dismiss_blocking_popups(page, rounds=2)

        for err_key in ("page_error", "item_error"):
            err_sel = b2c_cfg.get(err_key)
            if not err_sel:
                continue
            err_el = _first_visible(page, err_sel, timeout_ms=800)
            if err_el:
                err_txt = (err_el.inner_text() or "").strip()
                if err_txt:
                    raise PortalError(f"ZEISS ID 로그인 실패: {err_txt}")

        if not self.is_logged_in(page):
            self._check_manual_challenge(page)
            if not self.is_logged_in(page):
                raise PortalError(
                    "ZEISS 로그인 완료 후 주문 화면 진입을 확인하지 못했습니다 "
                    "(selectors.json의 logged_in_indicator 확인 필요)."
                )
        print("[ZEISS] 로그인 완료 확인")


def create_portal_adapter(
    portal_key: str,
    selectors_root: dict[str, Any],
    creds: PortalCredentials,
    screenshot_dir: Path,
    manual_wait_timeout_sec: int = 300,
) -> BasePortalAdapter:
    if portal_key == "alcon":
        return AlconPortalAdapter(
            portal_key="alcon",
            selectors_root=selectors_root,
            creds=creds,
            screenshot_dir=screenshot_dir,
            manual_wait_timeout_sec=manual_wait_timeout_sec,
        )
    if portal_key == "zeiss":
        return ZeissPortalAdapter(
            portal_key="zeiss",
            selectors_root=selectors_root,
            creds=creds,
            screenshot_dir=screenshot_dir,
            manual_wait_timeout_sec=manual_wait_timeout_sec,
        )
    raise PortalError(f"지원하지 않는 포털 키입니다: {portal_key}")
