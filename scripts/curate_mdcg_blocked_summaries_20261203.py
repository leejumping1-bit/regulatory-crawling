"""PDF·XLSX 원문을 확보하지 못해 요약이 비어 있던 MDCG 항목 보완(2026-12-03).

- 첨부가 XLSX(MDCG 2026-2/3)인 항목: 표 내용을 확인해 한국어 요약 작성
- 첨부 PDF/섹션 표를 확인한 항목(#100, #121, #146, #148, #180, #90, #73): 한국어 요약 작성
자동 재수집이 더 나은 요약을 만들 수 있는 항목은 고정하지 않는다. 다만 수집기가
첨부를 찾지 못하는 항목(#60, #61, #73, #121)은 고정해 오류 문구로 되돌아가지 않게 한다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collectors.store import load_regulations, pin_summary, save_regulations

NOTE = "추출 불가로 비어 있던 원문을 확인해 한국어 요약으로 보완(2026-12-03)"

ITEMS = {
    60: {
        "status": "source_extracted",
        "pin": True,
        "summary": (
            "[핵심 내용] EMDN 2025년 연간 개정의 변경 이력(MDCG 2026-2, 2026년 4월)입니다. "
            "v.2025에서 v.2026으로 넘어가며 신규 코드 삽입 74건, 용어 수정 48건, 삭제 12건 등이 있었고, "
            "범주·코드·v.2026 용어·변경 유형·v.2025 용어를 표로 정리했습니다. "
            "EMDN 릴리스 명명이 연속 번호(v.3) 대신 발행 연도(v.2026) 기준으로 바뀌었습니다.\n"
            "[확인 필요] 자사 제품에 사용하는 EMDN 코드의 삽입·수정·삭제 여부를 코드 단위로 확인해야 합니다."
        ),
    },
    61: {
        "status": "source_extracted",
        "pin": True,
        "summary": (
            "[핵심 내용] EMDN 2026 버전(v.2026)의 전체 코드 이력표(MDCG 2026-3, 2026년 4월)입니다. "
            "코드별 계층, 활성/비활성 상태, v.2026 코드·용어, v.2025·v.2024 용어, 도입 릴리스와 마지막 갱신 릴리스, "
            "릴리스별 변경 유형을 함께 제공합니다. 현재 릴리스는 v.2026이고 이전 릴리스는 v.2024·v.2025입니다.\n"
            "[확인 필요] 제품에 사용하는 코드의 용어 변경·비활성화 여부는 표에서 코드 단위로 확인해야 합니다."
        ),
    },
    73: {
        "status": "web_extracted",
        "pin": True,
        "summary": (
            "[핵심 내용] EMDN(European Medical Device Nomenclature) 관련 문서가 2026년 4월 갱신되었습니다. "
            "MDCG 2026-3(2026 EMDN 버전 이력), MDCG 2026-2(2025-2026 연간 개정 변경 이력), "
            "MDCG 2026-1(2025년 EMDN 제출 및 연간 개정 결과 요약)이 모두 2026년 4월 공개되었습니다.\n"
            "[확인 필요] EMDN은 EUDAMED 등록에 쓰는 명명법이므로, 자사 제품 코드에 영향이 있는지 각 문서에서 확인해야 합니다."
        ),
    },
    100: {
        "status": "pdf_extracted",
        "pin": False,
        "summary": (
            "[핵심 내용] EUDAMED에서 SS(C)P(의료기기 안전성·임상성능 요약, IVD 안전성·성능 요약) 관리 방식을 정한 "
            "MDCG 2026-4 rev.1 포지션 페이퍼(2026년 10월)입니다. 현재는 인증서 정보 등록 시 통지기관이 SS(C)P를 업로드하지만, "
            "MDCG 2019-9 rev.1 개정으로 제조업체가 master 버전과 번역본을 EUDAMED에 업로드하는 방식으로 바뀝니다. "
            "제조업체는 통지기관이 인증 과정에서 검증한 SS(C)P를 업로드해야 하고, 통지기관은 인증서 등록·연결 시 "
            "검증된 SS(C)P에 해당하는 Basic UDI-DI를 표시합니다. EUDAMED 의무 사용 이후 전환 기간을 두고 적용됩니다.\n"
            "[제조업체 의무] 개정 지침 시행 후 SSCP(및 IVD SSP) 업로드 주체가 제조업체로 바뀌므로, "
            "통지기관이 검증한 버전과 번역본을 EUDAMED에 업로드할 책임이 제조업체에 있습니다.\n"
            "[확인 필요] 전환 기간과 EUDAMED 기능 제공 시점은 후속 공지에서 확인해야 합니다."
        ),
    },
    121: {
        "status": "pdf_extracted",
        "pin": True,
        "summary": (
            "[핵심 내용] EN ISO 15223-1:2021 개정(Amendment 1:2025)에 따라 승인된 대리인 표시가 'EC REP'에서 'EU REP'로 "
            "바뀌는 내용을 설명하는 MDCG 2021-5 rev.1 부록(2026년 6월)입니다. 개정 표준은 2026년 6월 17일 EU 관보에 "
            "게재되었고, 2031년 6월 17일까지 5년간 두 심볼을 모두 사용할 수 있습니다.\n"
            "[주요 내용]\n"
            "  - 새 표준은 국가·관할 구역별 대리인을 위한 일반 심볼 'XX REP'를 도입했고, EU 대리인은 'XX'를 'EU'로 표기합니다.\n"
            "  - 심볼 변경은 용어상 변경으로 기기의 안전성·성능, 대리인의 역할·책임·법적 의무에는 영향이 없으며, "
            "라벨 변경에 통지기관의 사전 승인이 필요하지 않습니다.\n"
            "  - 전환 기간에는 포장 단계별로 'EC REP'과 'EU REP' 중 하나 또는 둘 다 사용할 수 있습니다.\n"
            "[확인 필요] 2031년 6월 17일 이후에는 개정 표준만 적용되므로 라벨·포장 변경 일정을 계획해야 합니다."
        ),
    },
    146: {
        "status": "pdf_extracted",
        "pin": False,
        "summary": (
            "[핵심 내용] 2026년 6월 30일 기준, 통지기관 지정 절차의 단계별 CAB/NB 현황 개요입니다. "
            "MDR 신청 67건(영국·스위스 및 철회 포함), IVDR 신청 25건이 접수되었고, 예비평가보고서(PAR)는 "
            "MDR 65건·IVDR 22건이 접수되었습니다. 최종 단계에서는 JAT CAPA 계획 검토·DA 최종보고서·JAT 최종의견·"
            "MDCG 권고·NANDO 지정이 모두 MDR 52건, IVDR 19건으로 집계되었습니다."
        ),
    },
    148: {
        "status": "pdf_extracted",
        "pin": False,
        "summary": (
            "[핵심 내용] MDR·IVDR 관련 서비스에 대해 통지기관이 공개한 표준 수수료 목록 링크 모음(2026년 7월 13일 갱신)입니다. "
            "Table 1(MDR)과 Table 2(IVDR)로 통지기관 번호·기관명·국가·수수료 안내 링크를 제공합니다.\n"
            "[확인 필요] 실제 적용 수수료는 각 통지기관의 최신 가격표에서 확인해야 합니다."
        ),
    },
    180: {
        "status": "pdf_extracted",
        "pin": False,
        "summary": (
            "[핵심 내용] 의약품 임상시험과 의료기기 임상시험이 결합된 복합 연구의 안전성 보고에 관한 "
            "COMBINE 프로젝트 2 스폰서 가이드(2026년 9월, CTAG·MDCG 승인, V01.01)입니다. 적용 범위와 로드맵, "
            "관련 법령·EU 가이던스, 시험계획서·IB·CIP·CPSP에 담을 안전성 보고 요건, 복합 연구에서의 중대성 정의, "
            "시험책임자의 중대성·인과관계 평가와 보고 기한을 다룹니다.\n"
            "[확인 필요] 연구 유형별 적용 조항과 보고 기한은 가이드 본문에서 확인해야 합니다."
        ),
    },
    90: {
        "status": "pdf_extracted",
        "pin": False,
        "summary": (
            "[핵심 내용] EU 시장 의료기기 공급 모니터링을 위한 제20차 통지기관 설문 결과"
            "(데이터 기준일 2026년 2월 28일, 2026년 7월 2일 발표)입니다. MDR/IVDR로 지정된 53개 통지기관이 모두 "
            "참여했으며(응답률 100%), 의료기기와 체외진단기기 각각의 인증·신청 현황을 정리했습니다.\n"
            "[확인 필요] 세부 수치는 발표 자료와 대시보드에서 확인해야 하며, 대시보드가 최신 정보를 반영합니다."
        ),
    },
}


def main():
    items = load_regulations()
    by_no = {item.get("no"): item for item in items}
    for no, payload in ITEMS.items():
        item = by_no.get(no)
        if item is None:
            print(f"[skip] No.{no} 없음")
            continue
        item["summary"] = payload["summary"]
        item["summary_status"] = payload["status"]
        if not isinstance(item.get("summary_source"), dict):
            item["summary_source"] = {"type": "official_document_excerpt", "url": item.get("url")}
        if payload["pin"]:
            pin_summary(item, note=NOTE, fields=("summary", "summary_status"))
        print(f"[ok] No.{no} {item.get('title', '')[:60]}")
    save_regulations(items)
    print("[done]")


if __name__ == "__main__":
    main()
