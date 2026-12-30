#!/usr/bin/env python3
"""원클릭 목업 시연 런처 (Windows / Mac / Linux 공용).

목업 포털(mock_portal.py)을 자동으로 띄운 뒤,
크롬 창을 열어(HEADLESS=false) DRY_RUN=true 시연을 끝까지 실행하고 종료합니다.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from mock_portal import MockPortalHandler, STATE


def _find_free_port(preferred: int = 8765) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> int:
    parser = argparse.ArgumentParser(description="IOL 주문 자동화 원클릭 목업 시연")
    parser.add_argument("--headless", action="store_true", help="브라우저 창 없이 실행 (테스트용)")
    parser.add_argument("--port", type=int, default=8765, help="로컬 목업 서버 포트 (기본: 8765)")
    parser.add_argument("--slow", action="store_true", help="화면 관찰용으로 항목 간 대기 시간을 넉넉히 설정")
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent
    port = _find_free_port(args.port)

    # Reset mock server state for a clean demo run
    STATE["alcon_cart"].clear()
    STATE["zeiss_cart"].clear()
    STATE["final_orders_submitted"] = 0

    server = ThreadingHTTPServer(("127.0.0.1", port), MockPortalHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    print("=" * 72)
    print(f" IOL 주문 자동화 목업 시연 시작 (로컬 목업 서버: http://127.0.0.1:{port})")
    print(" 실제 계정을 사용하지 않으며, DRY_RUN=true 안전 모드로만 동작합니다.")
    print("=" * 72)

    try:
        time.sleep(0.4)
        env = os.environ.copy()
        env.update(
            {
                "ALCON_PORTAL_URL": f"http://127.0.0.1:{port}/alcon/directory",
                "ALCON_COUNTRY": "대한민국",
                "ZEISS_PORTAL_URL": f"http://127.0.0.1:{port}/zeiss/b2c/authorize",
                "PORTAL_ID": "demo@clinic.kr",
                "PORTAL_PW": "demo1234",
                "HEADLESS": "true" if args.headless else "false",
                "DRY_RUN": "true",
                "MIN_DELAY_SEC": "1.5" if args.slow else "0.6",
                "MAX_DELAY_SEC": "2.5" if args.slow else "1.2",
            }
        )

        res = subprocess.run(
            [
                sys.executable,
                str(base_dir / "app.py"),
                "--env",
                str(base_dir / ".env.demo_unused"),
                "--no-session",
            ],
            cwd=str(base_dir),
            env=env,
        )

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/audit") as resp:
            audit = json.loads(resp.read().decode("utf-8"))

        print("\n" + "=" * 72)
        print(" [목업 시연 최종 검증 결과]")
        print(f" - ZEISS 장바구니 담긴 항목 : {len(audit['zeiss_cart'])}건")
        print(f" - Alcon 장바구니 담긴 항목 : {len(audit['alcon_cart'])}건")
        print(f" - 최종 주문 확정/결제 클릭 : {audit['final_orders_submitted']}회 (0회여야 정상)")
        print("=" * 72)
        return res.returncode
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
