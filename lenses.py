"""허용된 인공수정체(IOL) 화이트리스트 및 포털 모델명 매핑 정의.

orders.csv의 model 컬럼에 코드(예: ZEISS_209, CLAREON_VIVIVITY_TORIC),
한글명(예: 자이스 209, 클라레온 비비티 토릭), 또는 포털 모델명(예: CT209, CNA0T0)을
입력하면 이곳의 규칙으로 검증 및 포털 검색어로 변환됩니다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# {제조사: {표준코드: (한글 표시명, 토릭 여부)}}
ALLOWED_LENSES: dict[str, dict[str, tuple[str, bool]]] = {
    "ZEISS": {
        "ZEISS_209": ("자이스 209", False),
    },
    "Alcon": {
        "VIVIVITY": ("비비티", False),
        "VIVIVITY_TORIC": ("비비티 토릭", True),
        "PANOPTIX": ("팬옵틱스", False),
        "PANOPTIX_TORIC": ("팬옵틱스 토릭", True),
        "CLAREON_MONOFOCAL": ("클라레온 단초점", False),
        "CLAREON_TORIC_MONO": ("클라레온 토릭모노", True),
        "CLAREON_PANOPTIX": ("클라레온 팬옵틱스", False),
        "CLAREON_PANOPTIX_TORIC": ("클라레온 팬옵틱스 토릭", True),
        "CLAREON_VIVIVITY": ("클라레온 비비티", False),
        "CLAREON_VIVIVITY_TORIC": ("클라레온 비비티 토릭", True),
    },
}

# 실제 주문 포털에서 쓰는 모델명 문자열(LUCIA 제외)을 필요 시 이곳에 직접 매핑
PORTAL_CODE_HINTS: dict[str, list[str]] = {
    "ZEISS_209": ["CT209", "CT 209", "CT209M", "CT ASPHINA 209M", "209"],
    "VIVIVITY": ["DFT015", "DAT015", "AcrySof IQ Vivity", "Vivity"],
    "VIVIVITY_TORIC": [
        "DFT315",
        "DFT415",
        "DFT515",
        "DFT615",
        "DAT315",
        "DAT415",
        "DAT515",
        "DAT615",
        "Vivity Toric",
    ],
    "PANOPTIX": ["TFNT00", "TFAT00", "AcrySof IQ PanOptix", "PanOptix"],
    "PANOPTIX_TORIC": [
        "TFNT30",
        "TFNT40",
        "TFNT50",
        "TFNT60",
        "TFAT30",
        "TFAT40",
        "TFAT50",
        "TFAT60",
        "PanOptix Toric",
    ],
    "CLAREON_MONOFOCAL": ["CNA0T0", "SY60WF", "CC60WF", "Clareon Monofocal", "Clareon"],
    "CLAREON_TORIC_MONO": [
        "CNW0T3",
        "CNW0T4",
        "CNW0T5",
        "CNW0T6",
        "CNW0T7",
        "CNW0T8",
        "CNW0T9",
        "CCW0T3",
        "CCW0T4",
        "CCW0T5",
        "CCW0T6",
        "Clareon Toric",
    ],
    "CLAREON_PANOPTIX": ["CNWTT0", "CCWTT0", "CNAT00", "Clareon PanOptix"],
    "CLAREON_PANOPTIX_TORIC": [
        "CNWTT3",
        "CNWTT4",
        "CNWTT5",
        "CNWTT6",
        "CCWTT3",
        "CCWTT4",
        "CCWTT5",
        "CCWTT6",
        "Clareon PanOptix Toric",
    ],
    "CLAREON_VIVIVITY": ["CNWET0", "CCWET0", "Clareon Vivity"],
    "CLAREON_VIVIVITY_TORIC": [
        "CNWET3",
        "CNWET4",
        "CNWET5",
        "CNWET6",
        "CCWET3",
        "CCWET4",
        "CCWET5",
        "CCWET6",
        "Clareon Vivity Toric",
    ],
}

# 검색 결과에서 절대 오매칭되면 안 되는 제외 키워드 (예: ZEISS_209에서 LUCIA 제외)
PORTAL_EXCLUDE_KEYWORDS: dict[str, list[str]] = {
    "ZEISS_209": ["LUCIA"],
    "VIVIVITY": ["TORIC", "CLAREON", "CNWET", "CCWET"],
    "VIVIVITY_TORIC": ["CLAREON", "CNWET", "CCWET"],
    "PANOPTIX": ["TORIC", "CLAREON", "CNWTT", "CCWTT"],
    "PANOPTIX_TORIC": ["CLAREON", "CNWTT", "CCWTT"],
    "CLAREON_MONOFOCAL": ["TORIC", "PANOPTIX", "VIVITY", "CNW0T", "CCW0T", "CNWTT", "CNWET"],
    "CLAREON_TORIC_MONO": ["PANOPTIX", "VIVITY", "CNWTT", "CCWTT", "CNWET", "CCWET"],
    "CLAREON_PANOPTIX": ["TORIC"],
    "CLAREON_PANOPTIX_TORIC": [],
    "CLAREON_VIVIVITY": ["TORIC"],
    "CLAREON_VIVIVITY_TORIC": [],
}

# 자주 쓰이는 철자 변형 별칭
CODE_ALIASES: dict[str, str] = {
    "VIVITY": "VIVIVITY",
    "VIVITY_TORIC": "VIVIVITY_TORIC",
    "CLAREON_VIVITY": "CLAREON_VIVIVITY",
    "CLAREON_VIVITY_TORIC": "CLAREON_VIVIVITY_TORIC",
    "CT209": "ZEISS_209",
    "CT 209": "ZEISS_209",
    "CT209M": "ZEISS_209",
    "209": "ZEISS_209",
}

CANONICAL_MANUFACTURER = {
    "alcon": "Alcon",
    "zeiss": "ZEISS",
}


@dataclass(frozen=True)
class LensSpec:
    manufacturer: str
    code: str
    display_name: str
    is_toric: bool
    search_hints: tuple[str, ...]
    exclude_keywords: tuple[str, ...]


def _norm(text: str) -> str:
    return "".join(text.strip().upper().split())


def resolve_allowed_lens(portal_key: str, raw_model: str) -> Optional[LensSpec]:
    """Resolve CSV model string against ALLOWED_LENSES and PORTAL_CODE_HINTS."""
    mfr = CANONICAL_MANUFACTURER.get(portal_key.lower())
    if not mfr or mfr not in ALLOWED_LENSES:
        return None

    cleaned = raw_model.strip()
    if not cleaned:
        return None

    upper_raw = cleaned.upper()
    norm_raw = _norm(cleaned)
    mfr_lenses = ALLOWED_LENSES[mfr]

    # Reject explicitly excluded products (e.g., ZEISS LUCIA)
    if mfr == "ZEISS" and "LUCIA" in upper_raw:
        return None

    matched_code: Optional[str] = None
    exact_portal_code: Optional[str] = None

    # 1. Direct canonical code or alias
    alias_target = CODE_ALIASES.get(upper_raw) or CODE_ALIASES.get(norm_raw)
    if upper_raw in mfr_lenses:
        matched_code = upper_raw
    elif alias_target and alias_target in mfr_lenses:
        matched_code = alias_target
        if upper_raw in {_norm(h) for h in PORTAL_CODE_HINTS.get(alias_target, [])}:
            exact_portal_code = cleaned

    # 2. Korean display name match
    if matched_code is None:
        for code, (kr_name, _) in mfr_lenses.items():
            if _norm(kr_name) == norm_raw:
                matched_code = code
                break

    # 3. Exact or prefix match against PORTAL_CODE_HINTS
    if matched_code is None:
        for code in mfr_lenses:
            excludes = PORTAL_EXCLUDE_KEYWORDS.get(code, [])
            if any(ex in upper_raw for ex in excludes):
                continue
            for hint in PORTAL_CODE_HINTS.get(code, []):
                if _norm(hint) == norm_raw or (len(hint) >= 4 and _norm(hint) in norm_raw):
                    matched_code = code
                    exact_portal_code = cleaned
                    break
            if matched_code:
                break

    if matched_code is None:
        return None

    kr_name, is_toric = mfr_lenses[matched_code]
    base_hints = list(PORTAL_CODE_HINTS.get(matched_code, []))
    if exact_portal_code and exact_portal_code not in base_hints:
        base_hints.insert(0, exact_portal_code)
    if not base_hints:
        base_hints = [cleaned]

    return LensSpec(
        manufacturer=mfr,
        code=matched_code,
        display_name=kr_name,
        is_toric=is_toric,
        search_hints=tuple(base_hints),
        exclude_keywords=tuple(PORTAL_EXCLUDE_KEYWORDS.get(matched_code, [])),
    )


def list_allowed_lenses_summary(portal_key: str) -> str:
    mfr = CANONICAL_MANUFACTURER.get(portal_key.lower())
    if not mfr or mfr not in ALLOWED_LENSES:
        return ""
    return ", ".join(f"{code}({name})" for code, (name, _) in ALLOWED_LENSES[mfr].items())
