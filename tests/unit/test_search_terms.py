from school_safety_db.states import state_code_for_token
from school_safety_db.web.queries import _search_terms


def test_splits_on_whitespace_and_commas():
    assert [t for t, _ in _search_terms("Silver Lake Elementary, Reno")] == [
        "Silver",
        "Lake",
        "Elementary",
        "Reno",
    ]


def test_resolves_state_name_and_abbreviation():
    assert _search_terms("reno nevada")[-1] == ("nevada", "NV")
    assert _search_terms("reno nv")[-1] == ("nv", "NV")


def test_joins_multi_word_state_names():
    # "new mexico" must resolve as one state term, not two loose words.
    assert ("new mexico", "NM") in _search_terms("albuquerque new mexico")
    assert ("district of columbia", "DC") in _search_terms("district of columbia")


def test_non_state_words_carry_no_code():
    assert _search_terms("elementary") == [("elementary", None)]


def test_empty_query_yields_no_terms():
    assert _search_terms("") == []
    assert _search_terms("   ,  ") == []


def test_state_code_for_token_is_case_insensitive():
    assert state_code_for_token("NEVADA") == "NV"
    assert state_code_for_token("Nv") == "NV"
    assert state_code_for_token("notastate") is None
