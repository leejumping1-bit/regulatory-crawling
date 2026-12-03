"""
요약 엔진
- 기본값: API 키 없이 동작하는 규칙기반(추출식) 요약
- 추후 API 키를 연동하고 싶으면 환경변수(GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY 중 하나)를
  등록하기만 하면 자동으로 LLM 요약으로 전환된다 (아래 summarize() 참고). 여러 개가 설정되어 있으면
  GEMINI_API_KEY를 가장 먼저 사용한다(무료 등급 우선).
"""
import hashlib
import json
import os
import re
import tempfile
import time
from datetime import date
from pathlib import Path

# 제조업체 의무 판정은 내부 SOP 개정 여부가 아니라, 원문에 제조업체의
# 의무·책임·문서화 요구가 명시되어 있는지를 확인한다.
#
# 판정 규칙(심사 대응용, 오탐 최소화):
#   한 문장 안에 ① 의무 주체(manufacturer(s), 제조업체, 제조자, 제조업자, 제조사)와
#   ② 실제 요구 표현(shall, must, should, required to, obligation, duty, 책임,
#      "해야 한다", "할 의무" 등)이 함께 있어야 한다.
#   문서 머리말·메타데이터(예: "manufacturer: La Science; \nCECP dossier No: ..."나
#   "EU technical documentation")처럼 주체와 명사만 나열된 줄은 요구 문장이 아니므로
#   별표(★) 대상이 아니다. 문장 종결부호(. ; ! ?)와 메타데이터 줄을 넘어 매칭하지 않는다.
#   (PDF 추출본처럼 줄바꿈만으로 끊긴 문장은 예외적으로 이어 붙인다.)
MANUFACTURER_SUBJECT_PATTERN = (
    r"\bmanufacturers?\b(?!-)|제조업체|제조업자|제조자|제조사"
)

MANUFACTURER_OBLIGATION_EXPRESSION_PATTERN = r"""
    \bshall\b | \bmust\b | \bshould\b | \bought\s+to\b |
    \brequired\s+to\b | \b(?:is|are|was|were)\s+required\b |
    \b(?:have|has|had)\s+to\b | \b(?:need|needs)\s+to\b |
    \bobliged\s+to\b | \bobligated\s+to\b |
    \bobligations?\b | \bduties\b | \bduty\b |
    \b(?:is|are)\s+responsible\s+for\b | \bresponsibility\b |
    해야\s*(?:한다|함|합니다|한다\.) | 하여야\s*(?:한다|함|합니다) |
    할\s*의무 | 의무가\s*있 | 의무를\s*진 | 의무를\s*부담 | 의무이다 |
    책임이\s*있 | 책임이다 | 책임을\s*진 |
    (?:준수|유지|작성|제출|보관|기록|통보|보고|이행|수행|관리|구축|지정|등록)해야 |
    (?:준수|유지|작성|제출|보관|기록|통보|보고|이행|수행|관리|구축|지정|등록)하여야 |
    의무가\s*발생 |
    [가-힣]+야\s*하는 |
    필수적이다 | 필수로
"""

# 같은 문장에서 의무가 명시적으로 부정된 경우는 ★ 대상이 아니다.
MANUFACTURER_OBLIGATION_NEGATION_PATTERN = r"""
    \bnot\s+required\b | \bno\s+obligations?\b | \bnot\s+obliged\b |
    \bnot\s+obligated\b | \b(?:does|do|did)\s+not\s+impose\b |
    \bno\s+duty\b | \bno\s+responsibility\b |
    \bno\s+(?:manufacturer|manufacturers|제조업체|제조업자)\b |
    \b(?:does|do|did)\s+not\s+need\b |
    \bno\s+longer\s+(?:have|has|had|need)\s+to\b |
    \bno\s+longer\s+be\s+required\b | \bno\s+longer\s+required\b |
    \bdecrease\s+(?:the\s+)?regulatory\s+burden\b |
    의무가\s*없 | 의무는\s*없 | 의무를\s*지지\s*않 | 의무를\s*부담하지\s*않 |
    의무를\s*(?:규정|부과)하지\s*않 |
    의무는\s*(?:확인|명시|규정)되지\s*않 | 해당하지\s*않
"""

_SENTENCE_BOUNDARY_RE = re.compile(r"[.!?;\n]+")
_SENTENCE_END_RE = re.compile(r"[.!?;。！？]$|(?:다|함|음|됨)\.$")
# "manufacturer: La Science" 처럼 라벨:값 형태의 메타데이터 줄은 문장이 아니므로
# 앞뒤 줄과 합치지 않고 독립된 단위로 본다.
_LABEL_LINE_RE = re.compile(r"^[^:：]{1,40}[:：]\s*\S")
_SUBJECT_RE = re.compile(MANUFACTURER_SUBJECT_PATTERN, re.IGNORECASE)
_OBLIGATION_RE = re.compile(
    MANUFACTURER_OBLIGATION_EXPRESSION_PATTERN, re.IGNORECASE | re.VERBOSE
)
_NEGATION_RE = re.compile(
    MANUFACTURER_OBLIGATION_NEGATION_PATTERN, re.IGNORECASE | re.VERBOSE
)
# 서법조동사(shall/must/...)는 뒤 문장의 주어를 따라가므로,
# 제조업체 언급과 모달 사이에 관계·지시사(that/which/who/whose)가 있으면
# 그 의무의 주체가 제조업체가 아닐 수 있다(예: "... supplied by the manufacturer
# that description shall be made publicly available").
_MODAL_OBLIGATION_RE = re.compile(
    r"\bshall\b|\bmust\b|\bshould\b|\bought\s+to\b|\brequired\s+to\b|"
    r"\b(?:is|are|was|were)\s+required\b|\b(?:have|has|had)\s+to\b|"
    r"\b(?:need|needs)\s+to\b",
    re.IGNORECASE,
)
_RELATIVE_MARKER_RE = re.compile(r"\b(?:that|which|who|whose)\b\s+\w", re.IGNORECASE)
# "the owner or operator of the API manufacturer would be required to ..."처럼
# 전치사구 뒤에 나온 제조업체는 문장의 주어가 아니라 수식 대상이다.
_OBJECT_MARKER_RE = re.compile(
    r"\b(?:to|for|of|by|from|with)\s+(?:[\w-]+\s+){0,3}$", re.IGNORECASE
)
# 2인칭 지침 문장 — 제목이 제조업체/산업계 지침일 때만 제조업체 의무로 본다.
_SECOND_PERSON_OBLIGATION_RE = re.compile(
    r"\byou\s+(?:must|should|need\s+to|have\s+to|are\s+required\s+to|ought\s+to)\b",
    re.IGNORECASE,
)
# "You should submit two copies"처럼 의견 제출·서식 안내에 나오는 2인칭 문장은
# 제조업체 의무가 아니다. 문장에 기기·규제 대상이 함께 나올 때만 인정한다.
_SECOND_PERSON_CONTEXT_RE = re.compile(
    r"\bdevices?\b|\bmedical\b|\blabel(?:ing|s)?\b|\brecall|\breport|\brecord|\bdocumentation|"
    r"\bregistration\b|\blisting\b|\bpremarket\b|510\(k\)|\bsurveillance\b|\bcomplaint|"
    r"\bclinical\b|\bperformance\b|\bquality\s+system\b|instructions?\s+for\s+use|\bIFU\b",
    re.IGNORECASE,
)
_MANUFACTURER_GUIDANCE_TITLE_RE = re.compile(
    r"for\s+manufacturers?|guidance\s+for\s+industry|manufacturer\s+guidance",
    re.IGNORECASE,
)
# 제조업체 언급과 요구 표현이 같은 문장 안에서 이 정도 안에 있어야
# 서로 같은 요구 문장으로 본다(한국어는 서술어가 문장 끝에 오므로 여유를 둔다).
_OBLIGATION_PROXIMITY = 400
# 영문/국문 PDF 추출본은 "줄바꿈으로만" 문장이 끊기기도 하므로,
# 다음 줄이 소문자·비ASCII(한글 등)·연속 기호로 시작하면 같은 문장의 줄바꿈으로 본다.
_LINE_CONTINUATION_RE = re.compile(r"^[a-z(\[.,;:)\]%·/]|^[^\x00-\x7f]")

SCOPE_KEYWORDS = {
    "체외진단 의료기기": [r"체외진단", r"\bIVD\b", r"in vitro diagnostic"],
    "디지털 의료기기": [r"디지털\s*의료", r"소프트웨어", r"\bAI\b", r"\bSaMD\b", r"software as a medical device"],
    "이식형 의료기기": [r"이식형", r"임플란트", r"\bimplant\b"],
}

SUMMARY_CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "summary_cache.json"
SUMMARY_USAGE_PATH = Path(__file__).resolve().parent.parent / "data" / "summary_usage.json"
# 요약 규칙이 바뀌면(예: 영문 원문을 그대로 붙이지 않고 한국어로 요약) 캐시 키도 바뀌어야
# 예전 영문 요약이 캐시에서 다시 돌아오지 않는다.
SUMMARY_CACHE_VERSION = "ko2"
_SUMMARY_CACHE = None
_LAST_GEMINI_REQUEST = 0.0

# AI 호출 상태 — 한도(429/quota)에 부딪히면 남은 항목은 다음 실행에서 이어서 처리한다.
_AI_STATE = {"quota_exhausted": False, "last_error": ""}
_QUOTA_ERROR_RE = re.compile(
    r"429|quota|resource[_ ]?exhausted|rate.?limit|too many requests|exceeded|insufficient",
    re.IGNORECASE,
)
AI_KEY_NAMES = ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")


def ai_configured():
    """True when at least one LLM API key is available (env or Streamlit secrets)."""
    return any(_api_key(name) for name in AI_KEY_NAMES)


def _api_key(name):
    """Read an API key from the environment, else from Streamlit secrets when hosted."""
    value = os.environ.get(name)
    if value:
        return value
    try:  # Streamlit Cloud 배포에서는 st.secrets에 넣은 경우가 많다.
        import streamlit as st
        return st.secrets.get(name)
    except Exception:
        return None


def ai_quota_exhausted():
    """True when the provider answered with a quota/rate-limit error in this run."""
    return _AI_STATE["quota_exhausted"]


def ai_budget_available():
    """Public wrapper: False when SUMMARY_DAILY_REQUEST_LIMIT for today is used up."""
    return _ai_budget_available()


def reset_ai_state():
    """Clear the per-run AI state (used by tests and explicit re-runs)."""
    _AI_STATE["quota_exhausted"] = False
    _AI_STATE["last_error"] = ""


def _note_ai_error(exc):
    """Remember a provider failure; a quota/rate-limit answer stops further calls."""
    message = str(exc)
    _AI_STATE["last_error"] = message[:300]
    if _QUOTA_ERROR_RE.search(message):
        _AI_STATE["quota_exhausted"] = True


def _summary_cache():
    global _SUMMARY_CACHE
    if _SUMMARY_CACHE is None:
        try:
            _SUMMARY_CACHE = json.loads(SUMMARY_CACHE_PATH.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            _SUMMARY_CACHE = {}
    return _SUMMARY_CACHE


def _summary_cache_key(title, body_text):
    raw = f"{SUMMARY_CACHE_VERSION}\0{title}\0{body_text}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _cached_summary(title, body_text):
    return _summary_cache().get(_summary_cache_key(title, body_text))


def _save_cached_summary(title, body_text, summary):
    cache = _summary_cache()
    cache[_summary_cache_key(title, body_text)] = summary
    SUMMARY_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        prefix="summary_cache.", suffix=".tmp", dir=SUMMARY_CACHE_PATH.parent
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, SUMMARY_CACHE_PATH)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def _daily_ai_requests():
    try:
        payload = json.loads(SUMMARY_USAGE_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return 0
    return int(payload.get(date.today().isoformat(), 0))


def _record_ai_request():
    SUMMARY_USAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        payload = json.loads(SUMMARY_USAGE_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        payload = {}
    today = date.today().isoformat()
    payload[today] = int(payload.get(today, 0)) + 1
    fd, temp_path = tempfile.mkstemp(
        prefix="summary_usage.", suffix=".tmp", dir=SUMMARY_USAGE_PATH.parent
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, SUMMARY_USAGE_PATH)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def _ai_budget_available():
    configured = os.environ.get("SUMMARY_DAILY_REQUEST_LIMIT")
    if configured is None:
        return True
    limit = int(configured)
    return limit > 0 and _daily_ai_requests() < limit


def _contains_any_pattern(text: str, patterns) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL) for pattern in patterns)


# ---------------------------------------------------------------------------
# 한국어 요약 보장
#
# 01 월별 업데이트 요약 보고서는 다른 직원도 보는 문서다. 규칙기반 fallback이
# 영문 원문 문장을 그대로 붙이면 요약이 영문으로 보이므로, 영문 본문은 "한국어
# 핵심 문장 번역 + 한국어 템플릿"으로 재구성한다. 번역기를 쓸 수 없는 환경(오프라인,
# 차단)에서는 원문에서 확인한 사실만 한국어로 정리한 요약을 만든다. 어느 경우에도
# 영문 문장을 요약 본문에 그대로 옮기지 않는다.
# ---------------------------------------------------------------------------
_HANGUL_RE = re.compile(r"[가-힣]")
_LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
TRANSLATION_CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "translation_cache.json"
TRANSLATION_ENDPOINT = "https://translate.googleapis.com/translate_a/single"
TRANSLATION_TIMEOUT = 8
# 한 실행에서 번역 API를 너무 여러 번 부르지 않도록 상한을 둔다(차단·지연 예방).
# 상한을 넘으면 예외 없이 한국어 대체 요약으로 넘어간다.
TRANSLATION_MAX_REQUESTS = int(os.environ.get("TRANSLATION_MAX_REQUESTS", "150"))
_TRANSLATION_STATE = {"requests": 0}
_TRANSLATION_CACHE = None


def hangul_ratio(text):
    """Return the Hangul share of the letters in ``text`` (0.0 ~ 1.0)."""
    text = str(text or "")
    hangul = len(_HANGUL_RE.findall(text))
    latin = len(_LATIN_LETTER_RE.findall(text))
    if hangul + latin == 0:
        return 0.0
    return hangul / (hangul + latin)


def is_korean_text(text, threshold=0.3):
    """True when a passage is written in Korean rather than copied from English.

    숫자·날짜만 있는 짧은 조각(영문 글자가 없음)은 한국어 요약의 일부로 본다.
    """
    text = str(text or "").strip()
    if not text:
        return False
    if not _LATIN_LETTER_RE.search(text):
        return True
    return hangul_ratio(text) >= threshold


def looks_english_body(text, min_latin=120):
    """True when a source text is mostly English (so it needs Korean rendering)."""
    text = str(text or "")
    latin = len(_LATIN_LETTER_RE.findall(text))
    if latin < min_latin:
        return False
    return hangul_ratio(text) < 0.2


def _translation_cache():
    global _TRANSLATION_CACHE
    if _TRANSLATION_CACHE is None:
        try:
            _TRANSLATION_CACHE = json.loads(TRANSLATION_CACHE_PATH.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            _TRANSLATION_CACHE = {}
    return _TRANSLATION_CACHE


def _save_cached_translation(key, value):
    cache = _translation_cache()
    cache[key] = value
    try:
        TRANSLATION_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(
            prefix="translation_cache.", suffix=".tmp", dir=TRANSLATION_CACHE_PATH.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, TRANSLATION_CACHE_PATH)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
    except OSError:
        pass


def _translation_request(text):
    """POST one block of English text to the public translation endpoint."""
    import urllib.parse
    import urllib.request

    data = urllib.parse.urlencode(
        {"client": "gtx", "sl": "en", "tl": "ko", "dt": "t", "q": text}
    ).encode("utf-8")
    request = urllib.request.Request(
        TRANSLATION_ENDPOINT,
        data=data,
        headers={
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
            "User-Agent": "Mozilla/5.0 (compatible; regulatory-summary/1.0)",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TRANSLATION_TIMEOUT) as response:
        payload = json.loads(response.read(200000).decode("utf-8"))
    segments = payload[0] if isinstance(payload, list) and payload else []
    return "".join(seg[0] for seg in segments if isinstance(seg, list) and seg and isinstance(seg[0], str))


def _polish_translation(text):
    """Fix recurring terms that machine translation renders oddly."""
    value = str(text or "")
    for pattern, replacement in (
        (r"작업 계약|작업 협정|업무 약정", "업무 협약(working arrangement)"),
        (r"의료 기기", "의료기기"),
        (r"체외 진단", "체외진단"),
        (r"품질 관리", "품질관리"),
        (r"\b장치\b", "기기"),
        (r"검역", "격리"),
    ):
        value = re.sub(pattern, replacement, value)
    return value


def translate_to_korean(text, *, allow_network=True):
    """Translate English text into Korean; return ``""`` when unavailable.

    공개 규제 원문만 다루며, 결과는 data/translation_cache.json 에 캐시해 같은
    문장을 다음 실행에서 다시 번역하지 않는다. 네트워크·응답 문제는 예외 대신
    빈 문자열로 알린다(호출부가 한국어 대체 요약으로 넘어간다).
    """
    text = str(text or "").strip()
    if not text or not _LATIN_LETTER_RE.search(text):
        return text if text and is_korean_text(text) else ""
    if os.environ.get("SUMMARY_TRANSLATION_DISABLED") in {"1", "true", "yes"}:
        allow_network = False
    key = hashlib.sha256((SUMMARY_CACHE_VERSION + "\0" + text).encode("utf-8")).hexdigest()
    cached = _translation_cache().get(key)
    if isinstance(cached, str) and cached.strip():
        return _polish_translation(cached)
    if not allow_network or len(text) > 4500:
        return ""
    if _TRANSLATION_STATE["requests"] >= TRANSLATION_MAX_REQUESTS:
        return ""
    _TRANSLATION_STATE["requests"] += 1
    try:
        translated = _translation_request(text).strip()
    except Exception as exc:  # noqa: BLE001 - 번역 실패는 요약 실패가 아니다.
        print(f"[summarizer] 한국어 번역 실패, 한국어 요약으로 대체: {exc}")
        return ""
    if translated and _HANGUL_RE.search(translated):
        translated = _polish_translation(translated)
        _save_cached_translation(key, translated)
        return translated
    return ""


def korean_change_note(note, when=""):
    """Render an official change note as Korean text for the summary."""
    note = str(note or "").strip()
    if not note:
        return ""
    if is_korean_text(note):
        return note
    translated = translate_to_korean(note)
    if translated and is_korean_text(translated):
        return translated
    if note.strip().rstrip(".").lower() == "first published":
        return "최초 게시되었습니다. 이전 버전과의 비교는 확인되지 않았습니다."
    date_text = f"({when})" if when else ""
    return (f"공식 변경 이력이 {date_text} 확인되었습니다. 세부 변경 내용은 영문 원문을 확인해야 합니다."
            "").strip()


def guess_scope(text: str, *, title: str | None = None, publisher: str | None = None) -> str:
    """Infer scope, using title-only rules for MFDS to avoid PDF incidental mentions."""
    value = text or ""
    title_value = title if title is not None else value
    if publisher and re.search(r"\bMFDS\b|식품의약품안전처", publisher, re.IGNORECASE):
        if re.search(r"디지털", title_value, re.IGNORECASE):
            return "디지털 의료기기"
        if "체외" in title_value:
            return "체외진단 의료기기"
        return "종합"

    if publisher and re.search(r"\bMDCG\b", publisher, re.IGNORECASE):
        # 제목에 단일 규제 신호(2017/746·IVDR·in vitro / 2017/745·MDR)가 있으면
        # 본문의 인용 문구보다 제목을 우선한다. MDCG 2020-16 rev.5처럼 제목은
        # IVD 문서인데 본문에 "MDR"이 인용되어 종합으로 넘어가던 문제를 막는다.
        title_signals = set()
        if re.search(r"2017/746|\bIVDR\b|in[\s-]*vitro|\bIVDs?\b", title_value, re.IGNORECASE):
            title_signals.add("체외진단 의료기기")
        if re.search(r"2017/745|\bMDR\b", title_value, re.IGNORECASE):
            title_signals.add("MDR")
        if len(title_signals) == 1:
            return next(iter(title_signals))

        mdcg_value = f"{title_value}\n{value}"
        mdcg_scopes = set()
        if re.search(r"\bMDR\b", mdcg_value, re.IGNORECASE):
            mdcg_scopes.add("MDR")
        if re.search(r"\bIVDR\b|\bin\s+vitro\b|\bvitro\b", mdcg_value, re.IGNORECASE):
            mdcg_scopes.add("체외진단 의료기기")
        if re.search(r"digital(?:\W+\w+){0,2}\W+medical\s+devices?", mdcg_value, re.IGNORECASE):
            mdcg_scopes.add("디지털 의료기기")
        if re.search(r"\bmedical\s+devices?\b", mdcg_value, re.IGNORECASE):
            mdcg_scopes.add("일반 의료기기 범주")
        if mdcg_scopes == {"일반 의료기기 범주"}:
            return "종합"
        mdcg_scopes.discard("일반 의료기기 범주")
        return next(iter(mdcg_scopes)) if len(mdcg_scopes) == 1 else "종합"

    if title is not None:
        title_scopes = set()
        body_scopes = set()
        if re.search(r"\bIVDR\b|\bin\s+vitro\b|\bvitro\b", title_value, re.IGNORECASE):
            title_scopes.add("체외진단 의료기기")
        if re.search(r"digital", title_value, re.IGNORECASE):
            title_scopes.add("디지털 의료기기")
        if re.search(r"\b(?:implant|implantable|implantation)\b|이식형", title_value, re.IGNORECASE):
            title_scopes.add("이식형 의료기기")

        if re.search(r"\bIVDR\b|\bin\s+vitro\b|\bvitro\b", value, re.IGNORECASE):
            body_scopes.add("체외진단 의료기기")
        if re.search(r"digital", value, re.IGNORECASE):
            body_scopes.add("디지털 의료기기")
        if re.search(r"\b(?:implant|implantable|implantation)\b|이식형", value, re.IGNORECASE):
            body_scopes.add("이식형 의료기기")

        # MD/MDR/medical device(s)는 일반적인 규제·제품군 표현이므로
        # 이식형 판정 신호로 사용하지 않는다.
        if len(title_scopes) == 1 and not (body_scopes - title_scopes):
            return next(iter(title_scopes))
        return "종합"

    has_mdr = bool(re.search(r"\bMDR\b|Regulation\s*\(EU\)\s*2017/745", value, re.IGNORECASE))
    has_ivdr = bool(re.search(r"\bIVDR\b|Regulation\s*\(EU\)\s*2017/746", value, re.IGNORECASE))
    if has_mdr and has_ivdr:
        return "종합"

    for scope, patterns in SCOPE_KEYWORDS.items():
        if _contains_any_pattern(value, patterns):
            return scope
    return "종합"


def _obligation_sentences(text: str):
    """Split text into sentence units that never bridge a terminator or metadata line.

    PDF/HTML 추출본은 한 문장을 여러 줄로 나눠 놓기도 하고(줄바꿈 = 줄바꿈만),
    반대로 "manufacturer: La Science;" 같은 메타데이터를 한 줄씩 나열하기도 한다.
    따라서 줄바꿈만으로 문장을 끊으면 후자의 오탐(메타데이터)은 막지만,
    전자(제조업체가 ... 하여야 한다)의 진짜 요구 문장을 놓치게 된다.
    여기서는 줄바꿈을 빈칸으로 보고 이어 붙이되,
    ". ! ? ;" 같은 문장 종결부호와 "라벨: 값" 메타데이터 줄에서는 반드시 끊는다.
    """
    buffer = ""

    def flush():
        nonlocal buffer
        pending, buffer = buffer, ""
        for chunk in _SENTENCE_BOUNDARY_RE.split(pending):
            sentence = re.sub(r"\s+", " ", chunk).strip()
            if sentence:
                yield sentence

    lines = (text or "").splitlines()
    for index, raw_line in enumerate(lines):
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            yield from flush()
            continue
        if _LABEL_LINE_RE.match(line) and not _OBLIGATION_RE.search(line):
            yield from flush()
            yield line
            continue
        buffer = f"{buffer} {line}".strip() if buffer else line
        if _SENTENCE_END_RE.search(line):
            yield from flush()
            continue
        # 다음 줄이 새 항목/머리말로 보이면(대문자·번호·불릿 시작) 문장을 끊고,
        # 문장 중간에서 줄바꿈된 것으로 보이면(소문자·한글 시작) 이어 붙인다.
        following = next((l.strip() for l in lines[index + 1:] if l.strip()), "")
        if not following or not _LINE_CONTINUATION_RE.match(following):
            yield from flush()
    yield from flush()


def _sentence_states_manufacturer_obligation(sentence: str) -> bool:
    """True only when one sentence names the manufacturer and states a duty.

    A bare manufacturer mention next to a noun (documentation, record, provide,
    notify, comply) is not a requirement statement, so it is not enough.
    Negated obligations ("no obligation on manufacturers") are excluded, and a
    manufacturer that appears as the object of a modal ("to/for/of the
    manufacturer") is not the obliged party.
    """
    subjects = list(_SUBJECT_RE.finditer(sentence))
    if not subjects:
        return False
    obligation = _OBLIGATION_RE.search(sentence)
    if not obligation:
        return False
    if _NEGATION_RE.search(sentence):
        return False
    modal = _MODAL_OBLIGATION_RE.search(obligation.group(0))
    for subject in subjects:
        if abs(subject.start() - obligation.start()) > _OBLIGATION_PROXIMITY:
            continue
        if modal and subject.start() < obligation.start() and _RELATIVE_MARKER_RE.search(
            sentence[subject.end():obligation.start() + len(obligation.group(0))]
        ):
            continue
        if modal and subject.start() > obligation.start():
            # 조동사 뒤에 나온 제조업체는 목적어이거나("to/for/of the manufacturer")
            # 수동태의 행위자일 뿐 의무의 주체가 아니다.
            # 예: "The notified body shall inform the manufacturer."
            continue
        if (modal and subject.start() < obligation.start()
                and _OBJECT_MARKER_RE.search(sentence[:subject.start()])):
            # "... of the API manufacturer would be required to" — 전치사구가 수식하는
            # 제조업체는 의무 주체가 아니다. ("responsibility of the manufacturer"처럼
            # 의무 표현이 명사인 경우는 여기에 해당하지 않는다.)
            continue
        return True
    return False


def guess_manufacturer_obligation(title: str, body: str | None = None) -> bool:
    """Detect explicit manufacturer obligations, responsibilities, or documentation duties.

    ★ is set only when the source text contains a sentence that names the
    manufacturer as the obliged party and states an actual requirement. Metadata
    lines, headings that only list a manufacturer name, and mentions of
    documentation/records without a requirement expression do not qualify.

    Second-person guidance ("you must ...") counts only when the document title
    identifies manufacturer or industry guidance, because otherwise the addressee
    is unknown to the text.
    """
    text = body or ""
    if any(
        _sentence_states_manufacturer_obligation(sentence)
        for sentence in _obligation_sentences(text)
    ):
        return True
    if title and _MANUFACTURER_GUIDANCE_TITLE_RE.search(title):
        for sentence in _obligation_sentences(text):
            if (_SECOND_PERSON_OBLIGATION_RE.search(sentence)
                    and _SECOND_PERSON_CONTEXT_RE.search(sentence)
                    and not _NEGATION_RE.search(sentence)):
                return True
    return False


# Backward-compatible alias for older callers/data refresh scripts.
guess_sop_flag = guess_manufacturer_obligation


def _headline_sentence(text: str, limit: int = 220) -> str:
    """Turn the top-scored extracted sentence into a one-line 핵심 내용."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip(" \t-•*")
    if not clean:
        return ""
    if len(clean) <= limit:
        return clean
    cut = clean[:limit]
    ends = list(re.finditer(r"[.!?。！？](?=\s|$)", cut))
    if ends and ends[-1].end() > 60:
        return cut[:ends[-1].end()]
    return cut.rstrip() + "…"


# 영문 본문 요약용 어휘 — 규칙기반 요약이 영문을 그대로 붙이지 않고
# 어떤 규제 주제를 다루는지 한국어로 정리할 때 쓴다.
_TOPIC_GLOSSARY = (
    (r"post[-\s]?market surveillance|\bPMS\b", "시판 후 감시(PMS)"),
    (r"\bvigilance\b|adverse (?:incident|event)", "이상사례 감시(vigilance)"),
    (r"\bUDI\b|unique device identification", "고유식별기호(UDI)"),
    (r"conformity assessment", "적합성 평가"),
    (r"\bCE[\s-]?mark", "CE 마킹"),
    (r"notified bod(?:y|ies)", "인증기관(notified body)"),
    (r"clinical (?:investigation|trial|evaluation)s?", "임상시험·임상평가"),
    (r"performance (?:study|studies|evaluation)", "성능 평가"),
    (r"technical documentation", "기술문서"),
    (r"quality (?:management )?system|\bQMS\b", "품질경영시스템"),
    (r"\bEudamed\b", "EUDAMED"),
    (r"\bregistration\b", "등록"),
    (r"\blabell?ing\b", "표시·라벨링"),
    (r"instructions for use|\bIFU\b", "사용설명서"),
    (r"\bconsultation\b", "공개 의견수렴"),
    (r"\bguidance\b", "가이던스"),
    (r"remanufactur", "재제조"),
    (r"in[\s-]vitro diagnostic|\bIVDs?\b", "체외진단의료기기"),
    (r"\bimplant", "이식형 기기"),
    (r"artificial intelligence|\bmachine learning\b|\bAI\b", "소프트웨어·인공지능"),
    (r"\brecall", "회수·시정조치"),
    (r"\bfees?\b", "수수료"),
    (r"\bexemptions?\b", "예외·면제"),
    (r"transition(?:al)? (?:period|provision)", "경과규정"),
    (r"\bpenalt(?:y|ies)\b", "제재·벌칙"),
)

_DOC_KIND_HINTS = (
    (r"press release", "보도자료"),
    (r"consultation", "공개 의견수렴 문서"),
    (r"\balert\b|safety information|\brecall", "안전성 알림·회수 정보"),
    (r"implementing regulation|delegated (?:act|regulation)", "시행·위임 규정 관련 문서"),
    (r"\bguidance\b", "가이던스"),
    (r"\breport\b", "보고서"),
    (r"\bregulation\b", "규정 관련 문서"),
)

_EN_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
# GOV.UK·EU 페이지의 머리말·내비게이션 문구: 요약 근거로 쓰지 않는다.
_EN_PAGE_NOISE_RE = re.compile(
    r"print this page|get emails? (about|for) this page|see all updates|show all updates|"
    r"skip to main content|cookies?|follow us|sign up|subscribe|unsubscribe|back to top|"
    r"is there anything wrong with this page|all content is available under|"
    r"read more|online version|print as pdf|trouble reading this e-?mail|"
    r"privacy statement|personal data|webmaster|newsletter of|all rights reserved|"
    r"2018/1725",
    re.IGNORECASE,
)


def _clean_english_sentence(sentence):
    """Remove page furniture glued to a sentence and collapse whitespace."""
    value = re.sub(r"\s+", " ", str(sentence or "")).strip()
    value = _EN_PAGE_NOISE_RE.sub(" ", value)
    value = re.sub(r"\b(?:From|Published|Last updated):\s*", " ", value)
    return re.sub(r"\s+", " ", value).strip(" \t-•*;,")


def _english_sentences(body_text):
    """Split an English source body into sentence-like passages."""
    text = re.sub(r"\s+", " ", str(body_text or "")).strip()
    if not text:
        return []
    sentences = []
    for chunk in _EN_SENTENCE_SPLIT_RE.split(text):
        cleaned = _clean_english_sentence(chunk)
        if len(cleaned) >= 30 and len(re.sub(r"[^A-Za-z]", "", cleaned)) >= 25:
            sentences.append(cleaned)
    return sentences


def _key_english_sentences(body_text, max_sentences=4):
    """Pick the sentences that carry the document's regulatory substance."""
    sentences = _english_sentences(body_text)
    if not sentences:
        return []
    keywords = ("medical device", "in vitro", "ivd", "mdr", "ivdr", "manufacturer",
                "requirement", "shall", "must", "should", "guidance", "consultation",
                "regulation", "patient", "safety", "eudamed", "udi")
    total = len(sentences)
    scored = []
    for index, sentence in enumerate(sentences):
        low = sentence.lower()
        score = sum(1 for keyword in keywords if keyword in low)
        if 60 <= len(sentence) <= 420:
            score += 2
        if index < max(1, total // 5):
            score += 2  # 문서 앞머리의 요지 문장을 우선한다.
        if _EN_PAGE_NOISE_RE.search(sentence):
            score -= 6
        if " | " in sentence:
            score -= 3  # 메뉴·구분자로 이어진 내비게이션 문장
        scored.append((score, -index, sentence))
    scored.sort(reverse=True)
    picked = []
    for _, negative_index, sentence in scored:
        if sentence in picked:
            continue
        picked.append((-negative_index, sentence))
        if len(picked) >= max_sentences:
            break
    return [sentence for _, sentence in sorted(picked)]


def _korean_topics(text, limit=4):
    topics = []
    for pattern, label in _TOPIC_GLOSSARY:
        if re.search(pattern, text or "", re.IGNORECASE) and label not in topics:
            topics.append(label)
    return topics[:limit]


def _korean_document_kind(text):
    for pattern, label in _DOC_KIND_HINTS:
        if re.search(pattern, text or "", re.IGNORECASE):
            return label
    return "규제 문서"


def _object_particle(text):
    """Pick 을/를 for the last Hangul syllable in ``text``."""
    cleaned = re.sub(r"[^가-힣]+$", "", str(text or ""))
    if not cleaned:
        return "을(를)"
    last = ord(cleaned[-1]) - 0xAC00
    if last < 0 or last > 11171:
        return "을(를)"
    return "을" if last % 28 else "를"


def _korean_source_identity(text):
    """Name the publishing body in Korean when the source itself names it."""
    hints = (
        (r"Medicines and Healthcare products Regulatory Agency|\bMHRA\b", "MHRA(영국)"),
        (r"Food and Drug Administration|\bFDA\b", "FDA(미국)"),
        (r"European Medicines Agency|European Commission", "유럽연합 집행위원회·EMA"),
        (r"Pharmaceuticals and Medical Devices Agency|\bPMDA\b", "PMDA(일본)"),
        (r"Therapeutic Goods Administration|\bTGA\b", "TGA(호주)"),
        (r"Health Canada", "Health Canada"),
        (r"Ministry of Food and Drug Safety|식품의약품안전처", "식품의약품안전처"),
    )
    for pattern, label in hints:
        if re.search(pattern, text or "", re.IGNORECASE):
            return label
    return ""


def _korean_fact_summary(title, body_text):
    """Korean-only summary built from facts detected in an English source.

    번역기를 쓸 수 없을 때 영문 문장을 복사하지 않고, 원문에서 확인되는 문서 성격·
    주제·제조업체 의무 문장 유무만 한국어로 정리한다.
    """
    source = f"{title}\n{body_text}"
    kind = _korean_document_kind(source)
    issuer = _korean_source_identity(source)
    topics = _korean_topics(source)
    obligation_sentences = [
        sentence for sentence in _obligation_sentences(body_text)
        if _sentence_states_manufacturer_obligation(sentence)
    ]
    who = issuer or "공식 기관"
    topic_text = ", ".join(topics) if topics else "의료기기 규제 관련 사항"
    headline = f"{who}에서 공개한 {kind}로, {topic_text}{_object_particle(topic_text)} 다룹니다."
    if obligation_sentences:
        obligation = (f"제조업체의 의무·책임을 명시한 문장이 원문에 "
                      f"{len(obligation_sentences)}건 확인됩니다. 세부 요구사항은 첨부·원문에서 확인해야 합니다.")
    else:
        obligation = "제조업체에 대한 명시적 의무 문장은 원문에서 확인되지 않았습니다. 변경·적용 대상만 확인하세요."
    return (
        f"[문서 제목] {title}\n"
        f"[핵심 내용] {headline}\n"
        f"[문서 성격] {who}의 {kind}입니다.\n"
        f"[주요 주제] {topic_text}\n"
        f"[규제상 제조업체 의무 검토] {obligation}\n"
        "[변경·영향 검토] 시행일과 적용 대상, 인증·심사 절차에 변화가 있는지 확인해야 합니다.\n"
        "[확인 필요] 영문 공식 원문을 한국어로 자동 번역하지 못해, 원문에서 확인되는 항목만 한국어로 정리했습니다. 세부 내용은 링크된 원문에서 직접 확인해야 합니다.\n"
        "[요약 한계] 규칙기반 fallback은 원문을 완전하게 번역하거나 법률적 의미를 확정하지 않습니다."
    )


def _korean_summary_from_english(title, body_text, max_sentences=5):
    """Render an English source as a Korean summary (never verbatim English)."""
    picked = _key_english_sentences(body_text, max_sentences=min(4, max_sentences))
    lines = []
    if picked:
        translated = translate_to_korean("\n".join(picked))
        lines = [line.strip(" \t-•*") for line in translated.splitlines() if line.strip()]
        if len(lines) != len(picked):
            lines = [text for text in (translate_to_korean(sentence) for sentence in picked) if text]
    unique_lines = []
    for line in lines:
        if line and is_korean_text(line) and line not in unique_lines:
            unique_lines.append(line)
    lines = unique_lines
    if not lines:
        return _korean_fact_summary(title, body_text)

    headline = _headline_sentence(lines[0])
    bullets = lines[1:] if len(lines) > 1 else lines
    points = "\n".join(f"  - {line}" for line in bullets)
    scope = guess_scope(body_text, title=title)
    return (
        f"[문서 제목] {title}\n"
        f"[핵심 내용] {headline}\n"
        f"[원문 핵심 번역]\n{points}\n"
        f"[적용 범위] {scope}\n"
        "[변경·영향 검토] 개정·신설·폐지·적용 시점과 대상 제품 또는 제조·품질관리 절차에 변화가 있는지 확인해야 합니다.\n"
        "[규제상 제조업체 의무 검토] 제조업체의 의무·책임·문서화·기록 요구가 원문에 명시되어 있는지 확인해야 합니다.\n"
        "[확인 필요] 영문 공식 원문의 핵심 문장을 한국어로 옮긴 자동 요약입니다. 법적 효력, 시행일, 예외 조건은 반드시 링크된 공식 원문에서 최종 확인해야 합니다.\n"
        "[요약 한계] 규칙기반 fallback은 원문을 완전하게 번역하거나 법률적 의미를 확정하지 않습니다."
    )



def _rule_based_summary(title: str, body_text: str, max_sentences=5) -> str:
    """
    첨부 원문에서 핵심으로 보이는 문장을 추출하는 매우 단순한 규칙기반 요약.
    (정확한 의미요약이 아니라 '핵심 문장 발췌'에 가깝다는 점을 명확히 함)
    """
    if not body_text:
        return (
            f"[문서 제목] {title}\n"
            "[핵심 내용] 원문을 확보하지 못해 세부 변경사항을 자동으로 확인하지 못했습니다.\n"
            "[적용 범위] 제목상 관련 규격·가이드·규제기관 공지에 해당합니다.\n"
            "[실무 검토] 적용 대상 제품, 인증·심사 절차, 내부 품질문서에 영향이 있는지 확인해야 합니다.\n"
            "[확인 필요] 원문 링크에서 시행일, 적용 대상, 첨부파일을 직접 확인해야 합니다."
        )

    normalized_body = re.sub(r"\s+", "", body_text)
    # 영문 원문은 문장을 그대로 붙이지 않고 한국어 요약으로 재구성한다.
    # (01 보고서 요약내용이 영문으로 노출되던 원인)
    if looks_english_body(body_text):
        return _korean_summary_from_english(title, body_text, max_sentences=max_sentences)
    has_page_major_content = "주요내용" in normalized_body or "주요사항" in normalized_body
    if not has_page_major_content and re.search(r"제\s*(?:\d+\s*)?(?:장|조)|부칙", body_text):
        lines = [re.sub(r"\s+", " ", line).strip() for line in body_text.splitlines()]
        lines = [line for line in lines if len(line) >= 4]
        structure = []
        for line in lines:
            if re.search(r"^제\s*(?:\d+\s*)?(?:장|조)|^부칙", line):
                if line not in structure:
                    structure.append(line[:180])
        excerpt_candidates = [
            line for line in lines
            if len(line) >= 15
            and not re.search(r"^제\s*(?:\d+\s*)?(?:장|조)|^부칙", line)
            and any(
                kw in line for kw in ("지정", "신청", "심사", "평가", "품질", "교육", "자격", "부적합", "시정", "이의", "불만", "분쟁", "기록", "문서")
            )
        ]
        excerpt_lines = excerpt_candidates[:8] or lines[:8]
        excerpt = "\n".join(f"  - {line[:360]}" for line in excerpt_lines)
        sections = " / ".join(structure[:8]) or "본문 조문 및 부칙"
        headline = _headline_sentence(excerpt_lines[0] if excerpt_lines else sections)
        return (
            f"[문서 제목] {title}\n"
            "[문서 성격] 이 문서는 의료기기 관련 규정·고시의 전문으로, 조문 단위의 의무와 절차를 정하는 원문입니다.\n"
            f"[핵심 내용] {headline}\n"
            f"[구성] {sections}\n"
            f"[원문 주요 발췌]\n{excerpt}\n"
            "[적용 범위] 의료기기 제조·품질관리 또는 관련 기관의 지정·평가·심사 업무에 직접 적용될 수 있습니다. 제품군, 기관 역할, 심사 범위는 조문별로 대조해야 합니다.\n"
            "[시행·변경 확인] 고시일과 부칙의 시행일, 경과조치, 기존 지정·심사 건에 대한 적용례를 반드시 확인해야 합니다.\n"
            "[실무 검토] 품질관리 절차서, 심사 대응자료, 기술문서, 교육·자격관리, 협력기관 관리 기준을 개정할 필요가 있는지 담당자가 판단해야 합니다.\n"
            "[확인 필요] 전문 PDF의 전체 조문과 별표·서식이 요약에 모두 포함되지는 않으므로, 실제 적용 전에는 공식 PDF 원문을 최종 확인해야 합니다.\n"
            "[요약 한계] 규칙기반 요약은 법률적 해석이나 회사별 적용판정을 대신하지 않습니다."
        )

    # PDF 추출본은 문장이 여러 줄로 끊겨 있고, 표지·페이지 번호 같은 짧은 줄이 섞인다.
    # 소문자로 이어지는 줄은 같은 문장으로 붙이고, 문장이라 부르기 어려운 짧은
    # 표지 줄보다는 충분히 긴 문장을 우선 발췌한다.
    joined_lines = []
    for raw_line in body_text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        if (joined_lines and not re.search(r"[.!?。]$", joined_lines[-1])
                and re.match(r"^[a-z0-9(\[]", line)):
            joined_lines[-1] = f"{joined_lines[-1]} {line}"
        else:
            joined_lines.append(line)
    sentences = re.split(r'(?<=[.다음함됨음됨함임\)])\s+|\n+', "\n".join(joined_lines))
    sentences = [s.strip() for s in sentences if len(s.strip()) > 8]
    substantive = [s for s in sentences if len(s) >= 60]
    sentences = substantive or sentences

    priority_kw = ["시행일", "시행한다", "적용", "개정", "제정", "폐지", "신설", "삭제", "다음과 같이",
                   "this guidance", "applies to", "is intended", "should", "must", "requirements"]
    scored = []
    for s in sentences:
        score = sum(1 for kw in priority_kw if kw in s)
        scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    picked = [s for _, s in scored[:max_sentences]] or sentences[:max_sentences]

    excerpts = [s[:420] for s in picked]
    excerpt_text = "\n".join(f"  - {s}" for s in excerpts)
    # "한 줄 요약" 자리에는 상투적인 안내 문구 대신 실제로 추출된 핵심 문장을 둔다.
    headline = _headline_sentence(excerpts[0] if excerpts else (sentences[0] if sentences else title))
    return (
        f"[문서 제목] {title}\n"
        f"[핵심 내용] {headline}\n"
        f"[원문 핵심 발췌]\n{excerpt_text}\n"
        "[변경·영향 검토] 개정·신설·폐지·적용 시점과 대상 제품 또는 제조·품질관리 절차에 변화가 있는지 확인해야 합니다.\n"
        "[규제상 제조업체 의무 검토] 제조업체의 의무·책임·문서화·기록 요구가 원문에 명시되어 있는지 확인해야 합니다.\n"
        "[확인 필요] 본 요약은 자동 발췌이므로 법적 효력, 시행일, 예외 조건은 반드시 링크된 공식 원문과 첨부파일에서 최종 확인해야 합니다.\n"
        "[요약 한계] 규칙기반 fallback은 원문을 완전하게 번역하거나 법률적 의미를 확정하지 않습니다."
    )


def _llm_summary(title: str, body_text: str) -> str | None:
    """
    GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY 순서로 확인해서 설정된 것이 있으면
    그걸로 실제 LLM 요약을 시도한다. 아무 키도 없으면 None을 반환해 규칙기반 요약으로 대체된다.
    """
    if not _ai_budget_available():
        print("[summarizer] daily AI request limit reached; using rule-based summary")
        return None
    if _AI_STATE["quota_exhausted"]:
        print("[summarizer] AI quota exhausted in this run; using rule-based summary")
        return None

    prompt = (
        "당신은 의료기기 규제 문서를 정확하게 요약하는 분석가입니다. 아래 공식 원문만 근거로 한국어 요약을 작성하세요. "
        "원문에 없는 사실, 법적 해석, 회사 내부 절차 개정 여부는 추정하지 마세요. "
        "단순히 키워드를 나열하지 말고 문서의 목적과 규제상 의미를 연결해서 설명하세요. "
        "심사원 관점이나 내부 SOP 판단은 포함하지 마세요.\n\n"
        "모든 항목과 문장은 한국어로만 작성하세요. 원문의 영문 문장을 그대로 인용하거나 복사하지 마세요. "
        "문서번호·규정명·기관명 같은 고유명사만 영문을 유지할 수 있습니다.\n\n"
        "다음 형식을 반드시 지키세요. 각 항목은 원문 근거가 없으면 '원문에서 확인되지 않음'이라고 쓰세요.\n"
        "[문서 목적] 이 문서가 왜 발행되었고 무엇을 다루는지 1~2문장\n"
        "[핵심 내용] 독자가 반드시 알아야 할 내용을 2~4개 bullet로 설명\n"
        "[주요 요구사항 또는 변경사항] 새로 정해지거나 달라진 사항과 대상\n"
        "[적용 범위] 적용되는 규정, 제품군, 경제운영자 또는 기관\n"
        "[Manufacturer obligation] 제조업체의 의무·책임·문서화·기록 요구가 명시되어 있는지와 해당 내용\n"
        "[시행일 및 일정] 시행일, 유예기간, 전환기한 또는 일정\n"
        "[확인 필요 사항] 원문만으로 확정할 수 없거나 공식 첨부파일에서 추가 확인할 사항\n\n"
        f"[문서 제목]\n{title}\n\n[공식 원문]\n{body_text[:20000]}"
    )

    gemini_key = _api_key("GEMINI_API_KEY")
    openai_key = _api_key("OPENAI_API_KEY")
    anthropic_key = _api_key("ANTHROPIC_API_KEY")

    if gemini_key:
        try:
            from google import genai
            _record_ai_request()
            global _LAST_GEMINI_REQUEST
            interval = float(os.environ.get("GEMINI_MIN_INTERVAL_SECONDS", "4.2"))
            elapsed = time.monotonic() - _LAST_GEMINI_REQUEST
            if elapsed < interval:
                time.sleep(interval - elapsed)
            _LAST_GEMINI_REQUEST = time.monotonic()
            client = genai.Client(api_key=gemini_key)
            resp = client.models.generate_content(
                model="gemini-3.1-flash-lite",
                contents=prompt,
            )
            text = (resp.text or "").strip()
            if text:
                _save_cached_summary(title, body_text, text)
                return text
        except Exception as e:
            _note_ai_error(e)
            print(f"[summarizer] Gemini 요약 실패, 다음 후보로 넘어감: {e}")

    if openai_key:
        try:
            from openai import OpenAI
            _record_ai_request()
            client = OpenAI(api_key=openai_key)
            resp = client.chat.completions.create(
                model="gpt-4o",
                temperature=0.2,
                max_tokens=1400,
                messages=[
                    {"role": "system", "content": "공식 규제 원문에 근거해 정확하고 간결하게 답하세요."},
                    {"role": "user", "content": prompt},
                ],
            )
            text = (resp.choices[0].message.content or "").strip()
            if text:
                _save_cached_summary(title, body_text, text)
                return text
        except Exception as e:
            _note_ai_error(e)
            print(f"[summarizer] OpenAI 요약 실패, 다음 후보로 넘어감: {e}")

    if anthropic_key:
        try:
            import anthropic
            _record_ai_request()
            client = anthropic.Anthropic(api_key=anthropic_key)
            resp = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=800,
                messages=[{"role": "user", "content": prompt}],
            )
            return resp.content[0].text.strip()
        except Exception as e:
            _note_ai_error(e)
            print(f"[summarizer] Anthropic 요약 실패, 규칙기반으로 대체: {e}")
            return None

    return None


def summarize(title: str, body_text: str) -> str:
    cached = _cached_summary(title, body_text)
    if cached:
        return cached
    llm_result = _llm_summary(title, body_text)
    if llm_result and len(llm_result) >= 80 and is_korean_text(llm_result) and any(
        marker in llm_result for marker in ("[문서 목적]", "[핵심 내용]", "[적용 범위]")
    ):
        return llm_result
    return _rule_based_summary(title, body_text)
