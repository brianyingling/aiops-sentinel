"""When a breach becomes an alert, and when an alert resolves.

One noisy minute shouldn't open an alert, and one good minute shouldn't close it. Each
(service, rule, dependency) keeps a small counter state. It fires after `fire_after` consecutive
breaching evaluations and resolves after `resolve_after` consecutive clear ones.

Each evaluation is breached (True), clear (False) or unknown (None: INSUFFICIENT_DATA, too
little traffic to judge). Unknown depends on the state:

- **Not firing:** unknown counts as clear, so sparse traffic never opens an alert.
- **Firing:** unknown *holds*. It adds neither a breach nor a clear, so an alert can't resolve
  because its evidence went away (e.g. traffic collapsed during an outage). It resolves only on
  real clear evaluations.

Pure: the caller stores the state between evaluations.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass

FIRE_AFTER = 2
RESOLVE_AFTER = 3


class Transition(enum.StrEnum):
    NONE = "none"  # not firing, and not firing now
    FIRE = "fire"  # open an alert
    UPDATE = "update"  # still firing: refresh the alert's latest evaluation
    HOLD = "hold"  # still firing, but this evaluation had too little data to judge
    RESOLVE = "resolve"  # close the alert


@dataclass(frozen=True)
class TrackState:
    firing: bool = False
    breaches: int = 0  # consecutive breaching evaluations
    clears: int = 0  # consecutive clear evaluations


def step(
    state: TrackState,
    breached: bool | None,
    *,
    fire_after: int = FIRE_AFTER,
    resolve_after: int = RESOLVE_AFTER,
) -> tuple[TrackState, Transition]:
    """Advance one evaluation. `breached` is None when there was too little data to judge."""
    if fire_after < 1 or resolve_after < 1:
        raise ValueError("fire_after and resolve_after must be at least 1")
    if breached is None:
        if state.firing:
            return state, Transition.HOLD
        breached = False
    if breached:
        breaches = state.breaches + 1
        if state.firing:
            return TrackState(True, breaches, 0), Transition.UPDATE
        if breaches >= fire_after:
            return TrackState(True, breaches, 0), Transition.FIRE
        return TrackState(False, breaches, 0), Transition.NONE
    clears = state.clears + 1
    if not state.firing:
        return TrackState(False, 0, clears), Transition.NONE
    if clears >= resolve_after:
        return TrackState(False, 0, clears), Transition.RESOLVE
    return TrackState(True, 0, clears), Transition.UPDATE
