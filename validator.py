"""Order file (.xlsx / .csv) validation, allowed-lens whitelist check, OD/OS & Korean header support,
duplicate detection, and console summary table.
"""

from __future__ import annotations

import csv
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from lenses import LensSpec, list_allowed_lenses_summary, resolve_allowed_lens

MANUFACTURER_PORTAL_MAP = {
    "alcon": "alcon",
    "myalcon": "alcon",
    "알콘": "alcon",
    "zeiss": "zeiss",
    "carl zeiss": "zeiss",
    "자이스": "zeiss",
}

EYE_NORMALIZATION_MAP = {
    "OD": "OD",
    "우안": "OD",
    "오른쪽": "OD",
    "R": "OD",
    "RIGHT": "OD",
    "OS": "OS",
    "좌안": "OS",
    "왼쪽": "OS",
    "L": "OS",
    "LEFT": "OS",
}


@dataclass
class ValidationConfig:
    diopter_min: float = -10.0
    diopter_max: float = 40.0
    diopter_step: float = 0.5
    cylinder_min: float = -6.0
    cylinder_max: float = 6.0
    axis_min: int = 0
    axis_max: int = 180
    min_qty: int = 1
    max_qty: int = 20
    allow_duplicates: bool = False


@dataclass
class OrderRow:
    row_number: int
    eye: str  # OD | OS | ""
    manufacturer: str
    model: str  # lens_key or model input
    diopter_raw: str
    sphere_raw: str
    cylinder_raw: str
    axis_raw: str
    quantity_raw: str
    note: str
    portal_key: str = "alcon"
    lens_spec: Optional[LensSpec] = None
    portal_model_code: str = ""
    extra_search_hint: str = ""
    diopter: Optional[float] = None
    sphere: Optional[float] = None
    cylinder: Optional[float] = None
    axis: Optional[int] = None
    quantity: Optional[int] = None
    validation_status: str = "VALID"  # VALID | DUPLICATE | INVALID
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def is_executable(self) -> bool:
        return self.validation_status == "VALID"

    @property
    def canonical_model(self) -> str:
        if self.lens_spec:
            return self.lens_spec.code
        return self.model.strip()

    @property
    def model_display(self) -> str:
        if self.lens_spec:
            return f"{self.lens_spec.code}({self.lens_spec.display_name})"
        return self.model or "-"

    @property
    def search_candidates(self) -> list[str]:
        candidates: list[str] = []
        for item in (self.portal_model_code, self.extra_search_hint):
            if item and item not in candidates:
                candidates.append(item)
        if self.lens_spec:
            for hint in self.lens_spec.search_hints:
                if hint not in candidates:
                    candidates.append(hint)
        elif self.model.strip() and self.model.strip() not in candidates:
            candidates.append(self.model.strip())
        return candidates

    @property
    def exclude_keywords(self) -> tuple[str, ...]:
        if self.lens_spec:
            return self.lens_spec.exclude_keywords
        return ()

    @property
    def diopter_display(self) -> str:
        if self.diopter is None:
            return self.diopter_raw or "-"
        return f"{self.diopter:+.1f}D"

    @property
    def cylinder_display(self) -> str:
        if self.cylinder is None:
            return self.cylinder_raw or ""
        return f"{self.cylinder:+.2f}"

    @property
    def axis_display(self) -> str:
        if self.axis is None:
            return self.axis_raw or ""
        return str(self.axis)

    @property
    def toric_display(self) -> str:
        if self.cylinder is None and self.axis is None:
            return "-"
        cyl = f"{self.cylinder:+.2f}" if self.cylinder is not None else self.cylinder_raw or "-"
        ax = f"{self.axis}°" if self.axis is not None else self.axis_raw or "-"
        return f"{cyl} / {ax}"

    def duplicate_key(self) -> tuple:
        return (
            self.eye.upper(),
            self.portal_key,
            self.canonical_model.lower(),
            self.portal_model_code.strip().lower(),
            round(self.diopter, 2) if self.diopter is not None else self.diopter_raw.strip(),
            round(abs(self.cylinder), 2) if self.cylinder is not None else self.cylinder_raw.strip(),
            self.axis if self.axis is not None else self.axis_raw.strip(),
        )


def resolve_portal_key(manufacturer: str) -> Optional[str]:
    key = manufacturer.strip().lower()
    if key in MANUFACTURER_PORTAL_MAP:
        return MANUFACTURER_PORTAL_MAP[key]
    for token, portal in MANUFACTURER_PORTAL_MAP.items():
        if token in key:
            return portal
    return None


def normalize_eye(raw_eye: str) -> str:
    cleaned = raw_eye.strip()
    if not cleaned:
        return ""
    return EYE_NORMALIZATION_MAP.get(cleaned.upper(), EYE_NORMALIZATION_MAP.get(cleaned, cleaned.upper()))


def _cell_str(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        # Preserve clean string for integer-valued Excel numeric cells (e.g., axis 90.0 -> "90", qty 1.0 -> "1")
        return str(int(value))
    return str(value).strip()


def _parse_float(value: str) -> Optional[float]:
    cleaned = value.strip().replace("D", "").replace("d", "")
    if not cleaned:
        return None
    return float(cleaned)


def _is_valid_step(value: float, step: float) -> bool:
    if step <= 0:
        return True
    scaled = value / step
    return abs(scaled - round(scaled)) < 1e-6


def _is_ascii_code(text: str) -> bool:
    return bool(text) and all(ord(ch) < 128 for ch in text)


def _load_today_log_keys(log_path: Optional[Path]) -> set[tuple[str, str, str, str]]:
    """Load (eye, model_lower, diopter_normalized, quantity_str) from today's prior runs."""
    if not log_path or not log_path.exists():
        return set()

    today_prefix = datetime.now().strftime("%Y-%m-%d")
    seen: set[tuple[str, str, str, str]] = set()
    try:
        with log_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                executed_at = (row.get("executed_at") or row.get("timestamp") or "").strip()
                status = (row.get("status") or "").strip().upper()
                if not executed_at.startswith(today_prefix):
                    continue
                if status not in {"SUCCESS", "PENDING_CONFIRM"}:
                    continue
                eye = normalize_eye(row.get("eye") or "")
                raw_log_model = (row.get("lens_key") or row.get("model") or "").strip().lower()
                model = raw_log_model.split("(", 1)[0].strip()
                diopter = (row.get("diopter") or "").strip().replace("D", "").replace("+", "")
                try:
                    diopter_norm = f"{float(diopter):.1f}"
                except ValueError:
                    diopter_norm = diopter
                qty = (row.get("quantity") or "").strip()
                if model:
                    seen.add((eye, model, diopter_norm, qty))
    except OSError:
        return set()
    return seen


def _read_order_records(file_path: Path) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """Read header names and (row_number, row_dict) tuples from .xlsx or .csv."""
    suffix = file_path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise RuntimeError(
                "엑셀(.xlsx) 파일을 읽으려면 openpyxl 패키지가 필요합니다: pip install openpyxl"
            ) from exc

        wb = load_workbook(filename=file_path, data_only=True)
        ws = wb["IOL_주문서"] if "IOL_주문서" in wb.sheetnames else wb.active
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            return [], []

        headers = [_cell_str(h) for h in all_rows[0]]
        records: list[tuple[int, dict[str, str]]] = []
        for row_idx, row_vals in enumerate(all_rows[1:], start=2):
            row_dict: dict[str, str] = {}
            for col_idx, header in enumerate(headers):
                if not header:
                    continue
                val = row_vals[col_idx] if col_idx < len(row_vals) else None
                row_dict[header] = _cell_str(val)
            records.append((row_idx, row_dict))
        return [h for h in headers if h], records

    with file_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            return [], []
        headers = [c.strip() for c in reader.fieldnames if c]
        records = []
        for row_idx, raw in enumerate(reader, start=2):
            cleaned = {
                (k.strip() if k else ""): (v.strip() if isinstance(v, str) else _cell_str(v))
                for k, v in raw.items()
            }
            records.append((row_idx, cleaned))
        return headers, records


def _pick(raw: dict[str, str], *keys: str) -> str:
    for key in keys:
        val = (raw.get(key) or "").strip()
        if val:
            return val
    return ""


def load_and_validate_orders(
    csv_path: Path,
    config: ValidationConfig,
    log_path: Optional[Path] = None,
) -> list[OrderRow]:
    if not csv_path.exists():
        raise FileNotFoundError(f"주문 파일을 찾을 수 없습니다: {csv_path}")

    headers, records = _read_order_records(csv_path)
    if not headers:
        raise ValueError(f"{csv_path.name} 파일에 헤더가 없습니다.")

    normalized_fields = set(headers)
    has_eye_col = bool({"eye", "좌우안"} & normalized_fields)
    has_mfr_col = bool({"manufacturer", "회사"} & normalized_fields)
    has_model_col = bool(
        {"lens_key", "model", "렌즈코드", "렌즈명(한글)", "모델명(한글+숫자)"} & normalized_fields
    )
    has_diopter_col = bool({"diopter", "디옵터"} & normalized_fields)
    has_qty_col = bool({"quantity", "주문수량"} & normalized_fields)

    missing_core = []
    if not has_mfr_col:
        missing_core.append("manufacturer (또는 회사)")
    if not has_model_col:
        missing_core.append("lens_key / model (또는 렌즈코드)")
    if not has_diopter_col:
        missing_core.append("diopter (또는 디옵터)")
    if not has_qty_col:
        missing_core.append("quantity (또는 주문수량)")
    if missing_core:
        raise ValueError(f"{csv_path.name} 필수 컬럼 누락: {', '.join(missing_core)}")

    prior_log_keys = _load_today_log_keys(log_path)
    orders: list[OrderRow] = []
    seen_in_csv: dict[tuple, int] = {}

    for row_idx, raw in records:
        if not any(v.strip() for v in raw.values()):
            continue

        eye_raw = _pick(raw, "eye", "좌우안")
        eye = normalize_eye(eye_raw)
        manufacturer = _pick(raw, "manufacturer", "회사")
        model = _pick(raw, "lens_key", "렌즈코드", "model", "렌즈명(한글)", "모델명(한글+숫자)")
        portal_code_raw = _pick(raw, "portal_model_code")
        model_hint_col = _pick(raw, "모델명(한글+숫자)")
        diopter_raw = _pick(raw, "diopter", "디옵터")
        sphere_raw = _pick(raw, "sphere")
        cylinder_raw = _pick(raw, "cylinder", "난시디옵터")
        axis_raw = _pick(raw, "axis", "축")
        quantity_raw = _pick(raw, "quantity", "주문수량")
        note = _pick(raw, "patient_or_chart_note", "note", "비고")

        resolved_portal = resolve_portal_key(manufacturer)
        portal_key = resolved_portal or "alcon"
        order = OrderRow(
            row_number=row_idx,
            eye=eye,
            manufacturer=manufacturer,
            model=model,
            diopter_raw=diopter_raw,
            sphere_raw=sphere_raw,
            cylinder_raw=cylinder_raw,
            axis_raw=axis_raw,
            quantity_raw=quantity_raw,
            note=note,
            portal_key=portal_key,
            portal_model_code=portal_code_raw,
        )

        # 0. Eye (OD / OS / 좌안 / 우안)
        if has_eye_col or eye_raw:
            if eye not in ("OD", "OS"):
                order.errors.append(
                    f"좌/우안은 우안(OD) 또는 좌안(OS)만 허용 (입력: '{eye_raw or '공란'}')"
                )

        # 1. Manufacturer & Allowed-Lens Whitelist
        if not manufacturer:
            order.errors.append("제조사(회사/manufacturer) 누락")
        elif resolved_portal is None:
            order.errors.append(
                f"미지원 제조사 '{manufacturer}' (지원: 알콘/Alcon, 자이스/ZEISS)"
            )

        if not model:
            order.errors.append("렌즈코드(lens_key/model) 누락")
        elif resolved_portal is not None:
            lens_spec = resolve_allowed_lens(resolved_portal, model)
            if lens_spec is None:
                allowed_list = list_allowed_lenses_summary(resolved_portal)
                order.errors.append(
                    f"허용 목록 외 렌즈 '{model}' (허용: {allowed_list})"
                )
            else:
                order.lens_spec = lens_spec
                order.portal_model_code = portal_code_raw or lens_spec.portal_model_code
                if model_hint_col and _is_ascii_code(model_hint_col):
                    order.extra_search_hint = model_hint_col

        # 2. Diopter validation
        if not diopter_raw:
            order.errors.append("도수(디옵터/diopter) 누락")
        else:
            try:
                d_val = _parse_float(diopter_raw)
                order.diopter = d_val
                if d_val is None or not (config.diopter_min <= d_val <= config.diopter_max):
                    order.errors.append(
                        f"도수 범위 초과({diopter_raw}, 허용: {config.diopter_min:+.1f}~{config.diopter_max:+.1f}D)"
                    )
                elif not _is_valid_step(d_val, config.diopter_step):
                    order.errors.append(
                        f"도수 단위 오류({diopter_raw}, {config.diopter_step}D 단위 필요)"
                    )
            except ValueError:
                order.errors.append(f"도수 숫자 형식 오류('{diopter_raw}')")

        # 3. Optional Sphere validation
        if sphere_raw:
            try:
                s_val = _parse_float(sphere_raw)
                order.sphere = s_val
                if s_val is None or not (config.diopter_min <= s_val <= config.diopter_max):
                    order.errors.append(
                        f"Sphere 범위 초과({sphere_raw}, 허용: {config.diopter_min:+.1f}~{config.diopter_max:+.1f}D)"
                    )
                elif not _is_valid_step(s_val, config.diopter_step):
                    order.errors.append(f"Sphere 단위 오류({sphere_raw})")
            except ValueError:
                order.errors.append(f"Sphere 숫자 형식 오류('{sphere_raw}')")

        # 4. Cylinder (plus or minus notation) & Axis validation + Toric consistency
        if cylinder_raw:
            try:
                c_val = _parse_float(cylinder_raw)
                order.cylinder = c_val
                if c_val is None or not (config.cylinder_min <= c_val <= config.cylinder_max):
                    order.errors.append(
                        f"난시 범위 초과({cylinder_raw}, 허용: {config.cylinder_min:+.1f}~{config.cylinder_max:+.1f}D)"
                    )
            except ValueError:
                order.errors.append(f"난시 숫자 형식 오류('{cylinder_raw}')")

        if axis_raw:
            try:
                ax_float = float(axis_raw.replace("°", "").strip())
                if not ax_float.is_integer():
                    order.errors.append(f"축(axis)은 정수여야 함('{axis_raw}')")
                else:
                    ax_val = int(ax_float)
                    order.axis = ax_val
                    if not (config.axis_min <= ax_val <= config.axis_max):
                        order.errors.append(
                            f"축 범위 초과({axis_raw}, 허용: {config.axis_min}~{config.axis_max}°)"
                        )
            except ValueError:
                order.errors.append(f"축 숫자 형식 오류('{axis_raw}')")

        has_nonzero_cyl = order.cylinder is not None and abs(order.cylinder) > 1e-6
        if has_nonzero_cyl and order.axis is None:
            order.errors.append("난시디옵터 입력 시 축(axis) 필수")
        if order.axis is not None and not has_nonzero_cyl:
            order.errors.append("축(axis) 입력 시 난시디옵터(0 이외) 필수")

        if order.lens_spec is not None:
            if order.lens_spec.is_toric:
                if not has_nonzero_cyl or order.axis is None:
                    order.errors.append(
                        f"토릭 렌즈({order.lens_spec.display_name})는 난시디옵터와 축 필수"
                    )
            else:
                if has_nonzero_cyl or order.axis is not None:
                    order.errors.append(
                        f"비토릭 렌즈({order.lens_spec.display_name})에는 난시/축 입력 불가"
                    )

        # 5. Quantity validation
        if not quantity_raw:
            order.errors.append("수량(주문수량/quantity) 누락")
        else:
            try:
                q_float = float(quantity_raw)
                if not q_float.is_integer():
                    raise ValueError
                q_val = int(q_float)
                order.quantity = q_val
                if not (config.min_qty <= q_val <= config.max_qty):
                    order.errors.append(
                        f"수량 범위 초과({q_val}, 허용: {config.min_qty}~{config.max_qty})"
                    )
            except ValueError:
                order.errors.append(f"수량 정수 형식 오류('{quantity_raw}')")

        # 6. Status & Duplicate detection (OD/OS + canonical lens key)
        if order.errors:
            order.validation_status = "INVALID"
        else:
            dup_key = order.duplicate_key()
            if dup_key in seen_in_csv:
                first_row = seen_in_csv[dup_key]
                msg = f"주문서 내 중복 항목 (최초 행: {first_row}행)"
                if config.allow_duplicates:
                    order.warnings.append(f"{msg} - --allow-duplicates로 허용됨")
                else:
                    order.validation_status = "DUPLICATE"
                    order.errors.append(msg)
            else:
                seen_in_csv[dup_key] = order.row_number

            if order.diopter is not None and order.quantity is not None:
                for key_model in {order.model.strip().lower(), order.canonical_model.lower()}:
                    log_key = (order.eye.upper(), key_model, f"{order.diopter:.1f}", str(order.quantity))
                    if log_key in prior_log_keys:
                        order.warnings.append("당일 order_log.csv에 동일 안/모델/도수 이력 존재")
                        break

        orders.append(order)

    return orders


def _display_width(text: str) -> int:
    width = 0
    for ch in text:
        width += 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1
    return width


def _pad(text: str, target_width: int) -> str:
    cur = _display_width(text)
    if cur > target_width:
        out = []
        w = 0
        for ch in text:
            cw = 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1
            if w + cw > target_width - 1:
                break
            out.append(ch)
            w += cw
        text = "".join(out) + "…"
        cur = _display_width(text)
    return text + (" " * max(0, target_width - cur))


def format_summary_table(orders: Iterable[OrderRow], dry_run: bool) -> str:
    rows = list(orders)
    headers = [
        ("행", 4),
        ("안", 4),
        ("제조사", 7),
        ("렌즈(표준코드/명칭)", 28),
        ("포털코드", 10),
        ("도수", 8),
        ("난시/축", 13),
        ("수량", 4),
        ("검증상태", 10),
        ("비고 / 검증메시지", 34),
    ]

    sep = "+" + "+".join("-" * (w + 2) for _, w in headers) + "+"
    header_line = "|" + "|".join(f" {_pad(name, w)} " for name, w in headers) + "|"

    lines = [
        "",
        "=" * len(sep),
        f" IOL 주문 사전 검증 요약표  |  실행 모드: {'DRY_RUN (주문 확정 차단)' if dry_run else 'LIVE (실제 주문 모드)'}",
        "=" * len(sep),
        sep,
        header_line,
        sep,
    ]

    valid_cnt = dup_cnt = invalid_cnt = total_qty = 0
    for o in rows:
        if o.validation_status == "VALID":
            valid_cnt += 1
            total_qty += o.quantity or 0
        elif o.validation_status == "DUPLICATE":
            dup_cnt += 1
        else:
            invalid_cnt += 1

        detail_parts = o.errors + o.warnings
        detail = "; ".join(detail_parts) if detail_parts else (o.note or "정상")

        values = [
            str(o.row_number),
            o.eye or "-",
            o.manufacturer or "-",
            o.model_display,
            o.portal_model_code or "-",
            o.diopter_display,
            o.toric_display,
            str(o.quantity) if o.quantity is not None else (o.quantity_raw or "-"),
            o.validation_status,
            detail,
        ]
        line = "|" + "|".join(
            f" {_pad(val, width)} " for val, (_, width) in zip(values, headers)
        ) + "|"
        lines.append(line)

    lines.extend(
        [
            sep,
            (
                f" 총 {len(rows)}건 | 실행 가능(VALID): {valid_cnt}건 (총 {total_qty}개) | "
                f"중복 제외(DUPLICATE): {dup_cnt}건 | 오류 제외(INVALID): {invalid_cnt}건"
            ),
            "=" * len(sep),
            "",
        ]
    )
    return "\n".join(lines)
