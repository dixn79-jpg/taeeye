#!/usr/bin/env python3
"""IOL(인공수정체) 주문 포털 자동화 메인 실행 스크립트 (Playwright).

핵심 안전장치:
- 계정 정보는 .env에서만 로드하며 코드에 하드코딩하지 않음.
- 실행 전 orders.csv의 좌/우안(OD/OS)·허용 렌즈·토릭·도수/수량 범위 및 중복 주문을 검증하고 요약표 출력.
- 2단계 인증(이메일/OTP/SMS), 캡차, 보안프로그램 팝업 감지 시 자동 제출 없이 일시 정지.
- DRY_RUN=true(기본값)에서는 장바구니 담기 및 대조 검증까지만 수행하고 최종 주문/결제 클릭을 차단.
- 타임아웃 재시도(MAX_RETRIES), 항목별 전후 스크린샷 저장, 짧은 랜덤 대기, 개별 오류 격리 후 order_log.csv 기록.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright

from portals import PortalCredentials, PortalError, SafetyGuardError, create_portal_adapter
from validator import (
    OrderRow,
    ValidationConfig,
    format_summary_table,
    load_and_validate_orders,
)

LOG_COLUMNS = [
    "executed_at",
    "row_number",
    "eye",
    "manufacturer",
    "lens_key",
    "portal_model_code",
    "diopter",
    "cylinder",
    "axis",
    "quantity",
    "status",
    "screenshot_path",
    "message",
]


def load_env_file(env_path: Path) -> None:
    """Load key=value pairs from .env without overriding already-set process env vars."""
    if not env_path.exists():
        return
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(dotenv_path=env_path, override=False)
        return
    except ImportError:
        pass

    with env_path.open("r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def resolve_portal_credentials(portal_key: str) -> PortalCredentials:
    prefix = portal_key.upper()
    url = os.getenv(f"{prefix}_PORTAL_URL") or os.getenv("PORTAL_URL", "")
    username = os.getenv(f"{prefix}_PORTAL_ID") or os.getenv("PORTAL_ID", "")
    password = os.getenv(f"{prefix}_PORTAL_PW") or os.getenv("PORTAL_PW", "")
    country = os.getenv("ALCON_COUNTRY", "대한민국")
    return PortalCredentials(
        portal_key=portal_key,
        url=url.strip(),
        username=username.strip(),
        password=password.strip(),
        country=country.strip() or "대한민국",
    )


def append_order_log(
    log_path: Path,
    order: Optional[OrderRow],
    status: str,
    screenshot_paths: list[Path],
    message: str,
    manufacturer_override: str = "",
) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    file_exists = log_path.exists() and log_path.stat().st_size > 0
    executed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    shot_str = " | ".join(str(p) for p in screenshot_paths if p) if screenshot_paths else "-"

    with log_path.open("a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_COLUMNS)
        if not file_exists:
            writer.writeheader()
        writer.writerow(
            {
                "executed_at": executed_at,
                "row_number": order.row_number if order else "",
                "eye": order.eye if order else "",
                "manufacturer": order.manufacturer if order else manufacturer_override,
                "lens_key": order.model_display if order else "",
                "portal_model_code": order.portal_model_code if order else "",
                "diopter": order.diopter_display if order else "",
                "cylinder": order.cylinder_display if order else "",
                "axis": order.axis_display if order else "",
                "quantity": (
                    (order.quantity if order.quantity is not None else order.quantity_raw)
                    if order
                    else ""
                ),
                "status": status,
                "screenshot_path": shot_str,
                "message": message,
            }
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="인공수정체(IOL) 주문 포털 자동화 (MyAlcon / ZEISS, Playwright)"
    )
    parser.add_argument(
        "--csv",
        "--input",
        dest="input_file",
        default=None,
        help="주문 파일 경로 (.xlsx 또는 .csv, 기본: orders.xlsx 우선 / 없으면 orders.csv)",
    )
    parser.add_argument("--env", default=".env", help=".env 파일 경로 (기본: .env)")
    parser.add_argument(
        "--selectors", default=None, help="셀렉터 JSON 경로 (기본: selectors.json)"
    )
    parser.add_argument(
        "--log", default=None, help="주문 결과 로그 CSV 경로 (기본: order_log.csv)"
    )
    parser.add_argument(
        "--portal",
        choices=["auto", "alcon", "zeiss"],
        default="auto",
        help="실행 대상 포털 필터 (기본: auto - CSV 제조사별 자동 분기)",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        dest="dry_run_override",
        action="store_true",
        default=None,
        help="DRY_RUN 강제 활성화 (장바구니 대조까지만 진행, 기본값)",
    )
    mode_group.add_argument(
        "--live",
        dest="dry_run_override",
        action="store_false",
        help="실제 주문 모드 요청 (--confirm-live 플래그 함께 필요)",
    )
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="LIVE 모드에서 최종 주문 확정 클릭을 명시적으로 허용",
    )
    headless_group = parser.add_mutually_exclusive_group()
    headless_group.add_argument(
        "--headless",
        dest="headless_override",
        action="store_true",
        default=None,
        help="브라우저 헤드리스 실행",
    )
    headless_group.add_argument(
        "--headed",
        dest="headless_override",
        action="store_false",
        help="브라우저 창 표시 실행",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="CSV 유효성 검증 및 요약표 출력만 수행 (브라우저 미실행)",
    )
    parser.add_argument(
        "--login-only",
        action="store_true",
        help="주문/장바구니 처리 없이 .env 계정으로 포털 자동 로그인 및 세션 저장만 확인",
    )
    parser.add_argument(
        "--allow-duplicates",
        action="store_true",
        help="CSV 내 중복 주문을 제외하지 않고 허용",
    )
    parser.add_argument(
        "--no-session",
        action="store_true",
        help="저장된 브라우저 세션(.sessions/*.json) 로드/저장 비활성화",
    )
    return parser.parse_args()


def run() -> int:
    args = parse_args()
    load_env_file(Path(args.env))

    if args.input_file:
        csv_path = Path(args.input_file)
    elif Path("orders.xlsx").exists():
        csv_path = Path("orders.xlsx")
    else:
        csv_path = Path("orders.csv")
    selectors_path = Path(args.selectors or os.getenv("SELECTORS_FILE", "selectors.json"))
    log_path = Path(args.log or os.getenv("ORDER_LOG_FILE", "order_log.csv"))
    screenshot_root = Path(os.getenv("SCREENSHOT_DIR", "screenshots"))
    session_dir = Path(os.getenv("SESSION_DIR", ".sessions"))

    dry_run = (
        args.dry_run_override
        if args.dry_run_override is not None
        else _env_bool("DRY_RUN", True)
    )
    headless = (
        args.headless_override
        if args.headless_override is not None
        else _env_bool("HEADLESS", False)
    )
    confirm_live = bool(args.confirm_live)

    if not dry_run and not confirm_live:
        print(
            "[안전 경고] DRY_RUN=false 이지만 --confirm-live 플래그가 없어 "
            "안전상 DRY_RUN(주문 확정 차단) 모드로 강제 전환합니다."
        )
        dry_run = True

    min_delay = _env_float("MIN_DELAY_SEC", 1.2)
    max_delay = max(min_delay, _env_float("MAX_DELAY_SEC", 2.8))
    max_retries = max(0, _env_int("MAX_RETRIES", 1))
    manual_timeout = _env_int(
        "TWO_FA_TIMEOUT_SEC", _env_int("MANUAL_WAIT_TIMEOUT_SEC", 180)
    )
    save_session = _env_bool("SAVE_SESSION_STATE", True) and not args.no_session

    val_cfg = ValidationConfig(
        diopter_min=_env_float("DIOPTER_MIN", -10.0),
        diopter_max=_env_float("DIOPTER_MAX", 40.0),
        max_qty=_env_int("MAX_ORDER_QTY", 20),
        allow_duplicates=args.allow_duplicates,
    )

    try:
        orders = load_and_validate_orders(csv_path=csv_path, config=val_cfg, log_path=log_path)
    except Exception as exc:
        print(f"[오류] CSV 로딩/검증 실패: {exc}", file=sys.stderr)
        return 2

    if args.portal != "auto":
        orders = [o for o in orders if o.portal_key == args.portal]

    print(format_summary_table(orders, dry_run=dry_run))

    if args.validate_only:
        print("[완료] --validate-only 옵션으로 브라우저 실행 없이 종료합니다.")
        return 0

    if not selectors_path.exists():
        print(f"[오류] 셀렉터 설정 파일을 찾을 수 없습니다: {selectors_path}", file=sys.stderr)
        return 2

    with selectors_path.open("r", encoding="utf-8") as f:
        selectors_root: dict[str, Any] = json.load(f)

    executable_by_portal: dict[str, list[OrderRow]] = defaultdict(list)
    counts = {"SUCCESS": 0, "PENDING_CONFIRM": 0, "SKIP": 0, "ERROR": 0}

    for order in orders:
        if not order.is_executable:
            if not args.login_only:
                reason = "; ".join(order.errors) or order.validation_status
                append_order_log(
                    log_path=log_path,
                    order=order,
                    status="SKIP",
                    screenshot_paths=[],
                    message=f"사전 검증 제외({order.validation_status}): {reason}",
                )
            counts["SKIP"] += 1
        else:
            executable_by_portal[order.portal_key].append(order)

    if not executable_by_portal:
        print("[안내] 실행 가능한 주문 항목이 없습니다. order_log.csv를 확인해 주세요.")
        return 0

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_shot_dir = screenshot_root / run_id
    run_shot_dir.mkdir(parents=True, exist_ok=True)
    if save_session:
        session_dir.mkdir(parents=True, exist_ok=True)

    print(
        f"[실행 시작] 대상 포털: {', '.join(executable_by_portal.keys())} | "
        f"HEADLESS={headless} | DRY_RUN={dry_run} | MAX_RETRIES={max_retries} | "
        f"스크린샷 폴더: {run_shot_dir}"
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        try:
            for portal_key, portal_orders in executable_by_portal.items():
                creds = resolve_portal_credentials(portal_key)
                if not creds.url:
                    if not args.login_only:
                        for order in portal_orders:
                            append_order_log(
                                log_path=log_path,
                                order=order,
                                status="ERROR",
                                screenshot_paths=[],
                                message=f"{portal_key.upper()}_PORTAL_URL 또는 PORTAL_URL 미설정",
                            )
                            counts["ERROR"] += 1
                    continue

                state_file = session_dir / f"{portal_key}_state.json"
                context_kwargs: dict[str, Any] = {
                    "viewport": {"width": 1440, "height": 900},
                    "locale": "ko-KR",
                }
                if save_session and state_file.exists():
                    context_kwargs["storage_state"] = str(state_file)

                context = browser.new_context(**context_kwargs)
                page = context.new_page()
                page.set_default_timeout(20_000)
                adapter = create_portal_adapter(
                    portal_key=portal_key,
                    selectors_root=selectors_root,
                    creds=creds,
                    screenshot_dir=run_shot_dir,
                    manual_wait_timeout_sec=manual_timeout,
                )

                try:
                    adapter.ensure_logged_in(page)
                    if save_session:
                        context.storage_state(path=str(state_file))
                    login_ok_shot = run_shot_dir / f"{portal_key}_login_success.png"
                    try:
                        page.screenshot(path=str(login_ok_shot), full_page=True)
                    except Exception:
                        login_ok_shot = None

                    if args.login_only:
                        print(
                            f"[{portal_key}] --login-only 성공 | URL: {page.url} | "
                            f"세션 저장: {state_file if save_session else '미사용'}"
                        )
                        if login_ok_shot:
                            print(f"[{portal_key}] 로그인 완료 스크린샷: {login_ok_shot}")
                        context.close()
                        continue

                    append_order_log(
                        log_path=log_path,
                        order=None,
                        status="LOGIN_OK",
                        screenshot_paths=[login_ok_shot] if login_ok_shot else [],
                        message=f"{portal_key.upper()} 로그인 및 2FA 확인 완료",
                        manufacturer_override=portal_key.upper(),
                    )
                except Exception as login_exc:
                    login_err_shot = run_shot_dir / f"{portal_key}_login_error.png"
                    try:
                        page.screenshot(path=str(login_err_shot), full_page=True)
                    except Exception:
                        login_err_shot = None
                    print(f"[오류] {portal_key} 로그인 실패: {login_exc}", file=sys.stderr)
                    if not args.login_only:
                        for order in portal_orders:
                            append_order_log(
                                log_path=log_path,
                                order=order,
                                status="ERROR",
                                screenshot_paths=[login_err_shot] if login_err_shot else [],
                                message=f"포털 로그인 실패: {login_exc}",
                            )
                            counts["ERROR"] += 1
                    context.close()
                    continue

                for idx, order in enumerate(portal_orders):
                    eye_tag = f"_{order.eye}" if order.eye else ""
                    before_shot = run_shot_dir / f"row_{order.row_number:03d}{eye_tag}_{portal_key}_before.png"
                    after_shot = run_shot_dir / f"row_{order.row_number:03d}{eye_tag}_{portal_key}_after.png"
                    err_shot = run_shot_dir / f"row_{order.row_number:03d}{eye_tag}_{portal_key}_error.png"

                    print(
                        f"\n[처리 중] {order.row_number}행 | {order.eye or '-'} | {order.manufacturer} | "
                        f"{order.model_display} ({order.portal_model_code}) | {order.diopter_display} | 수량 {order.quantity}"
                    )

                    shots: list[Path] = []
                    last_err = ""
                    succeeded = False

                    for attempt in range(max_retries + 1):
                        try:
                            if attempt == 0:
                                page.screenshot(path=str(before_shot), full_page=True)
                                shots.append(before_shot)

                            status, msg = adapter.process_order(
                                page=page,
                                order=order,
                                dry_run=dry_run,
                                confirm_live=confirm_live,
                            )

                            page.screenshot(path=str(after_shot), full_page=True)
                            shots.append(after_shot)

                            append_order_log(
                                log_path=log_path,
                                order=order,
                                status=status,
                                screenshot_paths=shots,
                                message=msg,
                            )
                            counts[status] = counts.get(status, 0) + 1
                            print(f"  -> 결과: {status} ({msg})")
                            succeeded = True
                            break
                        except PlaywrightTimeoutError as timeout_exc:
                            last_err = f"타임아웃(시도 {attempt + 1}/{max_retries + 1}): {timeout_exc}"
                            timeout_shot = (
                                run_shot_dir
                                / f"row_{order.row_number:03d}{eye_tag}_{portal_key}_timeout_{attempt + 1}.png"
                            )
                            try:
                                page.screenshot(path=str(timeout_shot), full_page=True)
                                shots.append(timeout_shot)
                            except Exception:
                                pass
                            print(f"  -> {last_err}")
                        except (PortalError, SafetyGuardError, Exception) as item_exc:
                            last_err = str(item_exc)
                            try:
                                page.screenshot(path=str(err_shot), full_page=True)
                                shots.append(err_shot)
                            except Exception:
                                pass
                            break

                    if not succeeded:
                        append_order_log(
                            log_path=log_path,
                            order=order,
                            status="ERROR",
                            screenshot_paths=shots,
                            message=last_err,
                        )
                        counts["ERROR"] += 1
                        print(f"  -> 오류(해당 건만 기록 후 다음 건 진행): {last_err}")

                    if idx < len(portal_orders) - 1:
                        delay = random.uniform(min_delay, max_delay)
                        print(f"  -> 다음 항목 처리 전 랜덤 대기: {delay:.2f}초")
                        time.sleep(delay)

                if save_session:
                    try:
                        context.storage_state(path=str(state_file))
                    except Exception:
                        pass
                context.close()
        finally:
            browser.close()

    print("\n" + "=" * 68)
    print(
        f" 실행 완료 요약 | PENDING_CONFIRM: {counts['PENDING_CONFIRM']} | "
        f"SUCCESS: {counts['SUCCESS']} | SKIP: {counts['SKIP']} | ERROR: {counts['ERROR']}"
    )
    print(f" 로그 파일: {log_path.resolve()}")
    print(f" 스크린샷: {run_shot_dir.resolve()}")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
