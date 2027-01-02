"""Per-service detection settings (Step 5, part 3b): which rules run and with which parameters.

A service's settings are stored as overrides only (`detection_settings.params`); everything not
overridden follows the defaults in rules.py, so improving a default reaches every service that
never changed it. The models here validate an override against its rule, including checks
between parameters, which run on the *effective* values (overrides merged onto the defaults).

Pure, like the rest of detection/: the API validates input with these models and the worker
re-validates stored overrides before building rules from them.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Annotated, Any, ClassVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from ..database.models import AlertRule
from .rules import STEP_SECONDS, DependencyFailure, ErrorRate, LatencyP95, MissingHeartbeat, Rule, TrafficDrop


def _whole_minutes(value: int) -> int:
    if value % STEP_SECONDS:
        raise ValueError(f"must be a whole number of minutes (a multiple of {STEP_SECONDS})")
    return value


Ratio = Annotated[float, Field(gt=0, lt=1)]
Count = Annotated[float, Field(ge=1, le=1_000_000)]
Window = Annotated[int, Field(ge=60, le=3600), AfterValidator(_whole_minutes)]
LongWindow = Annotated[int, Field(ge=600, le=21_600), AfterValidator(_whole_minutes)]
Seconds = Annotated[int, Field(ge=60, le=21_600)]


class RuleSettings(BaseModel):
    """`enabled` plus the rule's parameters; a parameter left out (or null) keeps its default."""

    model_config = ConfigDict(extra="forbid")
    rule_cls: ClassVar[type]
    enabled: bool = True

    def overrides(self) -> dict[str, Any]:
        return self.model_dump(exclude={"enabled"}, exclude_none=True)

    def effective(self) -> Rule:
        return dataclasses.replace(self.rule_cls(), **self.overrides())

    @classmethod
    def defaults(cls) -> dict[str, Any]:
        rule = cls.rule_cls()
        return {name: getattr(rule, name) for name in cls.model_fields if name != "enabled"}

    @model_validator(mode="after")
    def _check_combination(self):
        self.check(self.effective())
        return self

    def check(self, rule: Rule) -> None:
        """Checks between parameters, on the effective values. Raise ValueError to reject."""


class ErrorRateSettings(RuleSettings):
    rule_cls = ErrorRate
    threshold: Ratio | None = Field(None, description="Share of requests that are 5xx")
    min_requests: Count | None = None
    window_seconds: Window | None = None
    critical_multiplier: Annotated[float, Field(ge=1, le=100)] | None = Field(
        None, description="Critical above threshold x this"
    )


class LatencyP95Settings(RuleSettings):
    rule_cls = LatencyP95
    threshold_seconds: Annotated[float, Field(gt=0, le=60)] | None = None
    min_requests: Count | None = None
    window_seconds: Window | None = None


class TrafficDropSettings(RuleSettings):
    rule_cls = TrafficDrop
    drop_ratio: Ratio | None = Field(None, description="Fires below this share of the baseline rate")
    recent_seconds: Window | None = None
    baseline_seconds: LongWindow | None = None
    min_baseline_rps: Annotated[float, Field(gt=0, le=1_000_000)] | None = None

    def check(self, rule: TrafficDrop) -> None:
        if rule.recent_seconds >= rule.baseline_seconds:
            raise ValueError("recent_seconds must be shorter than baseline_seconds")


class MissingHeartbeatSettings(RuleSettings):
    rule_cls = MissingHeartbeat
    timeout_seconds: Annotated[int, Field(ge=60, le=3600)] | None = None
    lookback_seconds: Seconds | None = None

    def check(self, rule: MissingHeartbeat) -> None:
        if rule.lookback_seconds <= rule.timeout_seconds:
            raise ValueError("lookback_seconds must be longer than timeout_seconds")


class DependencyFailureSettings(RuleSettings):
    rule_cls = DependencyFailure
    threshold: Ratio | None = Field(None, description="Share of calls to one dependency that failed")
    min_calls: Count | None = None
    window_seconds: Window | None = None


SETTINGS: dict[AlertRule, type[RuleSettings]] = {
    AlertRule.ERROR_RATE: ErrorRateSettings,
    AlertRule.LATENCY_P95: LatencyP95Settings,
    AlertRule.TRAFFIC_DROP: TrafficDropSettings,
    AlertRule.MISSING_HEARTBEAT: MissingHeartbeatSettings,
    AlertRule.DEPENDENCY_FAILURE: DependencyFailureSettings,
}


@dataclass(frozen=True)
class StoredSetting:
    """One rule's stored row: whether it runs and its overrides."""

    enabled: bool
    params: dict[str, Any]


@dataclass(frozen=True)
class ServiceRules:
    active: list[Rule]  # the rules to evaluate, with overrides applied
    disabled: list[AlertRule]
    errors: list[str]  # stored overrides that no longer validate; those rules use their defaults


def rules_for(base: list[Rule], stored: dict[AlertRule, StoredSetting]) -> ServiceRules:
    """Apply one service's stored settings to the base rules (the defaults, or a test's rules)."""
    active, disabled, errors = [], [], []
    for rule in base:
        setting = stored.get(rule.rule)
        if setting is None:
            active.append(rule)
        elif not setting.enabled:
            disabled.append(rule.rule)
        else:
            try:
                model = SETTINGS[rule.rule].model_validate({"enabled": True, **setting.params})
                candidate = dataclasses.replace(rule, **model.overrides())
                model.check(candidate)
            except ValueError as exc:  # pydantic's ValidationError is a ValueError
                errors.append(f"{rule.rule.value}: stored settings are invalid, using defaults: {exc}")
                candidate = rule
            active.append(candidate)
    return ServiceRules(active, disabled, errors)
