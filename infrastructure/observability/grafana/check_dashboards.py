"""Static checks on the provisioned Grafana dashboards and data sources (run in CI).

Usage: python check_dashboards.py  (needs PyYAML). Exits non-zero, listing every problem, if:
- a data source has no fixed UID, or two share one;
- a dashboard is not valid JSON, or two dashboards share a UID;
- a panel or query uses a data source UID that isn't provisioned;
- a dashboard lacks the `env` / `service` variables, or a query ignores them (every panel must
  be scoped to the one service and environment the user picked).

It can't check that queries return data: that needs the running stack (see
docs/observability/sample-app-telemetry.md).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
DATASOURCES = ROOT / "provisioning" / "datasources" / "datasources.yml"
DASHBOARDS = ROOT / "dashboards"
REQUIRED_VARIABLES = {"env", "service"}


def provisioned_uids(problems: list[str]) -> set[str]:
    sources = yaml.safe_load(DATASOURCES.read_text())["datasources"]
    uids = [source.get("uid") for source in sources]
    if None in uids:
        problems.append(f"{DATASOURCES.name}: every data source needs a fixed uid")
    if len(set(uids)) != len(uids):
        problems.append(f"{DATASOURCES.name}: duplicate data source uids {uids}")
    return {uid for uid in uids if uid}


def query_text(target: dict) -> str:
    return target.get("expr") or target.get("query") or ""


def check_dashboard(path: Path, uids: set[str], problems: list[str]) -> str | None:
    try:
        dashboard = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        problems.append(f"{path.name}: invalid JSON: {exc}")
        return None

    variables = {v["name"] for v in dashboard.get("templating", {}).get("list", [])}
    if missing := REQUIRED_VARIABLES - variables:
        problems.append(f"{path.name}: missing variables {sorted(missing)}")

    for panel in dashboard.get("panels", []):
        title = f"{path.name}: panel {panel.get('title')!r}"
        if panel.get("type") == "row":
            continue
        for item in [panel, *panel.get("targets", [])]:
            uid = (item.get("datasource") or {}).get("uid")
            if uid not in uids:
                problems.append(f"{title}: data source uid {uid!r} is not provisioned")
        if not panel.get("targets"):
            problems.append(f"{title}: has no queries")
        for target in panel.get("targets", []):
            text = query_text(target)
            for variable in REQUIRED_VARIABLES:
                if f"${variable}" not in text:
                    problems.append(f"{title}: query {target.get('refId')} is not filtered by ${variable}")
    return dashboard.get("uid")


def main() -> int:
    problems: list[str] = []
    uids = provisioned_uids(problems)
    paths = sorted(DASHBOARDS.glob("*.json"))
    if not paths:
        problems.append(f"no dashboards in {DASHBOARDS}")
    dashboard_uids = [check_dashboard(path, uids, problems) for path in paths]
    if None in dashboard_uids or len(set(dashboard_uids)) != len(dashboard_uids):
        problems.append(f"dashboards need unique, fixed uids: {dashboard_uids}")

    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"checked {len(paths)} dashboard(s) against data sources {sorted(uids)}: " + ("FAILED" if problems else "OK"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
