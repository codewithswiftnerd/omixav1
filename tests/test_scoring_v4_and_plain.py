"""Scoring v4 fixes and the plain-English layer.

v3 marked valid foreign phone numbers as broken Nigerian ones, counted every number without a +country code as a
"critical implausible phone", and charged correct-but-differently-styled cells half a cell. A small, mostly fine
customer file scored 21 (F) and still read F after cleaning. These tests pin the corrections.
"""
import pandas as pd

from cleaning import plain, validation
from cleaning.quality_report import generate_report
from cleaning.summary import build_cleaning_summary


def _phone_df(country):
    return pd.DataFrame({"Name": ["Wanjiru", "Peter", "Ada"], "Phone": ["0712 480 316", "0722-904-519", "0803 412 7789"],
                         "Country": [country, country, "Nigeria"]})


def _phone_cats(df):
    r = generate_report(df)
    led = {c["column"]: c for c in r["score_model"]["columns"]}
    return led["Phone"]["counts"]


def test_a_kenyan_number_next_to_kenya_is_valid():
    counts = _phone_cats(_phone_df("Kenya"))
    assert counts.get("invalid", 0) == 0 and counts.get("needs_decision", 0) == 0


def test_the_row_country_must_actually_accept_the_number():
    # the same Kenyan-shaped numbers next to "Nigeria" are not promoted to valid
    counts = _phone_cats(_phone_df("Nigeria"))
    assert counts.get("invalid", 0) + counts.get("needs_decision", 0) >= 2


def test_a_10_digit_national_number_without_a_country_is_unclear_not_invalid():
    cat, code, _ = validation.classify_phone("0712 480 316", {})
    assert (cat, code) == (validation.UNRESOLVED, "needs_country")
    # an 080 number one digit short is still treated as a broken Nigerian number
    cat, code, _ = validation.classify_phone("0803123456", {})
    assert cat == validation.INVALID


def test_only_filler_looking_phones_are_counted_and_never_critical():
    df = pd.DataFrame({"Phone": ["08034127789", "08062319047", "08012345678", "08059190143", "09026680187"]})
    f = [x for x in generate_report(df)["findings"] if x["issue"] == "suspicious_phone_format"]
    assert f and f[0]["affected_count"] == 1 and f[0]["level"] != "critical"


def test_style_only_cells_cost_a_quarter():
    from cleaning import scoring, model as M
    assert scoring.CAUSES["untidy"][0] == M.STYLE_CREDIT == 0.25


def test_every_finding_has_plain_words_and_the_report_has_a_status():
    df = pd.DataFrame({"Email": ["a@x.com", "bad@", "c@x.com"], "Gender": ["M", "male", "Female"]})
    r = generate_report(df)
    assert r["status"]["label"] in {s[2] for s in plain.STATUSES}
    for f in r["findings"]:
        assert f["plain_title"] and f["plain_text"] and f["who_fixes"] in ("omixa", "you", "source")
        assert "(s)" not in f["plain_text"]


def test_status_bands():
    assert plain.status_for(90)["label"] == "Good to use"
    assert plain.status_for(75)["label"] == "Almost there"
    assert plain.status_for(55)["label"] == "Needs some work"
    assert plain.status_for(10)["label"] == "Needs a lot of work"


def test_cleaning_summary_separates_what_omixa_fixed_from_what_is_left():
    before = generate_report(pd.DataFrame({"Email": ["a@x.com", "bad@"], "Gender": ["M", "male"]}))
    after = generate_report(pd.DataFrame({"Email": ["a@x.com", "bad@"], "Gender": ["Male", "Male"]}))
    s = build_cleaning_summary(2, 2, 2, {"changes": {"gender_standardization_changed": 2}, "details": {}}, before, after)
    p = s["quality_comparison"]["plain"]
    assert any("gender" in x["text"] for x in p["fixed"])
    assert any(x["title"] == "Emails that won't work" for x in p["left"])
    assert p["status_after"]["label"]
