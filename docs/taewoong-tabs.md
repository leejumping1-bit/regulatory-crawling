# 태웅메디칼 / 종합 탭 구성과 자동 분류

관리자 앱(`app.py`)은 두 개의 최상위 탭으로 나뉜다. 각 탭 안에는 기존 세 패널
(월별 요약 보고서 · 검토대장 · 요약/개정이력)이 그대로 유지되고, 조회 월·발행처 필터와
엑셀 다운로드도 기존과 동일하게 동작한다.

| 탭 | 보관 대상 |
| --- | --- |
| **태웅메디칼** | 이식형 스텐트(소화기·비뇨기 금속 스텐트), 내시경 고주파 치료기, 내시경 부속기기 관련 제품 규제와 MDSAP(FDA·Health Canada·TGA·PMDA·ANVISA), EU MDR, 한국 MFDS(약전·규격집 포함), UK MHRA의 수평 규격·QMS·시험·표준 자료 |
| **종합 (체외진단의료기기 포함)** | **전체 대장** — 태웅메디칼 항목까지 포함한 모든 수집 자료(213건). 체외진단(IVDR) 전용 자료, 태웅 제품 키워드와 무관한 FDA 개별 품목 분류·면제, 예외사용 승인 대장·승인기관 목록 같은 참고 목록도 함께 보관 |

## 판정 규칙

`collectors/applicability.py`가 제목(필요 시 발행처)을 근거로 다음을 결정한다.

* `view_tab`: `taewoong` 또는 `general`
* `doc_category`: `수평규격/QMS`, `개별품목`, `시험·표준`, `대장/참고`
* `taewoong_relevant`: 위 탭 판정의 불리언 사본

판정 순서(앞이 우선):

1. 비의료기기 문서(색소첨가물·의약품 시설등록·R&D 사업규정 등) → 종합
2. 대장·목록 문서(예외사용 승인, 승인기관 목록, 대시보드, EMDN, COMBINE 등) → 종합 `대장/참고`
3. 체외진단(IVDR) 전용 → 종합
4. 개별 품목 분류·재분류·면제 → 제품 키워드가 있으면 태웅메디칼, 없으면 종합
5. 약전·규격집 → 태웅메디칼 `시험·표준`
6. 제품 키워드(스텐트·카테터·내시경·RF·이식형·멸균·생체적합·인체공학·부속기기 등) → 태웅메디칼
7. 홍보·행사성 공지 → 종합 `대장/참고`
8. 적용 규제기관이 발행한 그 밖의 규제 문서 → 태웅메디칼 `수평규격/QMS`

제품 판정은 **제목만** 본다. 요약·본문까지 보면 “active implantable medical devices” 같은
문장 하나로 모든 지침이 제품 항목으로 잘못 분류되기 때문이다.

## 적용 지점

* 저장: `collectors/store.py:save_regulations()`가 저장 직전에 모든 항목을 다시 태깅한다.
  따라서 어떤 수집기든 `upsert_regulations()`를 거치면 자동으로 분류된다.
* 앱: `app_logic.view_tab_of()`가 저장된 값이 없는 예전 항목까지 즉시 분류해 두 탭에 나눈다.

## 일회성 데이터 정리

`scripts/refresh_taewoong_upgrade.py`가 2026-12 개편 시점의 데이터를 정리했다.

* MHRA: GOV.UK 문서 URL 단위 1행 병합(`change_history`에 변경 이력 보존), 홍보성 뉴스와
  링크·이메일·이미지·서식·목차·페이지 순서만 바꾼 웹편집 이력 제거
* FDA: 색소첨가물·의약품 시설등록 오탐 8건 제거
* MFDS: R&D 훈령 제거, 같은 문서 중복행 정리, 행정예고 요약을 “1. 개정이유 ~ 3. 의견제출”로 재추출
* MHRA ‘Regulating medical devices in the UK’의 자리표시자 요약을 실제 페이지 본문 요약으로 교체

`scripts/collect_qms_sources.py`는 누락된 핵심 소스(FDA QMSR 21 CFR Part 820, PMDA 영문 QMS 문서,
TGA ARGMD)를 다시 수집해 대장에 넣는다.

## 번호 표시

* `종합` 탭은 전체 대장이므로 `data/regulations.json`의 정본 `no` 순서대로 `No. 1~213`이 연속으로 표시된다. 상세 선택·엑셀 내보내기도 같은 `no`를 쓴다.
* `태웅메디칼` 탭은 그중 적용 항목만 보여 주므로 `No.`에 빈 구간이 생긴다(정본 번호를 그대로 유지). 화면 캡션으로 이 사실을 안내한다.
* `app_logic.filter_by_tab(data, "general")`은 전체를, `"taewoong"`은 태웅 항목만 반환하며 둘 다 `no` 오름차순으로 정렬한다. `tab_counts()`의 `general` 값은 전체 건수다.

## 화면 테마

`.streamlit/config.toml`의 밝은 테마(흰 배경 `#FFFFFF`, 보조 배경 `#F4F8FB`, 본문 `#111827`, 기본색 `#183686`)와 `app.py`·`employee_app.py`의 공통 `<style>` 블록을 쓴다. 색은 태웅메디칼 공식 사이트·로고에서 확인한 네이비 `#183686`, 스카이블루 `#299AD7`, 라임그린 `#C7D701`을 바탕으로 했고, 본문 글꼴은 Pretendard(jsdelivr CDN) → Noto Sans KR → Apple SD Gothic Neo → Malgun Gothic 순이다. 두 앱의 `<style>` 블록은 동일하게 유지한다(`tests/test_taewoong_theme.py`가 검사).
