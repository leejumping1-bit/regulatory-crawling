"""★(Manufacturer obligation) 판정 규칙 테스트.

심사 대응 목적: ① 의무 주체(제조업체)와 ② 실제 요구 문장이 같은 문장 안에
근거로 확인된 경우에만 ★를 표시한다. 메타데이터·명사 나열·부정문은 제외한다.
"""
import json
import os

import pytest

from collectors.summarizer import guess_manufacturer_obligation

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAPSHOT_DIR = os.path.join(BASE_DIR, "data", "snapshots")


# --- 오탐 방지: 메타데이터/명사 나열 -----------------------------------------

def test_multi_line_manufacturer_metadata_is_not_an_obligation():
    """HTA 선정 공고의 머리말(제조사명·도시에 번호·문서 종류)은 요구 문장이 아니다."""
    body = (
        "PRIMA Products\n"
        "manufacturer: La Science; \n"
        "CECP dossier No: EMA/EX/0000340980; \n"
        "EU technical documentation\n"
        "The Commission selected the device for joint clinical assessment."
    )
    assert guess_manufacturer_obligation(
        "HTA Regulation - Commission selects third medical device", body
    ) is False


def test_manufacturer_with_documentation_nouns_only_is_not_an_obligation():
    assert guess_manufacturer_obligation(
        "EU technical documentation",
        "The technical documentation of the manufacturer is described in this note.",
    ) is False
    assert guess_manufacturer_obligation(
        "Guidance for manufacturers",
        "This page lists guidance, documentation and records for manufacturers.",
    ) is False
    assert guess_manufacturer_obligation(
        "Guidance on post-market surveillance requirements for manufacturers",
        "Guidance on the post-market surveillance requirements for manufacturers",
    ) is False


def test_manufacturer_title_mention_alone_is_not_an_obligation():
    assert guess_manufacturer_obligation(
        "UDI assignment between manufacturers and distributors",
        "This position paper explains UDI assignment between manufacturers and distributors.",
    ) is False


def test_obligation_in_another_sentence_is_not_attributed_to_manufacturer():
    body = (
        "manufacturer: La Science\n"
        "Notified bodies shall verify the technical documentation.\n"
        "The Commission shall publish the list."
    )
    assert guess_manufacturer_obligation("HTA selection", body) is False


def test_semicolon_and_newline_do_not_extend_a_sentence():
    assert guess_manufacturer_obligation(
        "Notice", "manufacturer; \nEU technical documentation; \nrecords"
    ) is False


def test_duty_of_another_subject_is_not_a_manufacturer_obligation():
    """제조업체가 수식어로만 등장하고 의무 주체는 다른 명사인 문장."""
    body = (
        "Where a harmonised standard provides a description of the meaning of symbols "
        "to be used in the information supplied by the manufacturer that description "
        "shall be made publicly available."
    )
    assert guess_manufacturer_obligation("New publications of harmonised standards", body) is False


# --- 정탐: 명시적 요구 문장 ---------------------------------------------------

@pytest.mark.parametrize(
    "body",
    [
        "Manufacturers shall assign and maintain unique UDIs for their devices.",
        "The manufacturer must document the UDI assignment in the technical documentation.",
        "Manufacturers should check all classification rules before placing a device on the market.",
        "A manufacturer is required to keep objective evidence that the device meets the requirements.",
        "The manufacturer has to notify the competent authority of the incident.",
        "Manufacturers need to register the device in EUDAMED.",
        "The manufacturer is responsible for the conformity assessment.",
        "It is the responsibility of the manufacturer to ensure the uploaded SSCP is validated.",
        "Manufacturers shall comply with the obligations relating to the UDI system.",
        "A manufacturer shall ensure that the medical device meets the applicable requirements.",
    ],
)
def test_explicit_english_obligations_are_detected(body):
    assert guess_manufacturer_obligation("Manufacturer obligations", body) is True


@pytest.mark.parametrize(
    "body",
    [
        "제조업체가 기록을 보관해야 한다.",
        "제조업체는 기술문서를 작성할 의무가 있다.",
        "제조업자는 품질매뉴얼을 작성하고 보관하여야 한다.",
        "제조업체는 변경 사항을 10일 이내에 보고해야 한다.",
        "제조업체는 해당 기기의 등급을 문서화할 책임이 있다.",
        "제조자의 책임이다.",
        "제조업체는 제품 출하 전에 시험성적서를 작성하여야 함.",
        "제조업체는 규정을 준수해야 한다.",
    ],
)
def test_explicit_korean_obligations_are_detected(body):
    assert guess_manufacturer_obligation("제조업체 의무", body) is True


def test_heading_and_requirement_sentence_are_detected():
    body = (
        "Manufacturer’s Obligations\n"
        "[조항 9] 9 (1)\n"
        "[조항 9] A manufacturer shall ensure that the medical device meets the applicable "
        "requirements of sections 10 to 20."
    )
    assert guess_manufacturer_obligation("Medical Devices Regulations", body) is True


def test_line_wrapped_korean_requirement_is_detected():
    """PDF 추출본처럼 한 문장이 여러 줄로 끊긴 경우에도 요구 문장으로 인식한다."""
    body = (
        "③제4조제2항에따라정기심사를받아야하는의료기기제조업자및\n"
        "수입업자는적합인정서에기재된유효기간이만료되는날로부터3개\n"
        "월전까지별지제1호서식의신청서를첨부하여품질관리심사기관의\n"
        "장에게정기심사를신청하여야 한다."
    )
    assert guess_manufacturer_obligation("의료기기 제조 및 품질관리 기준", body) is True


# --- 부정문 ------------------------------------------------------------------

@pytest.mark.parametrize(
    "body",
    [
        "제조업체 의무가 없다.",
        "본 문서는 제조업체 의무를 규정하지 않는다. 제조업체 의무는 확인되지 않는다.",
        "There is no obligation on manufacturers to register the device again.",
        "Manufacturers are not required to submit a new application.",
        "This decision does not impose obligations on manufacturers.",
        "Manufacturers are not obliged to keep the record.",
        "The manufacturer has no duty to notify the authority in this case.",
        "이 조항은 제조업체에 해당하지 않는다.",
    ],
)
def test_negated_obligations_are_not_flagged(body):
    assert guess_manufacturer_obligation("Manufacturer obligation", body) is False


# --- 데이터 정합성 -----------------------------------------------------------

def _snapshot_for(item):
    doc_no = item.get("doc_no") or ""
    publisher = item.get("publisher") or ""
    candidates = {publisher, publisher.split(" ")[0], doc_no}
    for agency in candidates:
        if not agency:
            continue
        name = "".join(c if c.isalnum() else "_" for c in f"{agency}_{doc_no}")[:120]
        path = os.path.join(SNAPSHOT_DIR, f"{name}.txt")
        if os.path.exists(path):
            return path
    return None


def test_every_star_item_has_a_requirement_sentence_in_its_snapshot():
    """regulations.json의 ★ 항목은 근거 원문(스냅샷) 문장으로 확인되어야 한다."""
    with open(os.path.join(BASE_DIR, "data", "regulations.json"), encoding="utf-8") as f:
        items = json.load(f)

    checked = 0
    for item in items:
        if item.get("manufacturer_obligation") != "★":
            continue
        path = _snapshot_for(item)
        if not path:
            continue
        checked += 1
        with open(path, encoding="utf-8") as f:
            body = f.read()
        assert guess_manufacturer_obligation(item.get("title") or "", body) is True, (
            f"★ 근거 문장이 원문에서 확인되지 않음: #{item['no']} {item.get('title')}"
        )
    assert checked >= 10
