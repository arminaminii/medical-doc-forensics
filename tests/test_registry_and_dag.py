"""Tests for 397-rule catalog integrity, L6 disabled guard, and DAG validation."""

from __future__ import annotations

import unittest

from docforensics.config import get_settings
from docforensics.core.dag import DAGValidationError, PluginDAG
from docforensics.core.registry import RuleRegistry
from docforensics.core.schemas import PluginSpec
from docforensics.pipeline.orchestrator import ForensicOrchestrator


class TestRegistryAndDAG(unittest.TestCase):
    def test_all_397_rules_loaded_and_l6_disabled(self) -> None:
        settings = get_settings()
        reg = RuleRegistry(settings.rules_catalog_path)
        self.assertEqual(reg.total_count, 397)

        l6 = reg.disabled_l6_rules()
        self.assertEqual(len(l6), 7)
        expected_l6 = {"NOI-04", "SIG-15", "CRS-13", "CRS-14", "CRS-15", "CRS-18", "CRS-20"}
        self.assertEqual({r.id for r in l6}, expected_l6)
        for rid in expected_l6:
            self.assertFalse(reg.is_callable(rid))

    def test_orchestrator_covers_all_390_active_rules_and_zero_l6(self) -> None:
        settings = get_settings()
        reg = RuleRegistry(settings.rules_catalog_path)
        orch = ForensicOrchestrator(settings, registry=reg)

        covered = orch.all_covered_rule_ids()
        active_catalog = {r.id for r in reg.all_rules() if r.stage != 6}
        l6_catalog = {r.id for r in reg.disabled_l6_rules()}

        self.assertEqual(covered, active_catalog)
        self.assertTrue(covered.isdisjoint(l6_catalog))

    def test_dag_rejects_cycles_missing_providers_and_l6_plugins(self) -> None:
        # Cycle
        s1 = PluginSpec(id="p1", version="1", stage=1, rules_covered=[], requires=["b"], provides=["a"])
        s2 = PluginSpec(id="p2", version="1", stage=1, rules_covered=[], requires=["a"], provides=["b"])
        with self.assertRaises(DAGValidationError):
            PluginDAG([s1, s2])

        # Missing provider
        s3 = PluginSpec(id="p3", version="1", stage=1, rules_covered=[], requires=["missing_feat"], provides=["x"])
        with self.assertRaises(DAGValidationError):
            PluginDAG([s3])

        # L6 plugin forbidden
        s4 = PluginSpec(id="p4", version="1", stage=6, rules_covered=["NOI-04"], requires=["raw_bytes"], provides=["z"])
        with self.assertRaises(DAGValidationError):
            PluginDAG([s4])


if __name__ == "__main__":
    unittest.main()
