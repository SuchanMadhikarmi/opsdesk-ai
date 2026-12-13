import pytest

from opsdesk.models import TriageReport


def make(**overrides) -> TriageReport:
    data = dict(
        ticket_id=1,
        severity="high",
        category="x",
        likely_cause="y",
        draft_reply="z",
        confidence=0.5,
    )
    data.update(overrides)
    return TriageReport(**data)


@pytest.mark.parametrize(
    "raw,expected",
    [(0.7, 0.7), (85, 0.85), ("72%", 0.72), (1, 1.0), (0, 0.0)],
)
def test_confidence_normalized(raw, expected) -> None:
    assert make(confidence=raw).confidence == pytest.approx(expected)


def test_confidence_out_of_range_rejected() -> None:
    with pytest.raises(ValueError):
        make(confidence=250)
