"""Plugin DAG validator, backward dependency planner, and buffer lifecycle tracker (Section 4)."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Dict, List, Set

from .enums import Stage
from .schemas import PluginSpec


class DAGValidationError(ValueError):
    """Raised when the plugin dependency graph has missing providers or cycles."""


class PluginDAG:
    """Validates plugin contracts and computes backward-planned execution schedules."""

    def __init__(self, specs: List[PluginSpec], builtin_inputs: Set[str] | None = None) -> None:
        self._specs: Dict[str, PluginSpec] = {}
        self._providers: Dict[str, str] = {}
        self._builtin_inputs: Set[str] = set(builtin_inputs or {"raw_bytes"})

        for spec in specs:
            if spec.stage == Stage.L6_DISABLED.value:
                raise DAGValidationError(
                    f"Plugin {spec.id} is declared in stage L6, which is forbidden to execute."
                )
            if spec.id in self._specs:
                raise DAGValidationError(f"Duplicate plugin id: {spec.id}")
            self._specs[spec.id] = spec
            for feat in spec.provides:
                if feat in self._providers:
                    raise DAGValidationError(
                        f"Feature '{feat}' provided by multiple plugins: "
                        f"{self._providers[feat]} and {spec.id}"
                    )
                self._providers[feat] = spec.id

        self.validate()

    def validate(self) -> None:
        """Check every required feature has a provider and the graph is acyclic."""
        # 1. Missing provider check
        for pid, spec in self._specs.items():
            for req in spec.requires:
                if req not in self._providers and req not in self._builtin_inputs:
                    raise DAGValidationError(
                        f"Plugin '{pid}' requires '{req}', which has no registered provider."
                    )

        # 2. Cycle detection via Kahn's algorithm
        in_degree: Dict[str, int] = {pid: 0 for pid in self._specs}
        adj: Dict[str, List[str]] = defaultdict(list)
        for pid, spec in self._specs.items():
            seen_deps: Set[str] = set()
            for req in spec.requires:
                prov = self._providers.get(req)
                if prov and prov != pid and prov not in seen_deps:
                    adj[prov].append(pid)
                    in_degree[pid] += 1
                    seen_deps.add(prov)

        q = deque(sorted(pid for pid, deg in in_degree.items() if deg == 0))
        visited = 0
        while q:
            node = q.popleft()
            visited += 1
            for nxt in adj[node]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    q.append(nxt)

        if visited != len(self._specs):
            raise DAGValidationError("Cycle detected in plugin dependency DAG.")

    def plan_backward(self, target_plugin_ids: List[str]) -> List[str]:
        """Backward-plan minimal topological execution order for requested plugins."""
        needed: Set[str] = set()
        stack = list(target_plugin_ids)
        while stack:
            pid = stack.pop()
            if pid in needed or pid not in self._specs:
                continue
            needed.add(pid)
            for req in self._specs[pid].requires:
                prov = self._providers.get(req)
                if prov and prov not in needed:
                    stack.append(prov)

        # Topological sort restricted to needed plugins, ordered by stage then id
        in_degree: Dict[str, int] = {pid: 0 for pid in needed}
        adj: Dict[str, List[str]] = defaultdict(list)
        for pid in needed:
            seen_deps: Set[str] = set()
            for req in self._specs[pid].requires:
                prov = self._providers.get(req)
                if prov in needed and prov != pid and prov not in seen_deps:
                    adj[prov].append(pid)
                    in_degree[pid] += 1
                    seen_deps.add(prov)

        ready = sorted(
            [pid for pid, deg in in_degree.items() if deg == 0],
            key=lambda p: (self._specs[p].stage, p),
        )
        order: List[str] = []
        while ready:
            node = ready.pop(0)
            order.append(node)
            for nxt in adj[node]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    ready.append(nxt)
                    ready.sort(key=lambda p: (self._specs[p].stage, p))
        return order

    def buffer_last_consumers(self, execution_order: List[str]) -> Dict[str, str]:
        """Return mapping feature -> last plugin_id consuming it for memory release (Section 4 & 10)."""
        last_use: Dict[str, str] = {}
        for pid in execution_order:
            spec = self._specs[pid]
            for req in spec.requires:
                last_use[req] = pid
        return last_use
