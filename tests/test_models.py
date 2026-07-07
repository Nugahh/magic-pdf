import pytest

from magic_pdf.models import Candidate, EditPlan, Route


def make_candidate(**overrides):
    base = dict(
        id=1,
        page=0,
        bbox=(10.0, 20.0, 50.0, 32.0),
        text="1234",
        route=Route.VECTOR,
        confidence=0.99,
    )
    base.update(overrides)
    return Candidate(**base)


def test_route_has_vector_and_raster():
    assert Route.VECTOR != Route.RASTER
    assert {Route.VECTOR, Route.RASTER} <= set(Route)


def test_candidate_width_and_height_from_bbox():
    c = make_candidate(bbox=(10.0, 20.0, 50.0, 32.0))
    assert c.width == pytest.approx(40.0)
    assert c.height == pytest.approx(12.0)


def test_candidate_is_not_edited_by_default():
    c = make_candidate()
    assert c.new_value is None
    assert c.is_edited is False


def test_set_new_value_marks_candidate_edited():
    c = make_candidate(text="1234")
    c.set_new_value("5678")
    assert c.new_value == "5678"
    assert c.is_edited is True


def test_set_new_value_rejects_non_string():
    c = make_candidate()
    with pytest.raises(TypeError):
        c.set_new_value(5678)


def test_editplan_from_candidates_assigns_stable_1_based_ids():
    # ids are assigned at detect time, regardless of any id on the input objects
    raw = [
        make_candidate(id=0, text="11"),
        make_candidate(id=0, text="22"),
        make_candidate(id=0, text="33"),
    ]
    plan = EditPlan.from_candidates(raw)
    assert [c.id for c in plan.candidates] == [1, 2, 3]
    assert len(plan) == 3


def test_editplan_get_returns_candidate_by_id():
    plan = EditPlan.from_candidates([make_candidate(text="11"), make_candidate(text="22")])
    assert plan.get(2).text == "22"


def test_editplan_get_unknown_id_raises_keyerror():
    plan = EditPlan.from_candidates([make_candidate(text="11")])
    with pytest.raises(KeyError):
        plan.get(99)


def test_editplan_edited_returns_only_candidates_with_new_value():
    plan = EditPlan.from_candidates(
        [make_candidate(text="11"), make_candidate(text="22"), make_candidate(text="33")]
    )
    plan.get(1).set_new_value("99")
    plan.get(3).set_new_value("77")
    edited = plan.edited()
    assert [c.id for c in edited] == [1, 3]
    assert [c.new_value for c in edited] == ["99", "77"]
