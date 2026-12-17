"""Base plugin contract with declarative PluginSpec and RuleResult helpers (Section 4)."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any, List, Optional, Tuple

from ..core.enums import RuleStatus
from ..core.schemas import PluginSpec, RuleResult
from ..pipeline.context import JobContext


class BasePlugin(ABC):
    """All forensic plugins inherit from BasePlugin and declare a complete PluginSpec."""

    spec: PluginSpec

    def is_applicable(self, ctx: JobContext) -> Tuple[bool, str]:
        """Predicate check before execution (Section 4: enabled, data type, input, trigger)."""
        return True, "applicable"

    def emit(
        self,
        ctx: JobContext,
        rule_id: str,
        status: RuleStatus,
        *,
        page: Optional[int] = None,
        reason: str = "",
        raw_value: Any = None,
        unit: Optional[str] = None,
        reference_group: Optional[str] = None,
        sample_count: Optional[int] = None,
        quality: Optional[float] = None,
        bbox: Optional[Tuple[int, int, int, int]] = None,
        evidence_ref: Optional[str] = None,
        alternative: Optional[str] = None,
        duration_ms: float = 0.0,
    ) -> RuleResult:
        family = rule_id.split("-")[0]
        res = RuleResult(
            rule_id=rule_id,
            stage=self.spec.stage,
            family=family,
            page=page,
            status=status,
            reason=reason,
            raw_value=raw_value,
            unit=unit,
            reference_group=reference_group,
            sample_count=sample_count,
            quality=quality,
            bbox=bbox,
            evidence_ref=evidence_ref,
            alternative=alternative,
            duration_ms=round(duration_ms, 3),
            plugin_id=self.spec.id,
            plugin_version=self.spec.version,
        )
        ctx.add_result(res)
        return res

    def emit_many_status(
        self,
        ctx: JobContext,
        rule_ids: List[str],
        status: RuleStatus,
        reason: str,
        page: Optional[int] = None,
    ) -> None:
        for rid in rule_ids:
            self.emit(ctx, rid, status, page=page, reason=reason)

    def execute(self, ctx: JobContext) -> None:
        """Wrapper that enforces applicability check, timing, and fault containment."""
        ok, why = self.is_applicable(ctx)
        if not ok:
            self.emit_many_status(
                ctx, self.spec.rules_covered, RuleStatus.NOT_APPLICABLE, why
            )
            return
        t0 = time.perf_counter()
        try:
            self.run(ctx)
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            self.emit_many_status(
                ctx,
                self.spec.rules_covered,
                RuleStatus.ERROR,
                f"plugin_error: {type(exc).__name__}: {exc}",
            )
            ctx.shared_features[f"error_{self.spec.id}"] = {
                "error": str(exc),
                "duration_ms": elapsed,
            }

    @abstractmethod
    def run(self, ctx: JobContext) -> None:
        """Perform forensic analysis and emit RuleResults."""
