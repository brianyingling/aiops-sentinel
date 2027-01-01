import pytest

from app.detection.hysteresis import TrackState, Transition, step


def run(sequence, **kwargs):
    state, transitions = TrackState(), []
    for breached in sequence:
        state, transition = step(state, breached, **kwargs)
        transitions.append(transition)
    return state, transitions


def test_fires_after_two_consecutive_breaches():
    state, transitions = run([True, True, True])
    assert transitions == [Transition.NONE, Transition.FIRE, Transition.UPDATE]
    assert state.firing


def test_a_single_breach_does_not_fire():
    _, transitions = run([True, False, True, False])
    assert Transition.FIRE not in transitions


def test_resolves_after_three_consecutive_clears():
    state, transitions = run([True, True, False, False, False])
    assert transitions[2:] == [Transition.UPDATE, Transition.UPDATE, Transition.RESOLVE]
    assert not state.firing


def test_a_breach_while_resolving_resets_the_clear_count():
    _, transitions = run([True, True, False, False, True, False, False, False])
    assert transitions.count(Transition.RESOLVE) == 1
    assert transitions[-1] is Transition.RESOLVE
    assert transitions[4] is Transition.UPDATE  # still firing


def test_fires_again_after_resolving():
    _, transitions = run([True, True, False, False, False, True, True])
    assert transitions.count(Transition.FIRE) == 2


def test_custom_counts():
    _, transitions = run([True, False], fire_after=1, resolve_after=1)
    assert transitions == [Transition.FIRE, Transition.RESOLVE]


def test_counts_must_be_positive():
    with pytest.raises(ValueError):
        step(TrackState(), True, fire_after=0)


# --- unknown evaluations (INSUFFICIENT_DATA, passed as None) ---


def test_unknown_counts_as_clear_when_not_firing():
    _, transitions = run([True, None, True, None])
    assert Transition.FIRE not in transitions


def test_unknown_holds_a_firing_alert():
    # An outage: the alert fires, then traffic collapses and the rule can no longer judge.
    state, transitions = run([True, True] + [None] * 20)
    assert transitions[2:] == [Transition.HOLD] * 20
    assert state.firing


def test_hold_keeps_the_counters():
    state, _ = run([True, True, False, False])
    held, transition = step(state, None)
    assert transition is Transition.HOLD and held == state


def test_resolves_only_on_real_clears_after_a_hold():
    _, transitions = run([True, True, False, None, None, False, None, False])
    assert transitions.count(Transition.RESOLVE) == 1
    assert transitions[-1] is Transition.RESOLVE  # the third real clear
