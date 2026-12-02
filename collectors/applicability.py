"""태웅메디칼 적용 여부(탭 구분)와 문서 분류 판정.

앱은 두 개의 최상위 탭으로 나뉜다.

* ``태웅메디칼`` — 태웅메디칼의 QMS·SOP·심사 대응에 직접 쓰이는 항목
  (제품군 키워드, MDSAP·EU MDR·한국 MFDS·UK MHRA 등 적용 규제기관,
  ISO 13485·ISO 14971·FDA QMSR·PSUR·SS(C)P·UDI·GMP·PMS·vigilance 같은 수평 규격)
* ``종합`` — 그 밖의 모든 항목(체외진단(IVDR) 전용, 태웅 제품 키워드와 무관한
  FDA 개별 품목 분류·면제, 예외사용 승인 대장 같은 참고 목록). 향후 제품 확장 시
  자료가 사라지지 않도록 계속 수집·보관한다.

판정은 원문 제목을 우선 근거로 하고, 제목에 정보가 없을 때만 요약·범위를 보조로
쓴다. 규칙은 결정적(같은 항목 → 같은 결과)이며, 저장 시점(collectors/store.py)에
모든 항목에 적용되어 이후 수집분도 자동으로 분류된다.
"""
import re

VIEW_TAEWOONG = "taewoong"
VIEW_GENERAL = "general"

TAB_LABELS = {
    VIEW_TAEWOONG: "태웅메디칼",
    VIEW_GENERAL: "종합 (체외진단의료기기 포함)",
}

# 수평규격/QMS · 개별품목 · 시험·표준 · 대장/참고
CATEGORY_HORIZONTAL = "수평규격/QMS"
CATEGORY_PRODUCT = "개별품목"
CATEGORY_TEST_STANDARD = "시험·표준"
CATEGORY_REGISTER = "대장/참고"

# --- 태웅메디칼 제품군 -------------------------------------------------------
# 이식형 스텐트(소화기·비뇨기 금속 스텐트), 내시경 고주파 치료기, 내시경 부속기기.
PRODUCT_PATTERNS = {
    "stent": r"\bstents?\b|스텐트",
    "catheter": r"\bcatheters?\b|카테터",
    "endoscope": r"\bendoscop\w*|내시경",
    "rf": r"\bradio[ -]?frequency\b|\bRF\b|고주파",
    "implant": r"\bimplant(?:able|s|ation)?\b|이식형",
    "sterile": r"\bsteril(?:e|ized|ised|ization|isation|ity|ization)\b|멸균|무균",
    "biocompatibility": r"\bbiocompatib\w*|생체적합",
    "human_factors": r"\bhuman[ -]factors?\b|\busability\b|사용적합성",
    "accessory": r"\baccessor(?:y|ies)\b|부속기기|부속품",
    "gi_urology": r"\bgastroenterolog\w*|\burolog\w*|위장관|비뇨기",
    "ablation": r"\bablation\b|절제술",
    "electrosurgical": r"\belectrosurg\w*|전기수술",
}
_PRODUCT_RE = re.compile("|".join(PRODUCT_PATTERNS.values()), re.IGNORECASE)

# --- 적용 규제기관/지역 ------------------------------------------------------
AUTHORITY_PATTERNS = (
    r"\bMDSAP\b",
    r"\bFDA\b|\bFood and Drug Administration\b",
    r"\bHealth Canada\b",
    r"\bTGA\b|\bTherapeutic Goods Administration\b|\bARGMD\b",
    r"\bPMDA\b|\bMHLW\b|\bMO\s?169\b",
    r"\bANVISA\b",
    r"\bEU MDR\b|\bMDR\b|Regulation \(EU\) 2017/745",
    r"\bMFDS\b|식품의약품안전처|식약처",
    r"\bMHRA\b|UKCA|Great Britain|Northern Ireland|영국",
)
_AUTHORITY_RE = re.compile("|".join(AUTHORITY_PATTERNS), re.IGNORECASE)

# --- 수평 규격·QMS·심사 대응 -------------------------------------------------
HORIZONTAL_PATTERNS = (
    r"\bISO\s?13485\b",
    r"\bISO\s?14971\b",
    r"\bISO\s?10993\b",
    r"\bQS?MSR\b",
    r"21\s?CFR\s?(?:Part\s?)?820",
    r"quality\s+(?:management|system)",
    r"품질\s*(?:경영|관리)\s*(?:시스템|기준)",
    r"\bGMP\b|good manufacturing practice",
    r"\bPSUR\b|\bTDAR\b|\bPSUR/TDAR\b",
    r"\bSS\(?C\)?P\b|summary of safety and clinical performance",
    r"\bUDI\b|unique device identification|EUDAMED",
    r"post[ -]market (?:surveillance|clinical follow)|시판\s*후",
    r"\bPMS\b|\bPMCF\b",
    r"\bvigilance\b|adverse (?:event|incident)|부작용|이상사례",
    r"\bMRA\b|mutual recognition",
    r"notified bod|approved bod|conformity assessment|적합성\s*(?:인정|평가)",
    r"pharmacopoeia|약전",
    r"technical documentation|기술문서",
    r"\baudit\b|심사\s*기준",
    r"\bCAPA\b|corrective and preventive",
    r"\bUKCA\b|\bCE mark",
    r"\bregistration\b|등록|place on the market|placing on the market",
    r"\brecall\b|회수",
    r"clinical (?:investigation|evaluation|evidence)|임상\s*(?:시험|평가)",
    r"\bguidance\b|가이드라인|지침",
    r"\bstandard\b|\bstandards\b|규격",
    r"\bregulation\b|\bregulations\b|규정|고시",
    r"\brequirements?\b|요건|기준",
)
_HORIZONTAL_RE = re.compile("|".join(HORIZONTAL_PATTERNS), re.IGNORECASE)

# --- 개별 품목(제품별 분류·재분류·면제·승인) ---------------------------------
INDIVIDUAL_PRODUCT_PATTERNS = (
    r"classification of\b",
    r"reclassification of\b",
    r"classification of accessories",
    r"exemptions? from premarket",
    r"exemption from premarket",
    r"premarket notification:",
    r"effective date of requirement for premarket approval",
    r"proposed list of accessories",
    r"intent to exempt certain unclassified",
)
_INDIVIDUAL_RE = re.compile("|".join(INDIVIDUAL_PRODUCT_PATTERNS), re.IGNORECASE)

# --- 체외진단(IVDR) 전용 -----------------------------------------------------
IVD_RE = re.compile(
    r"\bin[ -]vitro\b|\bIVDR\b|in\s+vitro\s+diagnostic|체외\s*진단", re.IGNORECASE)

# --- 대장·목록·참고자료(단일 문서로 관리하는 register/list) -------------------
REGISTER_PATTERNS = (
    r"medical devices given exceptional use authorisations",
    r"list of uk approved bodies",
    r"list of notified bodies",
    r"\bdashboard\b",
    r"\bEMDN\b",
    r"\bCOMBINE\b",
    r"\bHTA Regulation\b",
    r"availability of medical devices on the EU market",
    r"^drug-device-alerts$",
    r"alerts, recalls",
    r"monitoring of notified bodies",
    r"survey on certifications",
    r"standard fees",
    r"\bsandbox\b",
    r"공고\s*제?\s*\d{4}-\d+호?\s*$",
)

# 규제 문서가 아니라 행사·인사·홍보성 공지인 항목(참고 보관).
NEWS_PATTERNS = (
    r"recording available",
    r"high-level (?:event|conference)",
    r"register now",
    r"\bwebinar\b",
    r"\bappoints?\b|\bappointed\b",
    r"\bcelebrat",
    r"\baward\b",
    r"tech talent|record high|backs growth|beat the heat|heat ?wave|urges people|sentenc|fraud conviction|\bwelcomes\b",
    r"event on medical devices",
)
_NEWS_RE = re.compile("|".join(NEWS_PATTERNS), re.IGNORECASE)

AUTHORITY_PUBLISHERS = {
    "FDA (US)", "MHRA (UK)", "MFDS (Korea)", "MDCG (EU)", "MDSAP",
    "Health Canada", "PMDA (Japan)", "TGA (Australia)", "ANVISA (Brazil)",
}
_REGISTER_RE = re.compile("|".join(REGISTER_PATTERNS), re.IGNORECASE)

# --- 태웅메디칼 탭에서 제외할 비의료기기·비규제 항목 ---------------------------
NON_DEVICE_PATTERNS = (
    r"color additive",
    r"food additive",
    r"dietary supplement",
    r"drug establishment registration",
    r"drug listing requirements",
    r"animal drug",
    r"\bcosmetic\b",
    r"\btobacco\b",
    r"연구개발사업\s*운영관리규정",
    r"범부처\s*첨단의료기기\s*연구개발",
)
_NON_DEVICE_RE = re.compile("|".join(NON_DEVICE_PATTERNS), re.IGNORECASE)


def _item_text(item):
    title = str(item.get("title") or "")
    summary = str(item.get("summary") or "")
    # 제목 우선. 제목에 규제/제품 신호가 전혀 없을 때만 요약을 보조로 쓴다.
    return title, f"{title}\n{summary}"


def is_non_device(item):
    """의료기기 규제와 무관한 문서(색소첨가물·의약품 시설등록·R&D 사업규정 등)."""
    title, text = _item_text(item)
    return bool(_NON_DEVICE_RE.search(title)) or bool(_NON_DEVICE_RE.search(text[:400]))


def matches_product(item):
    """태웅메디칼 제품군 키워드가 제목에 있는지(요약 본문의 우연한 언급은 제외).

    요약·본문까지 보면 "active implantable medical devices"처럼 문서 범위를 설명하는
    문장 하나로 모든 지침이 제품 항목으로 오분류된다. 제품 판정은 제목만 본다.
    """
    title, _ = _item_text(item)
    return bool(_PRODUCT_RE.search(title))


def _is_ivd_only(item):
    title, _ = _item_text(item)
    return bool(IVD_RE.search(title)) and not matches_product(item)


def _is_individual_product(item):
    title, _ = _item_text(item)
    if re.search(r"guidance on classification|classification rules|"
                 r"classification regulation|classification of medical devices", title, re.IGNORECASE):
        # 수평 분류 지침(예: MDCG 2021-24)은 개별 품목 분류가 아니다.
        return False
    return bool(_INDIVIDUAL_RE.search(title))


def _is_register(item):
    title, _ = _item_text(item)
    if re.search(r"register medical devices to place on the market", title, re.IGNORECASE):
        return False  # 등록 의무 안내(수평규격)이지 목록 문서가 아니다.
    return bool(_REGISTER_RE.search(title))


def _is_news(item):
    title, _ = _item_text(item)
    return bool(_NEWS_RE.search(title))


def _is_authority_document(item):
    title, _ = _item_text(item)
    return (item.get("publisher") in AUTHORITY_PUBLISHERS
            or bool(_AUTHORITY_RE.search(title)))


def _result(taewoong, category):
    return {"taewoong_relevant": taewoong,
            "view_tab": VIEW_TAEWOONG if taewoong else VIEW_GENERAL,
            "doc_category": category}


def classify(item):
    """Return the applicability record for a stored item.

    Keys: ``taewoong_relevant`` (bool), ``view_tab`` (str), ``doc_category`` (str).
    """
    title, _ = _item_text(item)

    if is_non_device(item) or not title.strip():
        return _result(False, CATEGORY_REGISTER)

    if _is_register(item):
        return _result(False, CATEGORY_REGISTER)

    if _is_ivd_only(item):
        return _result(False, CATEGORY_PRODUCT if _is_individual_product(item)
                       else CATEGORY_HORIZONTAL)

    if _is_individual_product(item):
        return _result(matches_product(item), CATEGORY_PRODUCT)

    if re.search(r"pharmacopoeia|약전|규격집", title, re.IGNORECASE):
        return _result(True, CATEGORY_TEST_STANDARD)

    if matches_product(item):
        return _result(True, CATEGORY_PRODUCT)

    if _is_news(item):
        return _result(False, CATEGORY_REGISTER)

    if _is_authority_document(item):
        # 적용 규제기관(MDSAP·EU MDR·MFDS·MHRA 등)이 발행한 규제 문서는
        # 태웅메디칼의 QMS·SOP·심사 대응 자료로 본다.
        return _result(True, CATEGORY_HORIZONTAL)

    if _HORIZONTAL_RE.search(title):
        return _result(True, CATEGORY_HORIZONTAL)

    return _result(False, CATEGORY_REGISTER)


def apply_classification(item):
    """Write the classification onto the item in place and return it."""
    item.update(classify(item))
    return item
