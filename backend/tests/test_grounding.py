from app.ai.analyst import grounding_check

RESULT = {"columns": ["region", "net_sales", "share"], "rows": [["Europe", 1234567.89, 0.3612], ["Asia", 456000.0, 0.1]],
          "row_count": 2}


def test_numbers_present_in_result_are_grounded():
    g = grounding_check(["Europe led with $1,234,568 (36.1% share), Asia had $456k."], RESULT)
    assert g["grounded"], g
    assert g["numbers_checked"] >= 3


def test_invented_numbers_are_flagged():
    g = grounding_check(["Europe grew 48% to $2,000,000."], RESULT)
    assert not g["grounded"]
    assert set(g["ungrounded_numbers"]) >= {"48%", "$2,000,000"}


def test_small_integers_and_millions_scaling():
    g = grounding_check(["The top 2 regions: Europe at $1.2M."], RESULT)
    assert g["grounded"], g
