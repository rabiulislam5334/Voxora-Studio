"""VXP-10.13: deterministic script-content extraction for code-drawn scenes.

Every label and value must come from the narration line itself. These tests pin
what is extracted, what is deliberately NOT extracted (pronouns, name suffixes,
non-Latin text, unrelated units) and the regressions found while building it.
"""
from __future__ import annotations

import pytest

from app.universal.script_scene_content import (
    COMPARE, JOURNEY, LAYOUTS, MAX_ITEMS, STATS, STEPS, TERMS, TIMELINE,
    extract_scene_content as extract,
)


def shape(text, intent=None, subject=None):
    content = extract(text, intent=intent, subject=subject)
    return None if content is None else (content.layout, [i.text for i in content.items],
                                         [i.label for i in content.items])


# ---------------------------------------------------------------- timeline
def test_two_years_make_a_chronological_timeline_with_context_from_the_line():
    layout, years, labels = shape(
        "In 1989 Voyager 2 flew past, and in 1846 Neptune was found.", "illustrative")
    assert layout == TIMELINE
    assert years == ["1846", "1989"]  # chronological regardless of narration order
    assert labels == ["Neptune was found", "Voyager 2 flew past"]


def test_timeline_intent_with_three_years_keeps_all_and_trims_trailing_function_words():
    layout, years, labels = shape(
        "In 1846 Neptune was found, and in 1989 Voyager 2 flew past it in 2011 we saw more.",
        "timeline")
    assert layout == TIMELINE and years == ["1846", "1989", "2011"]
    assert labels[0] == "Neptune was found"


def test_single_year_is_a_stat_not_a_one_point_timeline_and_never_counts_up():
    content = extract("Voyager 2 flew past in 1989.", intent="illustrative")
    assert content.layout == STATS
    item = content.items[0]
    assert item.text == "1989" and item.animate is False and item.label == "Voyager 2 flew past"


def test_decades_are_years_and_four_digit_quantities_with_units_are_not():
    assert shape("The 1990s and the 2000s changed everything.", "timeline")[0] == TIMELINE
    layout, texts, labels = shape("The ship carried 1500 people.", "illustrative")
    assert (layout, texts, labels) == (STATS, ["1,500"], ["people"])  # not the year 1500
    assert shape("It cost about 1850 dollars.", "illustrative")[1] == ["1,850"]


# ------------------------------------------------------------------- stats
@pytest.mark.parametrize(("text", "expected"), [
    ("Its orbit takes one hundred sixty five years.", ("165", "years")),
    ("It lasted twenty-five years.", ("25", "years")),
    ("A hundred and twenty five days.", ("125", "days")),
    ("The planet has 14 known moons.", ("14", "known moons")),
    ("It rose 3.5 million in the 1990s.", ("3.5 million", "rose")),
    ("Revenue was $2 billion in the first quarter.", ("$2 billion", "Revenue")),
])
def test_numbers_digits_words_scales_and_currency_are_extracted_with_their_unit(text, expected):
    content = extract(text, intent="illustrative")
    assert content.layout == STATS
    assert (content.items[0].text, content.items[0].label) == expected


def test_rate_units_keep_their_full_phrase_never_a_truncated_unit_regression():
    # Found in the 720p end-to-end render: "1,200 miles per hour" was shown as "1,200 miles".
    content = extract("Winds there reach 1,200 miles per hour, about 9 times faster than Earth.",
                      intent="illustrative")
    assert [(i.text, i.label) for i in content.items] == [
        ("1,200", "miles per hour"), ("9", "times faster")]
    assert extract("It ran 60 miles per hour.", intent="illustrative").items[0].label == "miles per hour"


def test_different_rate_units_are_never_compared_as_if_equal():
    mixed = extract("It ran 60 miles per hour and 30 kilometers per hour.", intent="diagram")
    assert mixed.layout == STATS
    same = extract("One ran 60 miles per hour and the other 30 miles per hour.", intent="diagram")
    assert same.layout == COMPARE


def test_percent_sign_and_percent_word_both_keep_the_percent():
    one = extract("It grew 40 percent last year.", intent="illustrative").items[0]
    two = extract("It grew 40% last year.", intent="illustrative").items[0]
    assert one.text == two.text == "40%"
    assert one.suffix == "%" and one.number == 40.0 and one.animate is True


def test_currency_and_percent_symbols_survive_punctuation_stripping_regression():
    assert extract("It cost $5.", intent="illustrative").items[0].text == "$5"
    assert extract("Up 12%, it said.", intent="illustrative").items[0].text == "12%"


def test_up_to_three_stats_are_kept_in_narration_order():
    content = extract("It has 2 moons, 3 rings and 4 crews.", intent="illustrative")
    assert content.layout == STATS
    assert [i.text for i in content.items] == ["2", "3", "4"]
    assert len(content.items) <= MAX_ITEMS[STATS]


@pytest.mark.parametrize("text", [
    "One of the planets is blue.", "Wait one second, please.", "No one knew.",
    "Why does it look so blue?", "Imagine standing on its cloud tops.", "",
])
def test_pronoun_one_and_unstructured_lines_extract_nothing(text):
    assert extract(text, intent="illustrative") is None


def test_name_suffix_digits_are_not_quantities_but_determiner_digits_are():
    assert shape("Voyager 2 flew by.", "illustrative") is None          # name, not "2"
    assert shape("The 2 planets and 3 moons.", "illustrative")[1] == ["2", "3"]  # regression


# ----------------------------------------------------------------- compare
def test_same_unit_quantities_become_a_proportional_comparison_named_by_the_line():
    content = extract("Triton is 2,700 kilometers wide and Pluto is 2,376 kilometers wide.",
                      intent="diagram")
    assert content.layout == COMPARE
    assert [i.label for i in content.items] == ["Triton", "Pluto"]
    assert [i.value for i in content.items] == [2700.0, 2376.0]
    assert [i.unit for i in content.items] == ["kilometers wide", "kilometers wide"]


def test_percent_comparison_uses_leading_words_as_names():
    content = extract("Sales grew 40 percent while costs rose 15 percent.", intent="diagram")
    assert content.layout == COMPARE
    assert [i.label for i in content.items] == ["Sales grew", "costs rose"]


def test_percent_values_with_symbol_compare_too_regression():
    content = extract("It grew 12% in 2020 and 8% in 2021.", intent="evidence")
    assert content.layout == COMPARE and [i.text for i in content.items] == ["12%", "8%"]


def test_comparison_refuses_misleading_scale_ratio_and_mixed_units():
    # 500x apart cannot be drawn honestly to scale -> plain stats instead.
    assert extract("It is 10 kilometers and 5000 kilometers.", intent="diagram").layout == STATS
    # different units are not comparable -> plain stats instead.
    assert extract("It is 10 kilometers and 5 degrees.", intent="diagram").layout == STATS
    assert extract("Costs fell 5 percent while sales rose 500 percent.", intent="diagram").layout == STATS


def test_equal_values_do_not_form_a_comparison():
    assert extract("Both are 40 percent and 40 percent.", intent="diagram").layout == STATS


# ------------------------------------------------------------------- steps
def test_ordinal_markers_become_numbered_steps_with_trailing_conjunctions_trimmed():
    content = extract(
        "First, scientists measure the orbit, then they compute the pull, and finally they predict the position.",
        intent="diagram")
    assert content.layout == STEPS
    assert [i.label for i in content.items] == [
        "scientists measure the orbit", "compute the pull", "predict the position"]
    # The marker word is the token whose measured start triggers each step.
    assert [i.token for i in content.items] == ["First,", "then", "finally"]


def test_explicit_step_numbers_are_steps_not_a_lone_stat_regression():
    content = extract("Step 1 gather data, step 2 clean data.", intent="illustrative")
    assert content.layout == STEPS
    assert [i.label for i in content.items] == ["gather data", "clean data"]


def test_an_explicit_sequence_beats_a_lone_quantity_inside_it():
    content = extract("First we plant 3 seeds, then we water the soil.", intent="illustrative")
    assert content.layout == STEPS
    assert [i.label for i in content.items] == ["plant 3 seeds", "water the soil"]


def test_a_single_marker_or_a_mid_clause_marker_is_not_a_sequence():
    assert extract("We went home then slept.", intent="illustrative") is None
    assert extract("Wait one second, then go.", intent="illustrative") is None


# ------------------------------------------------------- terms / journey
def test_named_terms_form_a_concept_diagram_only_for_diagram_or_evidence_intents():
    text = "Neptune and Triton orbit the Sun."
    assert shape(text, "diagram") == (TERMS, ["", "", ""], ["Neptune", "Triton", "Sun"])
    assert shape(text, "evidence")[0] == TERMS
    assert extract(text, intent="illustrative") is None       # atmospheric shots stay atmospheric
    assert extract(text, intent="environment") is None


def test_director_subject_is_the_hub_of_the_concept_diagram():
    # A subject that is not spoken in the line is never invented into the diagram.
    spoken = extract("Triton circles the Sun with Earth.", intent="diagram", subject="Neptune")
    assert [i.label for i in spoken.items] == ["Sun", "Earth"]
    content = extract("Neptune and Triton circle the Sun.", intent="diagram", subject="Neptune")
    assert content.layout == TERMS and content.items[0].label == "Neptune"
    assert [i.label.casefold() for i in content.items].count("neptune") == 1


def test_director_subject_that_is_not_capitalised_still_becomes_the_hub_when_spoken():
    content = extract("Why the Sun heats the ocean and Triton.", intent="diagram", subject="ocean")
    assert content.layout == TERMS
    assert [i.label for i in content.items] == ["ocean", "Sun", "Triton"]


def test_map_intent_requires_an_explicit_travel_relation_before_drawing_a_journey_chain():
    # A bare list of places does not establish direction or a real route.
    assert extract("Mars, Earth, Venus.", intent="map") is None
    layout, _t, labels = shape("Voyager 2 travelled from Earth to Jupiter, then Saturn, then Neptune.", "map")
    assert layout == JOURNEY and labels == ["Voyager 2", "Earth", "Jupiter", "Saturn", "Neptune"]


@pytest.mark.parametrize("text", [
    "The mission mentioned Mars, Earth, and Venus.",
    "Neptune, Triton, and the Sun appear in the diagram.",
])
def test_map_intent_does_not_turn_unrelated_name_mentions_into_routes(text):
    assert extract(text, intent="map") is None


def test_sentence_initial_common_words_are_not_mistaken_for_names():
    assert extract("Imagine standing there. Today we look at Neptune.", intent="diagram") is None
    assert extract("Why Triton matters.", intent="diagram") is None


def test_single_named_term_is_not_enough_for_a_diagram():
    assert extract("The probe reached Neptune.", intent="diagram") is None


# --------------------------------------------------------- intent gating
def test_intent_orders_layout_preference():
    text = "In 1846 and 1989 it grew 40 percent."
    assert shape(text, "timeline")[:2] == (TIMELINE, ["1846", "1989"])
    assert shape(text, "evidence")[:2] == (STATS, ["40%"])
    assert shape(text, "diagram")[:2] == (STATS, ["40%"])
    assert shape(text, None)[:2] == (TIMELINE, ["1846", "1989"])


# ------------------------------------------------- honesty / determinism
@pytest.mark.parametrize("text", [
    "নেপচুন ১৬৫ বছর সময় নেয়।",
    "Neptune 165 年",
    "Нептун 165 лет",
])
def test_non_latin_lines_fall_back_instead_of_rendering_missing_glyphs(text):
    assert extract(text, intent="illustrative") is None


def test_extraction_is_deterministic_and_copies_only_words_from_the_line():
    text = "Triton is 2,700 kilometers wide and Pluto is 2,376 kilometers wide."
    first, second = extract(text, intent="diagram"), extract(text, intent="diagram")
    assert first == second
    line_words = {w.strip(".,").casefold() for w in text.split()}
    for item in first.items:
        for word in item.label.split():
            assert word.strip(".,").casefold() in line_words
    assert first.source_text == text


def test_items_carry_the_exact_spoken_token_for_measured_word_timing():
    content = extract("In 1846 it was found, and in 1989 Voyager 2 flew past.", intent="timeline")
    assert [i.token.strip(",.") for i in content.items] == ["1846", "1989"]
    assert [i.nth for i in content.items] == [0, 0]
    # A repeated token is addressed by occurrence so each value gets its own word cue.
    repeated = extract("It rose 5 percent, then 5 percent, then 9 percent.", intent="illustrative")
    assert [(i.token, i.nth) for i in repeated.items] == [("5", 0), ("5", 1), ("9", 0)]


def test_layout_catalog_is_stable():
    assert set(LAYOUTS) == {TIMELINE, STATS, COMPARE, TERMS, JOURNEY, STEPS}
    assert all(layout in MAX_ITEMS for layout in LAYOUTS)



def test_diagram_prefers_named_concepts_over_an_incidental_single_statistic():
    content = extract(
        "Neptune and Triton orbit the Sun at 40 degrees.", intent="diagram",
    )
    assert content.layout == TERMS
    assert [item.label for item in content.items] == ["Neptune", "Triton", "Sun"]


def test_diagram_without_relationships_keeps_a_single_value_as_static_data():
    content = extract("The signal reached 40 percent.", intent="diagram")
    assert content.layout == STATS
    assert content.items[0].text == "40%"


def test_timeline_requires_multiple_narrated_dates_instead_of_showing_a_lone_stat():
    assert extract("The mission began in 1977.", intent="timeline") is None
