# 수동 반영 요약 고정 (summary pin)

## 왜 필요한가

`.github/workflows/scheduled_crawl.yml` 은 매일 00:00 UTC(한국시간 09:00)에
`python crawler.py --since 2026-01` 을 실행한다. 수집기는 2026-01부터 전체를 다시 훑고
`collectors/store.py:upsert_regulations()` 가 `publisher + doc_no` 를 키로 기존 행을
**새 수집 결과로 교체**한다. 그래서 사람이 확인해 넣은 요약·시행일·의무 판정도 다음 날
자동 수집 결과로 덮일 수 있었다(예: 총리령 제2127호).

## 동작 방식

`data/regulations.json` 의 항목에 아래 필드를 넣으면 그 항목은 **고정**된다.

| 필드 | 의미 |
| --- | --- |
| `summary_pinned` | `true` 이면 고정. 재수집 시 고정 필드를 기존 값으로 되돌린다. |
| `summary_pinned_at` | 고정한 시각(UTC, ISO 8601) |
| `summary_pinned_note` | 고정 사유(사람이 읽는 문장) |
| `summary_pinned_source_date` | 고정한 요약이 설명하는 공식 일자. 새 수집 일자가 이보다 뒤면 재검토 표시가 붙는다. |
| `summary_pinned_fields` | (선택) 이 항목에서만 고정할 필드 목록. 없으면 기본 목록 전체. |
| `summary_pinned_review_needed` | (자동) 고정 이후 더 새로운 공식 일자가 확인되었다는 표시. 다시 고정하면 지워진다. |

기본 고정 필드(`collectors/store.py:PINNED_FIELDS`):

```
summary, summary_status, summary_source, summary_provenance,
summary_retained_stale, summary_retained_stale_reason,
effective_date, document_status, manufacturer_obligation,
revision_evidence, gap_analysis, url
```

고정 항목도 **나머지 필드는 자동 수집으로 갱신**된다. 예를 들어 MHRA 문서의
`change_date`·`change_history`·`change_event_count` 는 계속 새로 수집되고,
`summary` 만 사람이 쓴 값으로 유지된다. 공식 일자가 고정 기준일보다 뒤로 움직이면
`summary_pinned_review_needed` 가 붙고 앱 상세 화면에 재검토 안내가 뜬다.

`_retain_failed_collection()`(수집 실패 시 이전 요약 유지)보다 고정이 나중에 적용되므로,
재수집이 성공하든 실패하든 고정 필드는 항상 사람이 넣은 값이 남는다.

## 지금 고정된 항목 (10건)

| No. | 발행처 | 문서번호 | 사유 |
| --- | --- | --- | --- |
| 143 | MFDS | 총리령 제2127호 | 국가법령정보센터 개정문 기반 수동 요약·시행일 |
| 183 | MFDS | 총리령 제2155호 | 개정이유 발췌 수동 요약(원문 재추출 불가) |
| 128 | MFDS | 대통령령 제36445호 | 개정이유 발췌 수동 요약(원문 재추출 불가) |
| 119 | MFDS | 제2026-283호 | 행정예고 요약 수동 재추출 |
| 118 | MFDS | 제2026-282호 | 행정예고 요약 수동 재추출 |
| 94 | MFDS | 제2026-236호 | 행정예고 요약 수동 재추출 |
| 65 | MFDS | 제2026-172호 | 입법예고 요약 수동 재추출 |
| 53 | MFDS | 제2026-167호 | 행정예고 요약 수동 재추출 |
| 51 | MFDS | 제2026-159호 | 행정예고 요약 수동 재추출 |
| 13 | MHRA | `MHRA-088ac07be69f76a1a3661e50` | 'Regulating medical devices in the UK' 본문 요약 수동 정비(구 #262) |

`no` 는 2026-12-03부터 고정 번호다(대장 맨 아래가 1번, 새 문서만 `max+1`). 위 번호는 그 기준이며, 항목을 확실히 찾을 때는 `publisher + doc_no` 를 쓴다.

QMSR(21 CFR Part 820)·PMDA 7건·TGA 1건은 수집기(`scripts/collect_qms_sources.py`)가
같은 규칙으로 다시 만들어 낼 수 있어 고정하지 않았다(고정하면 오히려 정상 갱신을 막는다).

## 새로 고정하기 / 다시 고정하기

```bash
python scripts/pin_manual_summaries.py --dry-run   # 대상 확인
python scripts/pin_manual_summaries.py             # 반영
python scripts/pin_manual_summaries.py --repin     # 요약을 다시 손본 뒤 고정 시각·재검토 표시 갱신
```

목록은 `scripts/pin_manual_summaries.py:PINS` 에 `(publisher, doc_no, 사유)` 로 추가한다.
일회성 수동 수정을 했다면 그 항목을 여기에 넣고 스크립트를 실행한 뒤 커밋한다.

고정을 풀려면 항목에서 `summary_pinned`(`true`)를 지우면 된다. 다음 수집부터 자동 결과가
다시 반영된다.

## 테스트

`tests/test_summary_pin.py`

- 재수집 성공·실패 모두에서 고정 필드가 유지되는지
- 새 공식 일자가 확인될 때 재검토 표시가 붙고, 반복 수집에도 최초 감지 시각이 유지되는지
- 다시 고정하면 재검토 표시가 지워지는지
- 항목별 `summary_pinned_fields` 로 일부 필드만 고정할 수 있는지
- 저장(`save_regulations`)·로드 왕복에서 고정이 유지되는지
- 저장소 데이터의 수동 반영 항목이 고정 상태인지
- 앱 상세 화면에 고정 안내·재검토 경고가 표시되는지
