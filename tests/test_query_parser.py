from app.query_parser import parse_query


def test_cbse_class10_maths_2024():
    p = parse_query("CBSE Class 10 Mathematics 2024")
    assert p.board == "CBSE"
    assert p.class_level == 10
    assert p.subject == "Mathematics"
    assert p.year == 2024


def test_roman_class12():
    p = parse_query("CBSE Class XII Physics 2023 previous year question paper")
    assert p.class_level == 12 and p.subject == "Physics" and p.year == 2023
    assert p.document_type == "previous_year_question_paper"


def test_sample_paper_doc_type():
    p = parse_query("CBSE Class 10 Science sample paper 2024")
    assert p.document_type == "sample_paper"


def test_icse():
    p = parse_query("ICSE Class 10 Mathematics 2025 specimen paper")
    assert p.board == "CISCE" and p.examination == "ICSE" and p.class_level == 10


def test_jee_neet():
    p = parse_query("JEE Main Physics 2024")
    assert p.board == "NTA" and p.examination_type == "competitive" and p.year == 2024
    p2 = parse_query("NEET Biology 2023")
    assert p2.examination == "NEET"


def test_gseb_question_bank():
    p = parse_query("GSEB Class 12 Accountancy question bank")
    assert p.board == "GSEB" and p.document_type == "question_bank" and p.class_level == 12


def test_medium():
    p = parse_query("CBSE Class 10 Mathematics Hindi medium 2024")
    # first subject hit wins; medium phrase detected
    assert p.medium == "Hindi"
