"""397-Rule Design & Execution Registry + v8 48-Sub-Rule World-Class Fraud Expansion."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .enums import Stage
from .schemas import RuleDefinition


class RuleRegistry:
    """Loads, validates, and indexes all 397 base rules + v8 world-class sub-rule pack."""

    def __init__(self, catalog_path: Path) -> None:
        self.catalog_path = catalog_path
        raw_bytes = catalog_path.read_bytes()
        self.catalog_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        payload = json.loads(raw_bytes.decode("utf-8"))
        self.version: str = str(payload.get("version", "1.0"))
        self._rules: Dict[str, RuleDefinition] = {}
        self._by_stage: Dict[int, List[RuleDefinition]] = {s.value: [] for s in Stage}
        self._by_family: Dict[str, List[RuleDefinition]] = {}

        for row in payload.get("rules", []):
            rule_id = row["id"]
            stage = int(row["stage"])
            family = rule_id.split("-")[0]
            # L6 rules are permanently disabled / out of scope (Section 3)
            enabled = stage != Stage.L6_DISABLED.value
            rule = RuleDefinition(
                id=rule_id,
                stage=stage,
                family=family,
                tool=row.get("tool", ""),
                input=row.get("input", ""),
                when=row.get("when", ""),
                limit=row.get("limit", ""),
                test=row.get("test", ""),
                predicate_version="1.0",
                enabled=enabled,
            )
            self._rules[rule_id] = rule
            self._by_stage.setdefault(stage, []).append(rule)
            self._by_family.setdefault(family, []).append(rule)

        # Load v8 world-class sub-rule pack (kept separate from total_count=397 for strict Guide.html compatibility)
        self._v8_subrules: List[Dict[str, Any]] = []
        self._v8_domains: List[Dict[str, Any]] = []
        v8_path = catalog_path.parent / "rules_v8_subrules.json"
        if v8_path.exists():
            v8_payload = json.loads(v8_path.read_text(encoding="utf-8"))
            self._v8_domains = list(v8_payload.get("domains", []))
            self._v8_subrules = list(v8_payload.get("rules", []))

    @property
    def total_count(self) -> int:
        return len(self._rules)

    @property
    def v8_subrules_count(self) -> int:
        return len(self._v8_subrules)

    def v8_subrules(self) -> List[Dict[str, Any]]:
        return list(self._v8_subrules)

    def v8_domains(self) -> List[Dict[str, Any]]:
        return list(self._v8_domains)

    def get(self, rule_id: str) -> Optional[RuleDefinition]:
        return self._rules.get(rule_id)

    def all_rules(self) -> List[RuleDefinition]:
        return list(self._rules.values())

    def by_stage(self, stage: int) -> List[RuleDefinition]:
        return list(self._by_stage.get(stage, []))

    def by_family(self, family: str) -> List[RuleDefinition]:
        return list(self._by_family.get(family, []))

    def disabled_l6_rules(self) -> List[RuleDefinition]:
        return list(self._by_stage.get(Stage.L6_DISABLED.value, []))

    def is_callable(self, rule_id: str) -> bool:
        rule = self._rules.get(rule_id)
        return bool(rule and rule.enabled and rule.stage != Stage.L6_DISABLED.value)
