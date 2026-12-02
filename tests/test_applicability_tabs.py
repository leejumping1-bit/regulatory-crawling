"""태웅메디칼 / 종합 탭 판정 규칙."""
from collectors.applicability import (
    CATEGORY_HORIZONTAL,
    CATEGORY_PRODUCT,
    CATEGORY_REGISTER,
    CATEGORY_TEST_STANDARD,
    VIEW_GENERAL,
    VIEW_TAEWOONG,
    classify,
    is_non_device,
)


def item(title, publisher='MDCG (EU)', **extra):
    value = {'title': title, 'publisher': publisher}
    value.update(extra)
    return value


def test_mfds_pharmacopoeia_is_kept_in_taewoong_as_test_standard():
    result = classify(item('「대한민국약전」 전부개정고시 (제2026-44호, 2026.6.29.)', 'MFDS (Korea)'))
    assert result['view_tab'] == VIEW_TAEWOONG
    assert result['taewoong_relevant'] is True
    assert result['doc_category'] == CATEGORY_TEST_STANDARD


def test_mfds_herbal_pharmacopoeia_is_kept_in_taewoong():
    result = classify(item('「대한민국약전외한약(생약)규격집」 일부개정고시', 'MFDS (Korea)'))
    assert result['view_tab'] == VIEW_TAEWOONG


def test_mhra_regulatory_pages_stay_in_taewoong():
    for title in ('Regulating medical devices in the UK',
                  'Medical devices: conformity assessment and the UKCA mark',
                  'Custom-made medical devices in Great Britain',
                  'Register medical devices to place on the market'):
        result = classify(item(title, 'MHRA (UK)'))
        assert result['view_tab'] == VIEW_TAEWOONG, title
        assert result['doc_category'] == CATEGORY_HORIZONTAL


def test_mhra_exceptional_use_register_is_a_general_reference_list():
    result = classify(item('Medical devices given exceptional use authorisations', 'MHRA (UK)'))
    assert result['view_tab'] == VIEW_GENERAL
    assert result['doc_category'] == CATEGORY_REGISTER


def test_ivdr_only_items_go_to_comprehensive_tab():
    result = classify(item('MDCG 2020-16 rev.5: Guidance on Classification Rules for in vitro Diagnostic Medical Devices', 'MDCG (EU)'))
    assert result['view_tab'] == VIEW_GENERAL
    assert result['doc_category'] == CATEGORY_HORIZONTAL


def test_fda_individual_classification_follows_the_product_keywords():
    endoscopic = classify(item('Medical Devices; Gastroenterology-Urology Devices; Classification of the Endoscopic Traction Device', 'FDA (US)'))
    assert endoscopic['view_tab'] == VIEW_TAEWOONG
    assert endoscopic['doc_category'] == CATEGORY_PRODUCT

    stent = classify(item('Medical Devices; Cardiovascular Devices; Classification of the Implanted Stent', 'FDA (US)'))
    assert stent['view_tab'] == VIEW_TAEWOONG

    radiology = classify(item('Medical Devices; Radiology Devices; Classification of the Vaginal Hydrogel Packing System', 'FDA (US)'))
    assert radiology['view_tab'] == VIEW_GENERAL
    assert radiology['doc_category'] == CATEGORY_PRODUCT


def test_horizontal_qms_documents_are_taewoong_relevant():
    for title, publisher in (
        ('21 CFR Part 820 (Quality Management System Regulation)', 'FDA (US)'),
        ('Medical devices: post-market surveillance', 'MHRA (UK)'),
        ('Audit Approach – MDSAP AU P0002.011', 'MDSAP'),
        ('Medical Devices Regulations (SOR/98-282)', 'Health Canada'),
        ('RDC 751/2022 — Medical Devices (English reference)', 'ANVISA (Brazil)'),
    ):
        result = classify(item(title, publisher))
        assert result['view_tab'] == VIEW_TAEWOONG, title
        assert result['doc_category'] == CATEGORY_HORIZONTAL


def test_non_device_documents_are_never_taewoong_relevant():
    assert is_non_device(item('Color Additive Petition From the International Association of Color Manufacturers'))
    assert is_non_device(item('Drug Establishment Registration and Drug Listing Requirements'))
    assert is_non_device(item('「범부처첨단의료기기연구개발사업운영관리규정」 훈령 제정', 'MFDS (Korea)'))
    result = classify(item('Listing of Color Additives Exempt From Certification; Spirulina Extract', 'FDA (US)'))
    assert result['view_tab'] == VIEW_GENERAL


def test_small_product_words_in_a_guidance_body_do_not_override_the_title():
    # 본문(요약)에 'implantable'이 나와도 수평 지침은 수평 지침으로 남는다.
    result = classify(item('Regulating medical devices in the UK', 'MHRA (UK)',
                           summary='This guidance covers active implantable medical devices and in vitro diagnostic devices.'))
    assert result['doc_category'] == CATEGORY_HORIZONTAL


def test_horizontal_classification_guidance_is_not_an_individual_product():
    result = classify(item('MDCG 2021-24 rev.1: Guidance on classification of medical devices', 'MDCG (EU)'))
    assert result['view_tab'] == VIEW_TAEWOONG
    assert result['doc_category'] == CATEGORY_HORIZONTAL
