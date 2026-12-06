import pytest

from footscan.survey import QUESTIONS, SurveyError, evaluate, validate

BASE = {
    "adult": "yes", "conditions": ["none"], "pain": "none", "arch": "normal",
    "use": "everyday", "shoe_type": "everyday", "removable_insole": "yes",
    "current_insoles": "none", "goals": ["comfort"],
}


def plan_keys(result):
    return [p["key"] for p in result["plan"]]


def flag_codes(result, level=None):
    return {f["code"] for f in result["flags"] if level is None or f["level"] == level}


def test_show_if_only_refers_to_earlier_questions():
    seen = set()
    for qid, q in QUESTIONS.items():
        assert set(q.get("show_if", {})) <= seen, qid
        seen.add(qid)


def test_minimal_valid_survey_is_seated_only():
    answers = validate(BASE)
    r = evaluate(answers, ["left", "right"])
    assert r["blocked"] is None
    assert plan_keys(r) == ["right-swb", "left-swb"]
    assert r["flags"] == []


@pytest.mark.parametrize("patch,missing", [
    ({"adult": None}, "adult"),
    ({"adult": "no"}, "guardian"),
    ({"pain": "regular"}, "pain_where"),
    ({"arch": "flat"}, "tiptoe"),
    ({"use": "sport"}, "sport"),
    ({"goals": []}, "goals"),
])
def test_required_and_conditional_questions(patch, missing):
    with pytest.raises(SurveyError) as e:
        validate({**BASE, **patch})
    assert missing in e.value.errors


def test_hidden_answers_are_dropped():
    cleaned = validate({**BASE, "tiptoe": "appears", "sport": "tennis", "made_up": 1})
    assert "tiptoe" not in cleaned and "sport" not in cleaned and "made_up" not in cleaned


@pytest.mark.parametrize("patch", [
    {"conditions": ["none", "diabetes"]},
    {"goals": ["comfort", "support", "fit"]},
    {"arch": "wobbly"},
    {"weight_kg": 5},
    {"weight_kg": "heavy"},
])
def test_invalid_answers(patch):
    with pytest.raises(SurveyError):
        validate({**BASE, **patch})


@pytest.mark.parametrize("patch,qid,message", [
    ({"conditions": ["none", "diabetes"]}, "conditions", "'None of these' can't be ticked with another answer."),
    ({"goals": ["comfort", "support", "fit"]}, "goals", "Pick up to 2."),
    ({"arch": "wobbly"}, "arch", "That isn't one of the answers here. Please pick one again."),
    ({"goals": ["comfort", "wings"]}, "goals", "Some of those aren't answers here. Please tick them again."),
    ({"weight_kg": 5}, "weight_kg", "Enter a number between 20 and 300."),
    ({"weight_kg": "heavy"}, "weight_kg", "Please enter a number."),
])
def test_refused_answers_say_why_in_plain_words_the_scan_page_shows_as_they_are(patch, qid, message):
    with pytest.raises(SurveyError) as e:
        validate({**BASE, **patch})
    assert e.value.errors[qid] == message


@pytest.mark.parametrize("patch,qid,message", [
    ({"arch": ["flat"]}, "arch", "That isn't one of the answers here. Please pick one again."),
    ({"arch": {"flat": True}}, "arch", "That isn't one of the answers here. Please pick one again."),
    ({"goals": [["comfort"]]}, "goals", "Some of those aren't answers here. Please tick them again."),
    ({"goals": [{"comfort": 1}]}, "goals", "Some of those aren't answers here. Please tick them again."),
    ({"use": "sport", "sport": ["tennis"]}, "sport", "Please type your answer again."),
    ({"shoe_size": {"eu": 43}}, "shoe_size", "Please type your answer again."),
])
def test_a_list_or_object_where_one_answer_goes_is_refused_under_its_question_not_a_crash(patch, qid, message):
    """A tampered or broken page posting a list or an object as an answer gets that question's error (shown under it
    on the scan page), not a server error from comparing an unhashable value with the answers."""
    with pytest.raises(SurveyError) as e:
        validate({**BASE, **patch})
    assert e.value.errors[qid] == message


@pytest.mark.parametrize("condition", ["diabetes", "numbness", "circulation", "wounds"])
def test_high_risk_conditions_block(condition):
    r = evaluate(validate({**BASE, "conditions": [condition, "arthritis"]}), ["right"])
    assert r["blocked"] and r["plan"] == [] and "podiatrist" in r["blocked"]["message"]


def test_flat_foot_adds_standing_scans_and_tiptoe_notes():
    answers = validate({**BASE, "arch": "flat", "tiptoe": "appears", "arch_change": "no"})
    r = evaluate(answers, ["right", "left"])
    assert plan_keys(r) == ["right-swb", "left-swb", "right-fwb", "left-fwb"]
    assert flag_codes(r) == {"tiptoe_arch"}
    assert flag_codes(r, "before_wear") == set()


def test_rigid_or_changing_arch_needs_clinician_before_wear():
    answers = validate({**BASE, "arch": "unsure", "tiptoe": "stays_flat", "arch_change": "yes"})
    assert flag_codes(evaluate(answers, ["left"]), "before_wear") == {"rigid_arch", "arch_change"}


def test_sport_or_high_arch_adds_standing():
    sport = validate({**BASE, "use": "sport", "sport": "tennis", "sport_level": "competitive"})
    assert plan_keys(evaluate(sport, ["left"])) == ["left-swb", "left-fwb"]
    high = validate({**BASE, "arch": "high"})
    assert plan_keys(evaluate(high, ["right"])) == ["right-swb", "right-fwb"]


def test_before_wear_flags():
    answers = validate({
        **BASE, "adult": "no", "guardian": True, "conditions": ["arthritis", "recent_injury"],
        "pain": "regular", "pain_where": ["knee", "back"], "current_insoles": "prescribed", "removable_insole": "no",
    })
    r = evaluate(answers, ["right"])
    assert flag_codes(r, "before_wear") == {"minor", "arthritis", "recent_injury", "pain", "prescribed"}
    assert "fixed_insole" in flag_codes(r, "note")
    pain = next(f for f in r["flags"] if f["code"] == "pain")
    assert "knee and back" in pain["studio"]
    assert all(f["customer"] for f in r["flags"] if f["level"] == "before_wear")


def test_guardian_question_points_to_the_four_points_on_the_first_page():
    # The four safety points are ticked on the first page ("About you"), not above this question.
    label = QUESTIONS["guardian"]["label"]
    assert "four points on the first page" in label
    assert "above" not in label
