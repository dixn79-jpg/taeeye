#!/usr/bin/env python3
"""드롭다운 유효성 검사가 포함된 IOL 주문서 엑셀 템플릿(orders.xlsx) 생성기."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation


def create_orders_excel(output_path: Path | str = "orders.xlsx") -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "IOL_주문서"

    headers = [
        "좌우안",
        "회사",
        "렌즈명(한글)",
        "모델명(한글+숫자)",
        "렌즈코드",
        "디옵터",
        "난시디옵터",
        "축",
        "주문수량",
        "비고",
    ]
    ws.append(headers)

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    for col in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    samples = [
        ["좌안", "자이스", "자이스 209", "209", "ZEISS_209", 21.5, "", "", 1, ""],
        [
            "우안",
            "알콘",
            "클라레온 비비티 토릭",
            "클라레온 비비티 토릭",
            "CLAREON_VIVIVITY_TORIC",
            20.0,
            -1.50,
            90,
            1,
            "",
        ],
        [
            "좌안",
            "알콘",
            "클라레온 팬옵틱스",
            "클라레온 팬옵틱스",
            "CLAREON_PANOPTIX",
            22.0,
            "",
            "",
            1,
            "",
        ],
    ]
    for row in samples:
        ws.append(row)

    dv_eye = DataValidation(type="list", formula1='"좌안,우안"', allow_blank=False)
    dv_company = DataValidation(type="list", formula1='"자이스,알콘"', allow_blank=False)
    dv_code = DataValidation(
        type="list",
        formula1=(
            '"ZEISS_209,VIVIVITY,VIVIVITY_TORIC,PANOPTIX,PANOPTIX_TORIC,'
            'CLAREON_MONOFOCAL,CLAREON_TORIC_MONO,CLAREON_PANOPTIX,'
            'CLAREON_PANOPTIX_TORIC,CLAREON_VIVIVITY,CLAREON_VIVIVITY_TORIC"'
        ),
        allow_blank=False,
    )
    ws.add_data_validation(dv_eye)
    ws.add_data_validation(dv_company)
    ws.add_data_validation(dv_code)

    dv_eye.add("A2:A500")
    dv_company.add("B2:B500")
    dv_code.add("E2:E500")

    widths = [10, 10, 24, 24, 28, 12, 14, 10, 12, 20]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + i)].width = w

    out = Path(output_path)
    wb.save(out)
    return out


if __name__ == "__main__":
    saved = create_orders_excel(Path(__file__).resolve().parent / "orders.xlsx")
    print(f"{saved.name} 생성 완료 ({saved})")
