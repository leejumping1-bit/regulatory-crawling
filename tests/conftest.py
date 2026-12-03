"""Make the repository root importable for the default pytest command."""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 테스트는 외부 번역 API에 의존하지 않는다. 규칙기반 요약은 한국어 대체 문안으로
# 검증하고, 번역 경로는 요청 함수를 바꿔 끼우는 단위 테스트로 확인한다.
os.environ.setdefault("SUMMARY_TRANSLATION_DISABLED", "1")
