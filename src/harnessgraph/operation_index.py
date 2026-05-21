from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

OPERATION_NODE_TYPES = {
    "Command",
    "Skill",
    "Workflow",
    "WorkflowStep",
    "AgentRole",
    "PromptTemplate",
    "RuntimeOperation",
    "HookEvent",
    "HookHandler",
    "StateStore",
    "PluginSurface",
    "Evidence",
}

OPERATION_EDGE_TYPES = {
    "ACTIVATES",
    "IMPLEMENTS",
    "DISPATCHES",
    "USES_PROMPT_TEMPLATE",
    "INVOKES_SKILL",
    "HANDOFFS_TO_AGENT",
    "LAUNCHES",
    "SPAWNS",
    "REGISTERS",
    "HANDLES_EVENT",
    "INJECTS_CONTEXT",
    "ROUTES_KEYWORD_TO",
    "READS_STATE",
    "WRITES_STATE",
    "SUPPORTED_BY",
}

ENTRY_NODE_TYPES = {"Command", "HookEvent", "PluginSurface"}
CAPABILITY_NODE_TYPES = {"Skill", "Workflow", "WorkflowStep"}
RUNTIME_NODE_TYPES = {"RuntimeOperation", "HookHandler"}
AGENT_STATE_NODE_TYPES = {"AgentRole", "PromptTemplate", "StateStore", "Evidence"}


@dataclass(frozen=True)
class CommandCandidate:
    name: str
    confidence: float
    reason: str


@dataclass(frozen=True)
class OperationPolicy:
    skill_file_pattern: re.Pattern[str] = re.compile(r"(?:^|/)skills/([^/]+)/SKILL\.md$")
    command_pattern: re.Pattern[str] = re.compile(r"(?<![:\w])(?:/[A-Za-z][A-Za-z0-9:_-]*|[$][A-Za-z][A-Za-z0-9:_-]*)")
    prompt_template_pattern: re.Pattern[str] = re.compile(r"\((\./[^)\s]+\.md)\)|`([^`]+\.md)`")
    subagent_dispatch_pattern: re.Pattern[str] = re.compile(
        r"\b(?:Dispatch|Launch|Use)\s+([A-Za-z][A-Za-z0-9 _-]{1,80}?)\s+subagent\b",
        re.IGNORECASE,
    )
    skill_invocation_pattern: re.Pattern[str] = re.compile(
        r"(?:(?:use|run|invoke|call|execute)\s+)?[`'\"]?((?:[$/][A-Za-z][A-Za-z0-9:_-]*))",
        re.IGNORECASE,
    )
    agent_handoff_pattern: re.Pattern[str] = re.compile(
        r"\b(?:handoff|hand off|delegate|route|transfer)\s+(?:to\s+)?([A-Za-z][A-Za-z0-9 _-]{1,80}?)\s+(?:agent|subagent)\b",
        re.IGNORECASE,
    )
    state_path_patterns: tuple[re.Pattern[str], ...] = (
        re.compile(r"`([^`]*(?:/state/|^state/)[^`]*)`"),
        re.compile(r"`?((?:\.[A-Za-z0-9_-]+/)?state/[^`\s,)]+)`?"),
    )
    hook_events: frozenset[str] = frozenset(
        {
            "SessionStart",
            "UserPromptSubmit",
            "PreToolUse",
            "PostToolUse",
            "Stop",
            "SubagentStop",
            "Notification",
            "PreCompact",
        }
    )
    runtime_terms: frozenset[str] = frozenset(
        {
            "runtime",
            "tmux",
            "worker",
            "hook",
            "handler",
            "process",
            "subprocess",
            "daemon",
            "server",
            "cli",
            "pane",
            "shell",
        }
    )
    launch_terms: frozenset[str] = frozenset({"launch", "start", "spawn", "run", "runtime"})
    worker_terms: frozenset[str] = frozenset({"worker", "subagent", "codex cli", "claude"})
    write_state_terms: frozenset[str] = frozenset({"write", "persist", "delete", "cleanup", "mutation", "update", "store"})
    low_quality_role_names: frozenset[str] = frozenset(
        {"a", "an", "the", "fix", "implementation", "plan", "task", "tasks", "subagent", "agent", "when"}
    )
    role_anchor_terms: frozenset[str] = frozenset(
        {
            "architect",
            "analyst",
            "builder",
            "coder",
            "coordinator",
            "implementer",
            "leader",
            "planner",
            "reviewer",
            "specialist",
            "tester",
            "worker",
            "writer",
        }
    )
    noise_names: frozenset[str] = frozenset({"/AGENTS", "/AGENTS.md", "/CLAUDE.md", "/GEMINI.md"})
    noise_patterns: tuple[re.Pattern[str], ...] = (
        re.compile(r"\$[A-Z0-9_]+"),
        re.compile(r"/[a-zA-Z]{1,3}"),
        re.compile(r"/[A-Za-z0-9_-]+-prompt"),
        re.compile(r"/[A-Za-z0-9_-]+-"),
        re.compile(r"/[^/]+\.(?:md|json|ts|js|sh)$"),
    )
    max_chains: int = 24
    max_state_nodes_per_chain: int = 8
    max_agent_nodes_per_chain: int = 6
    max_rejected_label_candidates: int = 25


class OperationAdapter(Protocol):
    @property
    def adapter_id(self) -> str:
        ...

    def supports(self, repo_path: Path) -> bool:
        ...

    def state_path_patterns(self, policy: OperationPolicy) -> tuple[re.Pattern[str], ...]:
        ...

    def hook_handler_candidates(self, handler_name: str) -> list[Path]:
        ...

    def command_candidates(self, line: str, *, skill_slug: str | None, policy: OperationPolicy) -> list[CommandCandidate]:
        ...


class OperationDetector(Protocol):
    @property
    def detector_id(self) -> str:
        ...

    def detect(self, context: OperationContext) -> None:
        ...


@dataclass(frozen=True)
class GenericHarnessAdapter:
    adapter_id: str = "generic"

    def supports(self, repo_path: Path) -> bool:
        return True

    def state_path_patterns(self, policy: OperationPolicy) -> tuple[re.Pattern[str], ...]:
        return policy.state_path_patterns

    def hook_handler_candidates(self, handler_name: str) -> list[Path]:
        return [
            Path("hooks") / handler_name,
            Path("hooks") / f"{handler_name}.sh",
            Path("hooks") / f"{handler_name}.js",
            Path("hooks") / f"{handler_name}.ts",
            Path("src/hooks") / f"{handler_name}.ts",
            Path("src/hooks") / f"{handler_name}.js",
        ]

    def command_candidates(self, line: str, *, skill_slug: str | None, policy: OperationPolicy) -> list[CommandCandidate]:
        candidates: list[CommandCandidate] = []
        for command in policy.command_pattern.findall(line):
            if _is_noisy_command(command, line, policy):
                continue
            if skill_slug and not _command_matches_skill_slug(command, skill_slug):
                continue
            candidates.append(CommandCandidate(name=command, confidence=0.85 if skill_slug else 0.7, reason="slash_or_dollar_command"))
        return _dedupe_command_candidates(candidates)


@dataclass(frozen=True)
class OmxHarnessAdapter(GenericHarnessAdapter):
    adapter_id: str = "omx"

    def supports(self, repo_path: Path) -> bool:
        return (
            (repo_path / "plugins" / "oh-my-codex").exists()
            or (repo_path / "src" / "hooks" / "keyword-detector.ts").exists()
            or (repo_path / "templates" / "AGENTS.md").exists()
        )

    def state_path_patterns(self, policy: OperationPolicy) -> tuple[re.Pattern[str], ...]:
        return (
            *policy.state_path_patterns,
            re.compile(r"`?(\.omx/state/[^`\s,)]+)`?"),
        )

    def command_candidates(self, line: str, *, skill_slug: str | None, policy: OperationPolicy) -> list[CommandCandidate]:
        candidates = super().command_candidates(line, skill_slug=skill_slug, policy=policy)
        if skill_slug:
            match = re.search(rf"\bomx\s+{re.escape(skill_slug)}(?:\s+[A-Za-z0-9_-]+)?\b", line, re.IGNORECASE)
            if match:
                candidates.append(CommandCandidate(name=f"omx {skill_slug}", confidence=0.95, reason="omx_cli_command"))
        return _dedupe_command_candidates(candidates)


@dataclass(frozen=True)
class SuperpowersHarnessAdapter(GenericHarnessAdapter):
    adapter_id: str = "superpowers"

    def supports(self, repo_path: Path) -> bool:
        return (repo_path / "hooks" / "hooks.json").exists() or (repo_path / "skills" / "using-superpowers").exists()


@dataclass
class OperationContext:
    builder: OperationBuilder
    policy: OperationPolicy
    adapters: list[OperationAdapter]

    def skill_slug_for_path(self, path: str) -> str | None:
        match = self.policy.skill_file_pattern.search(path)
        return match.group(1) if match else None

    def command_candidates(self, line: str, *, skill_slug: str | None) -> list[CommandCandidate]:
        candidates: list[CommandCandidate] = []
        for adapter in self.adapters:
            candidates.extend(adapter.command_candidates(line, skill_slug=skill_slug, policy=self.policy))
        return _dedupe_command_candidates(candidates)

    def state_paths(self, line: str) -> list[str]:
        paths: list[str] = []
        for adapter in self.adapters:
            for pattern in adapter.state_path_patterns(self.policy):
                for match in pattern.finditer(line):
                    value = next((group for group in match.groups() if group), match.group(0))
                    cleaned = value.strip("`")
                    if cleaned and not _looks_like_sentence(cleaned) and not _looks_like_shell_fragment(cleaned):
                        paths.append(cleaned)
        return _unique(paths)

    def hook_handler_path(self, handler_name: str) -> str | None:
        for adapter in self.adapters:
            for candidate in adapter.hook_handler_candidates(handler_name):
                if (self.builder.repo_path / candidate).exists():
                    return candidate.as_posix()
        return None


class OperationBuilder:
    def __init__(self, *, repo_id: str, repo_path: Path, run_id: str | None, commit_sha: str | None) -> None:
        self.repo_id = repo_id
        self.repo_path = repo_path
        self.run_id = run_id
        self.commit_sha = commit_sha
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: dict[str, dict[str, Any]] = {}
        self.chain_hints: list[dict[str, Any]] = []
        self.warnings: list[str] = []
        self.rejected_label_candidates: list[dict[str, Any]] = []

    def node(
        self,
        node_type: str,
        label: str,
        *,
        path: str | None = None,
        line_start: int | None = None,
        line_end: int | None = None,
        evidence_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        if node_type not in OPERATION_NODE_TYPES:
            raise ValueError(f"Unsupported operation node type: {node_type}")
        node_id = _stable_id("operation-node", self.repo_id, node_type, _normalized_key(label), path or "")
        existing = self.nodes.get(node_id)
        if existing is not None:
            if line_start is not None and (existing.get("line_start") is None or line_start < int(existing.get("line_start") or line_start)):
                existing["line_start"] = line_start
                existing["line_end"] = line_end
                existing["evidence_id"] = evidence_id or existing.get("evidence_id")
            existing["metadata"] = _merge_metadata(existing.get("metadata"), metadata)
            return node_id
        self.nodes[node_id] = {
            "id": node_id,
            "type": node_type,
            "label": label,
            "path": path,
            "line_start": line_start,
            "line_end": line_end,
            "evidence_id": evidence_id,
            "commit_sha": self.commit_sha,
            "metadata": metadata or {},
        }
        return node_id

    def edge(
        self,
        source: str,
        target: str,
        edge_type: str,
        *,
        label: str | None = None,
        path: str | None = None,
        line_start: int | None = None,
        line_end: int | None = None,
        evidence_id: str | None = None,
        detector_id: str,
        confidence: float = 1.0,
        metadata: dict[str, Any] | None = None,
        display_default: bool = True,
    ) -> str:
        if edge_type not in OPERATION_EDGE_TYPES:
            raise ValueError(f"Unsupported operation edge type: {edge_type}")
        edge_id = _stable_id("operation-edge", self.repo_id, source, edge_type, target, detector_id)
        existing = self.edges.get(edge_id)
        if existing is not None:
            existing["confidence"] = max(float(existing.get("confidence") or 0), confidence)
            existing["metadata"] = _merge_metadata(existing.get("metadata"), metadata)
            if evidence_id:
                evidence_ids = _unique([*existing.get("evidence_ids", []), str(evidence_id)])
                existing["evidence_ids"] = evidence_ids
                existing["evidence_id"] = existing.get("evidence_id") or evidence_id
            return edge_id
        evidence_ids = [evidence_id] if evidence_id else []
        self.edges[edge_id] = {
            "id": edge_id,
            "source": source,
            "target": target,
            "type": edge_type,
            "label": label or edge_type.lower().replace("_", " "),
            "path": path,
            "line_start": line_start,
            "line_end": line_end,
            "evidence_id": evidence_id,
            "evidence_ids": evidence_ids,
            "commit_sha": self.commit_sha,
            "detector_id": detector_id,
            "confidence": confidence,
            "display_default": display_default,
            "metadata": metadata or {},
        }
        return edge_id

    def evidence_id(self, path: str | None, line_start: int | None, line_end: int | None, snippet: str, kind: str) -> str | None:
        if not path or line_start is None:
            return None
        snippet_hash = hashlib.sha256(snippet.encode("utf-8")).hexdigest()
        material = f"{self.repo_id}\0{path}\0{line_start}\0{line_end or line_start}\0{snippet_hash}\0{self.commit_sha or ''}\0{kind}"
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]

    def add_chain_hint(self, label: str, summary: str, node_ids: list[str], edge_ids: list[str], *, detector_id: str) -> None:
        node_ids = [node_id for node_id in _unique(node_ids) if node_id in self.nodes]
        edge_ids = [edge_id for edge_id in _unique(edge_ids) if edge_id in self.edges]
        if len(node_ids) < 2 or not edge_ids:
            return
        self.chain_hints.append(
            {
                "id": _stable_id("operation-chain", self.repo_id, label, *node_ids, *edge_ids),
                "label": label,
                "summary": summary,
                "node_ids": node_ids,
                "edge_ids": edge_ids,
                "evidence_ids": _edge_evidence_ids(self.edges, edge_ids),
                "metadata": {"detector_id": detector_id},
            }
        )

    def reject_label_candidate(
        self,
        candidate: str,
        *,
        path: str | None,
        line_start: int | None,
        line_end: int | None,
        reason: str,
        detector_id: str,
    ) -> None:
        self.rejected_label_candidates.append(
            {
                "candidate": candidate,
                "path": path,
                "line_start": line_start,
                "line_end": line_end,
                "reason": reason,
                "detector_id": detector_id,
            }
        )

    def to_index(self, *, policy: OperationPolicy) -> dict[str, Any]:
        chains = _ranked_chains([*self.chain_hints, *_derive_command_runtime_chains(self.nodes, self.edges, self.repo_id)], self.nodes, self.edges)
        chains = chains[: policy.max_chains]
        flows = _operation_flows(chains, self.nodes, self.edges, self.repo_id)
        operations = _operation_dossier(flows, self.nodes, self.edges)
        if chains:
            kept_node_ids = {str(node_id) for chain in chains for node_id in chain.get("node_ids", [])}
            kept_edge_ids = {str(edge_id) for chain in chains for edge_id in chain.get("edge_ids", [])}
            node_values = [node for node_id, node in self.nodes.items() if node_id in kept_node_ids]
            edge_values = [edge for edge_id, edge in self.edges.items() if edge_id in kept_edge_ids]
        else:
            node_values = list(self.nodes.values())
            edge_values = list(self.edges.values())
        node_list = sorted(node_values, key=lambda item: (_node_rank(str(item["type"])), str(item["label"])))
        edge_list = sorted(edge_values, key=lambda item: (_edge_rank(str(item["type"])), str(item["label"])))
        summary = operation_summary({"nodes": node_list, "edges": edge_list, "chains": chains})
        quality = _operation_quality(operations, node_list, edge_list)
        if self.rejected_label_candidates:
            quality["rejected_label_candidate_count"] = len(self.rejected_label_candidates)
            quality["rejected_label_candidates"] = self.rejected_label_candidates[: policy.max_rejected_label_candidates]
        return {
            "schema_version": 1,
            "repo_id": self.repo_id,
            "run_id": self.run_id,
            "commit_sha": self.commit_sha,
            "summary": summary,
            "nodes": node_list,
            "edges": edge_list,
            "chains": chains,
            "flows": flows,
            "operations": operations,
            "quality": quality,
            "warnings": self.warnings,
        }


@dataclass(frozen=True)
class SkillPromptAgentDispatchDetector:
    detector_id: str = "skill_file.subagent_dispatch"

    def detect(self, context: OperationContext) -> None:
        builder = context.builder
        for skill_file in _skill_files(builder.repo_path):
            rel_path = _relative(skill_file, builder.repo_path)
            skill_slug = context.skill_slug_for_path(rel_path)
            if not skill_slug:
                continue
            lines = _read_lines(skill_file)
            if not lines:
                continue
            skill_node = _skill_node(context, rel_path, skill_slug, lines, detector_id="skill_file.structure")
            prompt_nodes: dict[str, str] = {}
            agent_nodes: dict[str, str] = {}
            edge_ids: list[str] = []
            for line_no, line in enumerate(lines, start=1):
                for prompt_rel in _prompt_templates_from_line(line, context.policy):
                    prompt_template_path = _normalize_child_path(rel_path, prompt_rel)
                    if prompt_template_path not in prompt_nodes:
                        prompt_nodes[prompt_template_path] = _prompt_template_node(context, prompt_template_path, fallback_line=line_no)
                dispatch_match = context.policy.subagent_dispatch_pattern.search(line)
                if not dispatch_match:
                    continue
                role_name = _clean_role_name(dispatch_match.group(1))
                if not role_name:
                    continue
                if not _is_high_quality_role_name(role_name, context.policy):
                    builder.reject_label_candidate(
                        role_name,
                        path=rel_path,
                        line_start=line_no,
                        line_end=line_no,
                        reason="low_information_agent_role_label",
                        detector_id=self.detector_id,
                    )
                    continue
                evidence = builder.evidence_id(rel_path, line_no, line_no, line, "agent_dispatch")
                agent_node = agent_nodes.setdefault(
                    role_name,
                    builder.node(
                        "AgentRole",
                        _titleish(role_name),
                        path=rel_path,
                        line_start=line_no,
                        line_end=line_no,
                        evidence_id=evidence,
                        metadata={"detector_id": self.detector_id, "adapter_ids": [adapter.adapter_id for adapter in context.adapters]},
                    ),
                )
                edge_ids.append(
                    builder.edge(
                        skill_node,
                        agent_node,
                        "DISPATCHES",
                        path=rel_path,
                        line_start=line_no,
                        line_end=line_no,
                        evidence_id=evidence,
                        detector_id=self.detector_id,
                        confidence=0.95,
                        metadata={"line": line.strip()},
                    )
                )
                prompt_path = _first_prompt_path(line, rel_path, context.policy)
                if prompt_path and prompt_path in prompt_nodes:
                    edge_ids.append(
                        builder.edge(
                            agent_node,
                            prompt_nodes[prompt_path],
                            "USES_PROMPT_TEMPLATE",
                            path=rel_path,
                            line_start=line_no,
                            line_end=line_no,
                            evidence_id=evidence,
                            detector_id="skill_file.subagent_prompt_reference",
                            confidence=0.95,
                            metadata={"prompt_path": prompt_path},
                        )
                    )
            if agent_nodes:
                builder.add_chain_hint(
                    f"{_titleish(skill_slug)} subagent dispatch",
                    "Skill documentation explicitly dispatches subagent roles and references bounded prompt templates.",
                    [skill_node, *agent_nodes.values(), *prompt_nodes.values()],
                    edge_ids,
                    detector_id=self.detector_id,
                )


@dataclass(frozen=True)
class AgentSkillInvocationDetector:
    detector_id: str = "prompt_template.agent_skill_invocation"

    def detect(self, context: OperationContext) -> None:
        builder = context.builder
        skill_by_slug = _skill_nodes_by_slug(context)
        if not skill_by_slug:
            return
        for skill_file in _skill_files(builder.repo_path):
            rel_path = _relative(skill_file, builder.repo_path)
            skill_slug = context.skill_slug_for_path(rel_path)
            if not skill_slug:
                continue
            lines = _read_lines(skill_file)
            if not lines:
                continue
            source_skill_node = _skill_node(context, rel_path, skill_slug, lines, detector_id="agent_skill_invocation.source_skill")
            for line_no, line in enumerate(lines, start=1):
                dispatch_match = context.policy.subagent_dispatch_pattern.search(line)
                if not dispatch_match:
                    continue
                role_name = _clean_role_name(dispatch_match.group(1))
                if not role_name or not _is_high_quality_role_name(role_name, context.policy):
                    continue
                prompt_path = _first_prompt_path(line, rel_path, context.policy)
                if not prompt_path:
                    continue
                prompt_lines = _read_lines(builder.repo_path / prompt_path)
                if not prompt_lines:
                    continue
                dispatch_evidence = builder.evidence_id(rel_path, line_no, line_no, line, "agent_dispatch")
                agent_node = builder.node(
                    "AgentRole",
                    _titleish(role_name),
                    path=rel_path,
                    line_start=line_no,
                    line_end=line_no,
                    evidence_id=dispatch_evidence,
                    metadata={"detector_id": self.detector_id, "prompt_path": prompt_path},
                )
                dispatch_edge = _find_edge_id(builder, source_skill_node, agent_node, "DISPATCHES") or builder.edge(
                    source_skill_node,
                    agent_node,
                    "DISPATCHES",
                    path=rel_path,
                    line_start=line_no,
                    line_end=line_no,
                    evidence_id=dispatch_evidence,
                    detector_id="skill_file.subagent_dispatch",
                    confidence=0.95,
                    metadata={"line": line.strip()},
                )
                edge_ids = [dispatch_edge]
                node_ids = [source_skill_node, agent_node]
                for prompt_line_no, prompt_line in enumerate(prompt_lines, start=1):
                    for target_slug in _skill_invocations_from_line(prompt_line, context.policy):
                        target = skill_by_slug.get(target_slug)
                        if not target:
                            continue
                        target_node, _target_rel_path = target
                        evidence = builder.evidence_id(prompt_path, prompt_line_no, prompt_line_no, prompt_line, "skill_invocation")
                        edge_ids.append(
                            builder.edge(
                                agent_node,
                                target_node,
                                "INVOKES_SKILL",
                                path=prompt_path,
                                line_start=prompt_line_no,
                                line_end=prompt_line_no,
                                evidence_id=evidence,
                                detector_id=self.detector_id,
                                confidence=0.86,
                                metadata={"line": prompt_line.strip(), "target_skill": target_slug},
                            )
                        )
                        node_ids.append(target_node)
                    handoff = context.policy.agent_handoff_pattern.search(prompt_line)
                    if handoff:
                        target_role = _clean_role_name(handoff.group(1))
                        if target_role and _is_high_quality_role_name(target_role, context.policy):
                            evidence = builder.evidence_id(prompt_path, prompt_line_no, prompt_line_no, prompt_line, "agent_handoff")
                            target_agent = builder.node(
                                "AgentRole",
                                _titleish(target_role),
                                path=prompt_path,
                                line_start=prompt_line_no,
                                line_end=prompt_line_no,
                                evidence_id=evidence,
                                metadata={"detector_id": self.detector_id},
                            )
                            edge_ids.append(
                                builder.edge(
                                    agent_node,
                                    target_agent,
                                    "HANDOFFS_TO_AGENT",
                                    path=prompt_path,
                                    line_start=prompt_line_no,
                                    line_end=prompt_line_no,
                                    evidence_id=evidence,
                                    detector_id=self.detector_id,
                                    confidence=0.72,
                                    metadata={"line": prompt_line.strip()},
                                )
                            )
                            node_ids.append(target_agent)
                if len(edge_ids) > 1:
                    builder.add_chain_hint(
                        f"{_titleish(skill_slug)} recursive agent path",
                        "Prompt templates invoke skills or hand off to agents, creating recursive operation behavior.",
                        node_ids,
                        edge_ids,
                        detector_id=self.detector_id,
                    )


@dataclass(frozen=True)
class HookRegistryDetector:
    detector_id: str = "hook_registry.json"

    def detect(self, context: OperationContext) -> None:
        builder = context.builder
        for json_file in sorted(builder.repo_path.rglob("*.json")):
            if ".git" in json_file.parts:
                continue
            rel_path = _relative(json_file, builder.repo_path)
            if not _is_hook_or_plugin_path(rel_path):
                continue
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            hooks = data.get("hooks") if isinstance(data, dict) else None
            if not isinstance(hooks, dict):
                continue
            raw_lines = _read_lines(json_file)
            for event_name, registrations in hooks.items():
                if not isinstance(event_name, str):
                    continue
                event_line = _find_line(raw_lines, event_name) or 1
                event_ev = builder.evidence_id(rel_path, event_line, event_line, _line_at(raw_lines, event_line), "hook_event")
                event_node = builder.node(
                    "HookEvent",
                    event_name,
                    path=rel_path,
                    line_start=event_line,
                    line_end=event_line,
                    evidence_id=event_ev,
                    metadata={"detector_id": self.detector_id},
                )
                for command in _extract_hook_commands(registrations):
                    handler_name = _handler_name_from_command(command)
                    if not handler_name:
                        continue
                    command_line = _find_line(raw_lines, command) or event_line
                    handler_path = context.hook_handler_path(handler_name)
                    handler_ev = builder.evidence_id(rel_path, command_line, command_line, _line_at(raw_lines, command_line), "hook_handler")
                    handler_node = builder.node(
                        "HookHandler",
                        handler_name,
                        path=handler_path or rel_path,
                        line_start=1 if handler_path else command_line,
                        line_end=None if handler_path else command_line,
                        evidence_id=handler_ev,
                        metadata={"detector_id": "hook_registry.command", "command": command},
                    )
                    edge_ids = [
                        builder.edge(
                            event_node,
                            handler_node,
                            "REGISTERS",
                            path=rel_path,
                            line_start=command_line,
                            line_end=command_line,
                            evidence_id=handler_ev,
                            detector_id="hook_registry.command",
                            confidence=1.0,
                            metadata={"command": command},
                        ),
                        builder.edge(
                            handler_node,
                            event_node,
                            "HANDLES_EVENT",
                            path=rel_path,
                            line_start=command_line,
                            line_end=command_line,
                            evidence_id=handler_ev,
                            detector_id="hook_registry.command",
                            confidence=1.0,
                            metadata={"command": command},
                            display_default=False,
                        ),
                    ]
                    injected = _skills_injected_by_hook(context, handler_path) if handler_path else []
                    for skill_node, evidence, line_no in injected:
                        edge_ids.append(
                            builder.edge(
                                handler_node,
                                skill_node,
                                "INJECTS_CONTEXT",
                                path=handler_path,
                                line_start=line_no,
                                line_end=line_no,
                                evidence_id=evidence,
                                detector_id="hook_handler.context_injection",
                                confidence=0.95,
                            )
                        )
                    if injected:
                        builder.add_chain_hint(
                            f"{event_name} context injection",
                            "Hook registry wires a runtime event to a handler that injects skill or instruction context.",
                            [event_node, handler_node, *[node for node, _, _ in injected]],
                            edge_ids,
                            detector_id=self.detector_id,
                        )


@dataclass(frozen=True)
class RuntimeStateDetector:
    detector_id: str = "skill_file.runtime_state"

    def detect(self, context: OperationContext) -> None:
        builder = context.builder
        for skill_file in _skill_files(builder.repo_path):
            rel_path = _relative(skill_file, builder.repo_path)
            skill_slug = context.skill_slug_for_path(rel_path)
            if not skill_slug:
                continue
            lines = _read_lines(skill_file)
            if not lines:
                continue
            lowered_text = "\n".join(lines).lower()
            if not _has_runtime_anchor(lowered_text, context):
                continue
            skill_node = _skill_node(context, rel_path, skill_slug, lines, detector_id="runtime_skill.structure")
            command_nodes: dict[str, str] = {}
            runtime_node: str | None = None
            runtime_evidence: tuple[int, str, str | None] | None = None
            worker_nodes: dict[str, str] = {}
            state_nodes: dict[str, str] = {}
            edge_ids: list[str] = []

            def ensure_runtime_node(
                line_no: int,
                line_text: str,
                *,
                current_rel_path: str = rel_path,
                current_skill_slug: str = skill_slug,
            ) -> str:
                nonlocal runtime_node, runtime_evidence
                if runtime_node is None:
                    runtime_node = _runtime_node(context, current_rel_path, current_skill_slug, line_no, line_text)
                    runtime_evidence = (
                        line_no,
                        line_text,
                        builder.evidence_id(current_rel_path, line_no, line_no, line_text, "runtime_operation"),
                    )
                return runtime_node

            for line_no, line in enumerate(lines, start=1):
                lower = line.lower()
                commands = context.command_candidates(line, skill_slug=skill_slug)
                for command in commands:
                    evidence = builder.evidence_id(rel_path, line_no, line_no, line, "command")
                    command_node = command_nodes.setdefault(
                        command.name,
                        builder.node(
                            "Command",
                            command.name,
                            path=rel_path,
                            line_start=line_no,
                            line_end=line_no,
                            evidence_id=evidence,
                            metadata={"detector_id": "runtime_skill.command", "candidate_reason": command.reason},
                        ),
                    )
                    edge_ids.append(
                        builder.edge(
                            command_node,
                            skill_node,
                            "ACTIVATES",
                            path=rel_path,
                            line_start=line_no,
                            line_end=line_no,
                            evidence_id=evidence,
                            detector_id="runtime_skill.command_activates_skill",
                            confidence=command.confidence,
                            metadata={"candidate_reason": command.reason},
                        )
                    )
                    if _has_any(lower, context.policy.launch_terms | context.policy.runtime_terms):
                        runtime_node = ensure_runtime_node(line_no, line)
                        edge_ids.append(
                            builder.edge(
                                command_node,
                                runtime_node,
                                "LAUNCHES",
                                path=rel_path,
                                line_start=line_no,
                                line_end=line_no,
                                evidence_id=evidence,
                                detector_id="runtime_skill.command_launches_runtime",
                                confidence=min(0.9, command.confidence),
                        )
                    )
                if _has_worker_runtime_line(lower, context.policy):
                    runtime_node = ensure_runtime_node(line_no, line)
                    role_label = _worker_label_from_line(line)
                    evidence = builder.evidence_id(rel_path, line_no, line_no, line, "agent_role")
                    worker_node = worker_nodes.setdefault(
                        role_label,
                        builder.node(
                            "AgentRole",
                            role_label,
                            path=rel_path,
                            line_start=line_no,
                            line_end=line_no,
                            evidence_id=evidence,
                            metadata={"detector_id": "runtime_skill.worker_role"},
                        ),
                    )
                    edge_ids.append(
                        builder.edge(
                            runtime_node,
                            worker_node,
                            "SPAWNS",
                            path=rel_path,
                            line_start=line_no,
                            line_end=line_no,
                            evidence_id=evidence,
                            detector_id="runtime_skill.runtime_spawns_worker",
                            confidence=0.72,
                        )
                    )
                for state_path in context.state_paths(line):
                    runtime_node = ensure_runtime_node(line_no, line)
                    evidence = builder.evidence_id(rel_path, line_no, line_no, line, "state_store")
                    state_node = state_nodes.setdefault(
                        state_path,
                        builder.node(
                            "StateStore",
                            state_path,
                            path=rel_path,
                            line_start=line_no,
                            line_end=line_no,
                            evidence_id=evidence,
                            metadata={"detector_id": "runtime_skill.state_path"},
                        ),
                    )
                    relation = "WRITES_STATE" if _has_any(lower, context.policy.write_state_terms) else "READS_STATE"
                    edge_ids.append(
                        builder.edge(
                            runtime_node,
                            state_node,
                            relation,
                            path=rel_path,
                            line_start=line_no,
                            line_end=line_no,
                            evidence_id=evidence,
                            detector_id="runtime_skill.state_path",
                            confidence=0.82,
                        )
                    )
            if runtime_node and (command_nodes or worker_nodes or state_nodes):
                runtime_line_no, runtime_line, runtime_evidence_id = runtime_evidence or (
                    1,
                    lines[0],
                    builder.evidence_id(rel_path, 1, 1, lines[0], "runtime_operation"),
                )
                edge_ids.append(
                    builder.edge(
                        skill_node,
                        runtime_node,
                        "IMPLEMENTS",
                        path=rel_path,
                        line_start=runtime_line_no,
                        line_end=runtime_line_no,
                        evidence_id=runtime_evidence_id,
                        detector_id="runtime_skill.skill_implements_runtime",
                        confidence=0.86,
                        metadata={"runtime_line": runtime_line.strip()[:180]},
                    )
                )
                builder.add_chain_hint(
                    f"{_titleish(skill_slug)} runtime path",
                    "Skill docs connect activation surfaces, runtime behavior, agent roles, or durable state paths.",
                    [
                        *command_nodes.values(),
                        skill_node,
                        runtime_node,
                        *list(worker_nodes.values())[: context.policy.max_agent_nodes_per_chain],
                        *list(state_nodes.values())[: context.policy.max_state_nodes_per_chain],
                    ],
                    edge_ids,
                    detector_id=self.detector_id,
                )


@dataclass(frozen=True)
class KeywordRoutingDetector:
    detector_id: str = "keyword_hook.routing"

    def detect(self, context: OperationContext) -> None:
        builder = context.builder
        for source_file in sorted(builder.repo_path.rglob("*")):
            if source_file.is_dir() or ".git" in source_file.parts:
                continue
            rel_path = _relative(source_file, builder.repo_path)
            if source_file.suffix.lower() not in {".ts", ".tsx", ".js", ".mjs", ".cjs", ".md"}:
                continue
            if "keyword" not in source_file.name.lower() and PurePosixPath(rel_path).name not in {"AGENTS.md", "CLAUDE.md", "GEMINI.md"}:
                continue
            lines = _read_lines(source_file)
            event_line = _first_matching_line(lines, context.policy.hook_events)
            if event_line is None:
                continue
            event_name = _first_hook_event_name(lines[event_line - 1], context.policy) or "UserPromptSubmit"
            evidence = builder.evidence_id(rel_path, event_line, event_line, lines[event_line - 1], "hook_event")
            event_node = builder.node(
                "HookEvent",
                event_name,
                path=rel_path,
                line_start=event_line,
                line_end=event_line,
                evidence_id=evidence,
                metadata={"detector_id": "keyword_hook.event_reference"},
            )
            handler_label = PurePosixPath(rel_path).stem
            handler_node = builder.node(
                "HookHandler",
                handler_label,
                path=rel_path,
                line_start=1,
                line_end=min(len(lines), 20),
                evidence_id=evidence,
                metadata={"detector_id": "keyword_hook.handler"},
            )
            edge_ids = [
                builder.edge(
                    event_node,
                    handler_node,
                    "REGISTERS",
                    path=rel_path,
                    line_start=event_line,
                    line_end=event_line,
                    evidence_id=evidence,
                    detector_id="keyword_hook.event_reference",
                    confidence=0.72,
                )
            ]
            for line_no, line in enumerate(lines, start=1):
                lower = line.lower()
                if not _has_any(lower, {"route", "activate", "skill", "workflow", "keyword"}):
                    continue
                for command in context.command_candidates(line, skill_slug=None):
                    command_ev = builder.evidence_id(rel_path, line_no, line_no, line, "keyword_route")
                    command_node = builder.node(
                        "Command",
                        command.name,
                        path=rel_path,
                        line_start=line_no,
                        line_end=line_no,
                        evidence_id=command_ev,
                        metadata={"detector_id": "keyword_hook.command_route", "candidate_reason": command.reason},
                    )
                    edge_ids.append(
                        builder.edge(
                            handler_node,
                            command_node,
                            "ROUTES_KEYWORD_TO",
                            path=rel_path,
                            line_start=line_no,
                            line_end=line_no,
                            evidence_id=command_ev,
                            detector_id="keyword_hook.command_route",
                            confidence=0.7,
                        )
                    )
            if len(edge_ids) > 1:
                builder.add_chain_hint(
                    f"{handler_label} keyword routing",
                    "Hook-side keyword routing connects prompt events to command or workflow activation surfaces.",
                    [event_node, handler_node],
                    edge_ids,
                    detector_id=self.detector_id,
                )


DEFAULT_ADAPTERS: tuple[OperationAdapter, ...] = (
    OmxHarnessAdapter(),
    SuperpowersHarnessAdapter(),
    GenericHarnessAdapter(),
)

DEFAULT_DETECTORS: tuple[OperationDetector, ...] = (
    SkillPromptAgentDispatchDetector(),
    AgentSkillInvocationDetector(),
    HookRegistryDetector(),
    RuntimeStateDetector(),
    KeywordRoutingDetector(),
)


def build_operation_index(
    repo_id: str,
    repo_path: Path,
    *,
    entity_index: dict[str, Any] | None = None,
    file_index: dict[str, Any] | None = None,
    run_id: str | None = None,
    policy: OperationPolicy | None = None,
    detectors: tuple[OperationDetector, ...] = DEFAULT_DETECTORS,
    adapters: tuple[OperationAdapter, ...] = DEFAULT_ADAPTERS,
) -> dict[str, Any]:
    root = repo_path.expanduser().resolve()
    active_policy = policy or OperationPolicy()
    active_adapters = [adapter for adapter in adapters if adapter.supports(root)]
    if not active_adapters:
        active_adapters = [GenericHarnessAdapter()]
    builder = OperationBuilder(repo_id=repo_id, repo_path=root, run_id=run_id, commit_sha=current_commit_sha(root))
    context = OperationContext(builder=builder, policy=active_policy, adapters=active_adapters)
    for detector in detectors:
        detector.detect(context)
    index = builder.to_index(policy=active_policy)
    index["inputs"] = {
        "entity_count": int(entity_index.get("entity_count", 0)) if isinstance(entity_index, dict) else 0,
        "file_count": int(file_index.get("file_count", 0)) if isinstance(file_index, dict) else 0,
        "adapter_ids": [adapter.adapter_id for adapter in active_adapters],
        "detector_ids": [detector.detector_id for detector in detectors],
    }
    return index


def operation_summary(operation_index: dict[str, Any]) -> dict[str, Any]:
    nodes = [node for node in operation_index.get("nodes", []) if isinstance(node, dict)]
    edges = [edge for edge in operation_index.get("edges", []) if isinstance(edge, dict)]
    node_counts = Counter(str(node.get("type") or "Unknown") for node in nodes)
    edge_counts = Counter(str(edge.get("type") or "UNKNOWN") for edge in edges)
    evidence_edges = [edge for edge in edges if edge.get("evidence_id") or edge.get("evidence_ids")]
    return {
        "node_count": len(nodes),
        "edge_count": len(edges),
        "chain_count": len([chain for chain in operation_index.get("chains", []) if isinstance(chain, dict)]),
        "node_types": dict(sorted(node_counts.items())),
        "edge_types": dict(sorted(edge_counts.items())),
        "evidence_edge_coverage": round(len(evidence_edges) / len(edges), 3) if edges else 0,
    }


def current_commit_sha(repo_path: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_path,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    sha = result.stdout.strip()
    return sha if result.returncode == 0 and sha else None


def _skill_files(repo_path: Path) -> list[Path]:
    return [path for path in sorted(repo_path.rglob("SKILL.md")) if ".git" not in path.parts]


def _skill_node(context: OperationContext, path: str, skill_slug: str, lines: list[str], *, detector_id: str) -> str:
    end_line = min(len(lines), 12)
    evidence = context.builder.evidence_id(path, 1, end_line, "\n".join(lines[:end_line]), "skill")
    return context.builder.node(
        "Skill",
        _titleish(skill_slug),
        path=path,
        line_start=1,
        line_end=end_line,
        evidence_id=evidence,
        metadata={"detector_id": detector_id, "slug": skill_slug},
    )


def _prompt_template_node(context: OperationContext, prompt_path: str, *, fallback_line: int) -> str:
    prompt_file = context.builder.repo_path / prompt_path
    lines = _read_lines(prompt_file)
    line_start = 1 if lines else fallback_line
    line_end = min(len(lines), 20) if lines else fallback_line
    evidence = context.builder.evidence_id(prompt_path, line_start, line_end, "\n".join(lines[:line_end]) if lines else prompt_path, "prompt_template")
    return context.builder.node(
        "PromptTemplate",
        PurePosixPath(prompt_path).name,
        path=prompt_path,
        line_start=line_start,
        line_end=line_end,
        evidence_id=evidence,
        metadata={"detector_id": "skill_file.prompt_template"},
    )


def _runtime_node(context: OperationContext, path: str, skill_slug: str, line_no: int, line: str) -> str:
    evidence = context.builder.evidence_id(path, line_no, line_no, line, "runtime_operation")
    return context.builder.node(
        "RuntimeOperation",
        f"{skill_slug.replace('-', ' ')} runtime",
        path=path,
        line_start=line_no,
        line_end=line_no,
        evidence_id=evidence,
        metadata={"detector_id": "runtime_skill.runtime_terms"},
    )


def _skills_injected_by_hook(context: OperationContext, handler_path: str) -> list[tuple[str, str | None, int]]:
    lines = _read_lines(context.builder.repo_path / handler_path)
    result: list[tuple[str, str | None, int]] = []
    for line_no, line in enumerate(lines, start=1):
        for match in re.finditer(r"skills/([^/]+)/SKILL\.md", line):
            skill_slug = match.group(1)
            skill_path = f"skills/{skill_slug}/SKILL.md"
            evidence = context.builder.evidence_id(handler_path, line_no, line_no, line, "context_injection")
            node = context.builder.node(
                "Skill",
                _titleish(skill_slug),
                path=skill_path,
                line_start=1,
                line_end=None,
                evidence_id=evidence,
                metadata={"detector_id": "hook_handler.skill_reference"},
            )
            result.append((node, evidence, line_no))
    return result


def _skill_nodes_by_slug(context: OperationContext) -> dict[str, tuple[str, str]]:
    result: dict[str, tuple[str, str]] = {}
    for skill_file in _skill_files(context.builder.repo_path):
        rel_path = _relative(skill_file, context.builder.repo_path)
        slug = context.skill_slug_for_path(rel_path)
        if not slug:
            continue
        lines = _read_lines(skill_file)
        if not lines:
            continue
        result[slug] = (
            _skill_node(context, rel_path, slug, lines, detector_id="agent_skill_invocation.target_skill"),
            rel_path,
        )
    return result


def _skill_invocations_from_line(line: str, policy: OperationPolicy) -> list[str]:
    slugs: list[str] = []
    for match in policy.skill_invocation_pattern.finditer(line):
        slug = _skill_slug_from_command(match.group(1))
        if slug:
            slugs.append(slug)
    return _unique(slugs)


def _skill_slug_from_command(command: str) -> str | None:
    normalized = command.strip().strip("`'\"")
    if normalized.startswith("$"):
        return normalized[1:] or None
    if not normalized.startswith("/"):
        return None
    value = normalized.lstrip("/")
    if ":" in value:
        value = value.rsplit(":", 1)[-1]
    return value or None


def _find_edge_id(builder: OperationBuilder, source: str, target: str, edge_type: str) -> str | None:
    for edge_id, edge in builder.edges.items():
        if edge.get("source") == source and edge.get("target") == target and edge.get("type") == edge_type:
            return edge_id
    return None


def _derive_command_runtime_chains(nodes: dict[str, dict[str, Any]], edges: dict[str, dict[str, Any]], repo_id: str) -> list[dict[str, Any]]:
    by_source: dict[str, list[dict[str, Any]]] = {}
    for edge in edges.values():
        by_source.setdefault(str(edge["source"]), []).append(edge)
    chains: list[dict[str, Any]] = []
    for command_id, command in nodes.items():
        if command.get("type") != "Command":
            continue
        command_edges = by_source.get(command_id, [])
        launched = [edge for edge in command_edges if edge.get("type") == "LAUNCHES"]
        activated = [edge for edge in command_edges if edge.get("type") == "ACTIVATES"]
        for launch in launched:
            runtime_id = str(launch["target"])
            runtime_edges = by_source.get(runtime_id, [])
            next_edges = _representative_runtime_edges(runtime_edges)
            edge_ids = [str(edge["id"]) for edge in [*activated, launch, *next_edges]]
            node_ids = [command_id, *[str(edge["target"]) for edge in activated], runtime_id, *[str(edge["target"]) for edge in next_edges]]
            chains.append(
                {
                    "id": _stable_id("operation-chain", repo_id, "command-runtime", *node_ids, *edge_ids),
                    "label": f"{command.get('label')} runtime chain",
                    "summary": "Command activation is connected to runtime behavior, agent roles, or state stores.",
                    "node_ids": _unique(node_ids),
                    "edge_ids": _unique(edge_ids),
                    "evidence_ids": _edge_evidence_ids(edges, edge_ids),
                    "metadata": {"detector_id": "derived.command_runtime"},
                }
            )
    return chains


def _ranked_chains(chains: list[dict[str, Any]], nodes: dict[str, dict[str, Any]], edges: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    best_by_label: dict[str, dict[str, Any]] = {}
    for chain in chains:
        node_key = tuple(str(node_id) for node_id in chain.get("node_ids", []) if node_id)
        if not node_key:
            continue
        score = _chain_score(chain, nodes, edges)
        chain["score"] = round(score, 3)
        metadata_obj = chain.get("metadata")
        metadata: dict[str, Any] = dict(metadata_obj) if isinstance(metadata_obj, dict) else {}
        chain["metadata"] = {**metadata, "score_basis": "confidence + relation specificity + lane coverage"}
        label_key = _normalized_key(str(chain.get("label") or ""))
        previous = best_by_label.get(label_key)
        if previous is None or float(chain.get("score") or 0) > float(previous.get("score") or 0):
            best_by_label[label_key] = chain
    result = list(best_by_label.values())
    return sorted(result, key=lambda item: (-float(item.get("score") or 0), str(item.get("label") or "")))


def _operation_flows(
    chains: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
    edges: dict[str, dict[str, Any]],
    repo_id: str,
) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for chain in chains:
        key = _flow_group_key(chain, nodes)
        if key:
            grouped[key].append(chain)

    flows = [_flow_from_chains(repo_id, group, nodes, edges) for group in grouped.values()]
    return sorted(flows, key=lambda item: (-float(item.get("rank") or 0), str(item.get("label") or "")))


def _flow_group_key(chain: dict[str, Any], nodes: dict[str, dict[str, Any]]) -> str | None:
    chain_nodes = [nodes[str(node_id)] for node_id in chain.get("node_ids", []) if str(node_id) in nodes]
    capability_ids = [str(node["id"]) for node in chain_nodes if node.get("type") in CAPABILITY_NODE_TYPES]
    if capability_ids:
        return f"capability:{capability_ids[0]}"
    runtime_ids = [str(node["id"]) for node in chain_nodes if node.get("type") in RUNTIME_NODE_TYPES]
    if runtime_ids:
        return f"runtime:{runtime_ids[0]}"
    entry_ids = [str(node["id"]) for node in chain_nodes if node.get("type") in ENTRY_NODE_TYPES]
    if entry_ids:
        return f"entry:{entry_ids[0]}"
    label = str(chain.get("label") or "")
    return f"label:{_normalized_key(label)}" if label else None


def _flow_from_chains(
    repo_id: str,
    chains: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
    edges: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    edge_ids = _unique([str(edge_id) for chain in chains for edge_id in chain.get("edge_ids", [])])
    node_ids = _unique([str(node_id) for chain in chains for node_id in chain.get("node_ids", [])])
    flow_edges = [edges[edge_id] for edge_id in edge_ids if edge_id in edges]
    flow_nodes = [nodes[node_id] for node_id in node_ids if node_id in nodes]
    entry_ids = _flow_lane_node_ids(flow_nodes, ENTRY_NODE_TYPES)
    capability_ids = _flow_lane_node_ids(flow_nodes, CAPABILITY_NODE_TYPES)
    runtime_ids = _flow_lane_node_ids(flow_nodes, RUNTIME_NODE_TYPES)
    agent_state_ids = _flow_lane_node_ids(flow_nodes, AGENT_STATE_NODE_TYPES)
    primary = _primary_flow_node(capability_ids, runtime_ids, entry_ids, nodes)
    primary_label = str(primary.get("label") or "Operation") if primary else "Operation"
    flow_label = f"{primary_label} operation" if not primary_label.lower().endswith("operation") else primary_label
    evidence_ids = _unique(
        [
            *[str(evidence_id) for chain in chains for evidence_id in chain.get("evidence_ids", []) if evidence_id],
            *_edge_evidence_ids(edges, edge_ids),
            *[str(node.get("evidence_id")) for node in flow_nodes if node.get("evidence_id")],
        ]
    )
    confidence = _average_confidence(flow_edges)
    warnings = _flow_warnings(entry_ids, capability_ids, runtime_ids, agent_state_ids)
    rank = _flow_rank(chains, flow_edges, entry_ids, capability_ids, runtime_ids, agent_state_ids, evidence_ids)
    activation_aliases = [_flow_node_summary(nodes[node_id]) for node_id in entry_ids if node_id in nodes]
    return {
        "id": _stable_id("operation-flow", repo_id, *sorted(node_ids), *sorted(edge_ids)),
        "label": flow_label,
        "summary": _flow_summary(entry_ids, capability_ids, runtime_ids, agent_state_ids, nodes),
        "entry_node_ids": entry_ids,
        "capability_node_ids": capability_ids,
        "runtime_node_ids": runtime_ids,
        "agent_state_node_ids": agent_state_ids,
        "node_ids": _flow_ordered_node_ids(entry_ids, capability_ids, runtime_ids, agent_state_ids),
        "edge_ids": edge_ids,
        "activation_aliases": activation_aliases,
        "evidence_ids": evidence_ids,
        "confidence": round(confidence, 3),
        "rank": round(rank, 3),
        "warnings": warnings,
    }


def _flow_lane_node_ids(flow_nodes: list[dict[str, Any]], node_types: set[str]) -> list[str]:
    lane_nodes = [node for node in flow_nodes if str(node.get("type") or "") in node_types]
    return [str(node["id"]) for node in sorted(lane_nodes, key=lambda item: (_node_rank(str(item.get("type") or "")), str(item.get("label") or "")))]


def _primary_flow_node(
    capability_ids: list[str],
    runtime_ids: list[str],
    entry_ids: list[str],
    nodes: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    for node_id in [*capability_ids, *runtime_ids, *entry_ids]:
        if node_id in nodes:
            return nodes[node_id]
    return None


def _flow_node_summary(node: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(node.get("id") or ""),
        "type": str(node.get("type") or ""),
        "label": str(node.get("label") or ""),
        "path": node.get("path"),
        "line_start": node.get("line_start"),
        "line_end": node.get("line_end"),
        "evidence_id": node.get("evidence_id"),
    }


def _average_confidence(flow_edges: list[dict[str, Any]]) -> float:
    if not flow_edges:
        return 0
    return sum(float(edge.get("confidence") or 0) for edge in flow_edges) / len(flow_edges)


def _flow_warnings(entry_ids: list[str], capability_ids: list[str], runtime_ids: list[str], agent_state_ids: list[str]) -> list[str]:
    warnings: list[str] = []
    if not entry_ids:
        warnings.append("No activation surface was detected for this flow.")
    if not capability_ids:
        warnings.append("No skill or workflow capability was detected for this flow.")
    if not runtime_ids:
        warnings.append("No runtime or hook handler was detected for this flow.")
    if not agent_state_ids:
        warnings.append("No agent, prompt template, or state store was detected for this flow.")
    return warnings


def _flow_rank(
    chains: list[dict[str, Any]],
    flow_edges: list[dict[str, Any]],
    entry_ids: list[str],
    capability_ids: list[str],
    runtime_ids: list[str],
    agent_state_ids: list[str],
    evidence_ids: list[str],
) -> float:
    max_chain_score = max((float(chain.get("score") or 0) for chain in chains), default=0)
    lane_coverage = sum(1 for lane in (entry_ids, capability_ids, runtime_ids, agent_state_ids) if lane)
    relation_specificity = sum(_edge_specificity(str(edge.get("type") or "")) for edge in flow_edges)
    relation_specificity = min(12.0, relation_specificity)
    evidence_bonus = min(4.0, len(evidence_ids) * 0.12)
    alias_bonus = min(2.0, max(0, len(entry_ids) - 1) * 0.4)
    return max_chain_score + lane_coverage * 3.0 + relation_specificity + evidence_bonus + alias_bonus


def _flow_summary(
    entry_ids: list[str],
    capability_ids: list[str],
    runtime_ids: list[str],
    agent_state_ids: list[str],
    nodes: dict[str, dict[str, Any]],
) -> str:
    parts: list[str] = []
    if entry_ids:
        parts.append(f"starts at {_joined_labels(entry_ids, nodes)}")
    if capability_ids:
        parts.append(f"enters {_joined_labels(capability_ids, nodes)}")
    if runtime_ids:
        parts.append(f"is handled by {_joined_labels(runtime_ids, nodes)}")
    if agent_state_ids:
        parts.append(f"touches {_joined_labels(agent_state_ids, nodes)}")
    return "; ".join(parts) + "." if parts else "Operation evidence was detected, but the flow is incomplete."


def _operation_dossier(
    flows: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
    edges: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    for flow in flows:
        entry_items = _operation_items(flow.get("entry_node_ids", []), nodes)
        capability_items = _operation_items(flow.get("capability_node_ids", []), nodes)
        runtime_items = _operation_items(flow.get("runtime_node_ids", []), nodes)
        agent_state_items = _operation_items(flow.get("agent_state_node_ids", []), nodes)
        agent_items = [item for item in agent_state_items if item["type"] == "AgentRole"]
        prompt_items = [item for item in agent_state_items if item["type"] == "PromptTemplate"]
        state_items = [item for item in agent_state_items if item["type"] == "StateStore"]
        evidence_items = [item for item in agent_state_items if item["type"] == "Evidence"]
        trace_edges = _operation_trace_edges(str(flow.get("id") or ""), flow.get("edge_ids", []), nodes, edges)
        evidence_ids = _unique(
            [
                *[str(evidence_id) for evidence_id in flow.get("evidence_ids", []) if evidence_id],
                *[str(item.get("evidence_id")) for item in [*entry_items, *capability_items, *runtime_items, *agent_state_items] if item.get("evidence_id")],
                *[str(edge.get("evidence_id")) for edge in trace_edges if edge.get("evidence_id")],
            ]
        )
        warnings = list(flow.get("warnings", []))
        completeness = _operation_completeness(
            has_entry=bool(entry_items),
            has_capability=bool(capability_items),
            has_runtime=bool(runtime_items),
            has_agent_state=bool(agent_items or prompt_items or state_items or evidence_items),
            has_evidence=bool(evidence_ids),
        )
        operations.append(
            {
                "id": str(flow.get("id") or ""),
                "label": str(flow.get("label") or "Operation"),
                "summary": str(flow.get("summary") or ""),
                "completeness": completeness,
                "confidence": float(flow.get("confidence") or 0),
                "rank": float(flow.get("rank") or 0),
                "entry_surfaces": entry_items,
                "capabilities": capability_items,
                "runtime_handlers": runtime_items,
                "delegated_agents": agent_items,
                "prompt_templates": prompt_items,
                "state_stores": state_items,
                "evidence_nodes": evidence_items,
                "trace_edges": trace_edges,
                "evidence_ids": evidence_ids,
                "warnings": warnings,
                "analyst_questions": _operation_analyst_questions(completeness),
            }
        )
    return operations


def _operation_items(node_ids: list[str], nodes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for node_id in node_ids:
        node = nodes.get(str(node_id))
        if not node:
            continue
        items.append(
            {
                "id": str(node.get("id") or ""),
                "type": str(node.get("type") or ""),
                "label": str(node.get("label") or ""),
                "path": node.get("path"),
                "line_start": node.get("line_start"),
                "line_end": node.get("line_end"),
                "evidence_id": node.get("evidence_id"),
                "commit_sha": node.get("commit_sha"),
                "metadata": node.get("metadata") if isinstance(node.get("metadata"), dict) else {},
            }
        )
    return items


def _operation_trace_edges(
    operation_id: str,
    edge_ids: list[str],
    nodes: dict[str, dict[str, Any]],
    edges: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    trace_edges: list[dict[str, Any]] = []
    for edge_id in edge_ids:
        edge = edges.get(str(edge_id))
        if not edge:
            continue
        source = nodes.get(str(edge.get("source") or ""))
        target = nodes.get(str(edge.get("target") or ""))
        trace_edges.append(
            {
                "id": str(edge.get("id") or ""),
                "operation_id": operation_id,
                "source": str(edge.get("source") or ""),
                "target": str(edge.get("target") or ""),
                "source_label": str(source.get("label") or edge.get("source") or "") if source else str(edge.get("source") or ""),
                "target_label": str(target.get("label") or edge.get("target") or "") if target else str(edge.get("target") or ""),
                "source_type": str(source.get("type") or "") if source else "",
                "target_type": str(target.get("type") or "") if target else "",
                "type": str(edge.get("type") or ""),
                "verb": _trace_verb(str(edge.get("type") or "")),
                "label": str(edge.get("label") or ""),
                "path": edge.get("path"),
                "line_start": edge.get("line_start"),
                "line_end": edge.get("line_end"),
                "evidence_id": edge.get("evidence_id"),
                "confidence": float(edge.get("confidence") or 0),
                "display_default": bool(edge.get("display_default", True)),
                "detector_id": str(edge.get("detector_id") or ""),
            }
        )
    return trace_edges


def _trace_verb(edge_type: str) -> str:
    return {
        "ACTIVATES": "activates",
        "IMPLEMENTS": "implements",
        "DISPATCHES": "delegates to",
        "USES_PROMPT_TEMPLATE": "uses prompt",
        "INVOKES_SKILL": "invokes skill",
        "HANDOFFS_TO_AGENT": "hands off to",
        "LAUNCHES": "launches",
        "SPAWNS": "spawns",
        "REGISTERS": "registers",
        "HANDLES_EVENT": "handles event",
        "INJECTS_CONTEXT": "injects context",
        "ROUTES_KEYWORD_TO": "routes keyword to",
        "READS_STATE": "reads state",
        "WRITES_STATE": "writes state",
        "SUPPORTED_BY": "is supported by",
    }.get(edge_type, edge_type.lower().replace("_", " "))


def _operation_completeness(
    *,
    has_entry: bool,
    has_capability: bool,
    has_runtime: bool,
    has_agent_state: bool,
    has_evidence: bool,
) -> str:
    if not has_evidence:
        return "unsupported"
    if not has_entry:
        return "inferred"
    if not has_capability or not has_runtime:
        return "incomplete"
    if not has_agent_state:
        return "partial"
    return "complete"


def _operation_analyst_questions(completeness: str) -> list[str]:
    questions = [
        "What starts this behavior?",
        "Which capability or workflow does it enter?",
        "Which runtime or hook handles it?",
        "Which agents, prompts, or state stores are involved?",
        "Which source lines prove the path?",
    ]
    if completeness == "inferred":
        questions.insert(0, "What activation surface is missing?")
    elif completeness == "partial":
        questions.insert(3, "Does this operation intentionally avoid delegated agents or state?")
    elif completeness == "incomplete":
        questions.insert(2, "Which lane is missing from the extracted evidence?")
    return questions


def _operation_quality(
    operations: list[dict[str, Any]],
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> dict[str, Any]:
    completeness_counts = Counter(str(operation.get("completeness") or "unknown") for operation in operations)
    evidence_ids = _unique(
        [
            *[str(operation_evidence) for operation in operations for operation_evidence in operation.get("evidence_ids", []) if operation_evidence],
            *[str(node.get("evidence_id")) for node in nodes if node.get("evidence_id")],
            *[str(edge.get("evidence_id")) for edge in edges if edge.get("evidence_id")],
        ]
    )
    default_trace_edges = sum(
        1
        for operation in operations
        for edge in operation.get("trace_edges", [])
        if isinstance(edge, dict) and edge.get("display_default")
    )
    return {
        "operation_count": len(operations),
        "completeness_counts": dict(completeness_counts),
        "complete_operation_count": completeness_counts.get("complete", 0),
        "inferred_operation_count": completeness_counts.get("inferred", 0),
        "evidence_id_count": len(evidence_ids),
        "display_trace_edge_count": default_trace_edges,
    }


def _joined_labels(node_ids: list[str], nodes: dict[str, dict[str, Any]], *, limit: int = 3) -> str:
    labels = [str(nodes[node_id].get("label") or "") for node_id in node_ids if node_id in nodes]
    labels = [label for label in labels if label]
    if len(labels) <= limit:
        return ", ".join(labels)
    return f"{', '.join(labels[:limit])}, +{len(labels) - limit} more"


def _flow_ordered_node_ids(
    entry_ids: list[str],
    capability_ids: list[str],
    runtime_ids: list[str],
    agent_state_ids: list[str],
) -> list[str]:
    return _unique([*entry_ids, *capability_ids, *runtime_ids, *agent_state_ids])


def _chain_score(chain: dict[str, Any], nodes: dict[str, dict[str, Any]], edges: dict[str, dict[str, Any]]) -> float:
    edge_ids = [str(edge_id) for edge_id in chain.get("edge_ids", [])]
    chain_edges = [edges[edge_id] for edge_id in edge_ids if edge_id in edges]
    node_ids = [str(node_id) for node_id in chain.get("node_ids", [])]
    chain_nodes = [nodes[node_id] for node_id in node_ids if node_id in nodes]
    if not chain_edges:
        return 0
    edge_types = {str(edge.get("type") or "") for edge in chain_edges}
    relation_weight = sum(_edge_specificity(edge_type) for edge_type in edge_types)
    confidence = sum(float(edge.get("confidence") or 0) for edge in chain_edges) / len(chain_edges)
    lanes = {
        "entry": any(node.get("type") in ENTRY_NODE_TYPES for node in chain_nodes),
        "capability": any(node.get("type") in CAPABILITY_NODE_TYPES for node in chain_nodes),
        "runtime": any(node.get("type") in RUNTIME_NODE_TYPES for node in chain_nodes),
        "agent_state": any(node.get("type") in AGENT_STATE_NODE_TYPES for node in chain_nodes),
    }
    lane_coverage = sum(1 for present in lanes.values() if present)
    direct_bonus = 2.0 if any(edge.get("type") in {"REGISTERS", "DISPATCHES", "USES_PROMPT_TEMPLATE", "INJECTS_CONTEXT"} for edge in chain_edges) else 0
    evidence_bonus = min(1.5, len(_edge_evidence_ids(edges, edge_ids)) * 0.15)
    length_penalty = max(0, len(chain_nodes) - 14) * 0.08
    return relation_weight + (confidence * 3.0) + (lane_coverage * 1.8) + direct_bonus + evidence_bonus - length_penalty


def _representative_runtime_edges(runtime_edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_type: dict[str, list[dict[str, Any]]] = {"SPAWNS": [], "WRITES_STATE": [], "READS_STATE": []}
    for edge in runtime_edges:
        edge_type = str(edge.get("type") or "")
        if edge_type in by_type:
            by_type[edge_type].append(edge)
    selected: list[dict[str, Any]] = []
    selected.extend(by_type["SPAWNS"][:6])
    selected.extend(by_type["WRITES_STATE"][:4])
    selected.extend(by_type["READS_STATE"][:4])
    return selected


def _edge_specificity(edge_type: str) -> float:
    return {
        "REGISTERS": 4.0,
        "INJECTS_CONTEXT": 4.0,
        "DISPATCHES": 3.8,
        "USES_PROMPT_TEMPLATE": 3.5,
        "INVOKES_SKILL": 3.6,
        "HANDOFFS_TO_AGENT": 3.3,
        "IMPLEMENTS": 3.4,
        "ACTIVATES": 3.0,
        "LAUNCHES": 2.8,
        "ROUTES_KEYWORD_TO": 2.6,
        "SPAWNS": 2.0,
        "READS_STATE": 1.8,
        "WRITES_STATE": 1.8,
        "HANDLES_EVENT": 1.4,
    }.get(edge_type, 1.0)


def _edge_evidence_ids(edges: dict[str, dict[str, Any]], edge_ids: list[str]) -> list[str]:
    values: list[str] = []
    for edge_id in edge_ids:
        edge = edges.get(edge_id)
        if not edge:
            continue
        values.extend([str(value) for value in edge.get("evidence_ids", []) if value])
        if edge.get("evidence_id"):
            values.append(str(edge["evidence_id"]))
    return _unique(values)


def _read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root).as_posix()


def _line_at(lines: list[str], line_no: int) -> str:
    if line_no <= 0 or line_no > len(lines):
        return ""
    return lines[line_no - 1]


def _prompt_templates_from_line(line: str, policy: OperationPolicy) -> list[str]:
    paths: list[str] = []
    for match in policy.prompt_template_pattern.finditer(line):
        value = match.group(1) or match.group(2)
        if value and value.endswith(".md") and not value.endswith("SKILL.md"):
            paths.append(value)
    return paths


def _first_prompt_path(line: str, current_path: str, policy: OperationPolicy) -> str | None:
    paths = _prompt_templates_from_line(line, policy)
    if not paths:
        return None
    return _normalize_child_path(current_path, paths[0])


def _normalize_child_path(current_path: str, child: str) -> str:
    parent = PurePosixPath(current_path).parent
    return str((parent / child).as_posix()).replace("/./", "/").lstrip("./")


def _extract_hook_commands(value: Any) -> list[str]:
    commands: list[str] = []
    if isinstance(value, dict):
        for key, nested in value.items():
            if key == "command" and isinstance(nested, str):
                commands.append(nested)
            else:
                commands.extend(_extract_hook_commands(nested))
    elif isinstance(value, list):
        for item in value:
            commands.extend(_extract_hook_commands(item))
    return commands


def _handler_name_from_command(command: str) -> str | None:
    parts = [part.strip("\"'") for part in command.split() if part.strip("\"'")]
    if not parts:
        return None
    candidate = parts[-1]
    if "/" in candidate:
        candidate = PurePosixPath(candidate).name
    return candidate or None


def _is_hook_or_plugin_path(path: str) -> bool:
    parts = set(PurePosixPath(path).parts)
    name = PurePosixPath(path).name
    return "hooks" in parts or name in {"plugin.json", "hooks.json"} or ".codex-plugin" in parts or ".claude-plugin" in parts


def _is_noisy_command(command: str, line: str, policy: OperationPolicy) -> bool:
    normalized = command.strip().strip("`")
    if not normalized or normalized in policy.noise_names:
        return True
    if normalized.endswith(".md") or normalized.endswith(".json"):
        return True
    if any(pattern.fullmatch(normalized) for pattern in policy.noise_patterns):
        return True
    if _looks_like_path_or_prompt_fragment(normalized, line):
        return True
    return False


def _looks_like_path_or_prompt_fragment(command: str, line: str) -> bool:
    if not command.startswith("/"):
        return False
    if "/state/" in line or ".omx/state/" in line:
        return True
    if f".{command}.md" in line or f"{command}.md" in line:
        return True
    if f".{command}" in line and (".md" in line or ".json" in line):
        return True
    return bool(re.search(rf"[./]{re.escape(command.lstrip('/'))}\.(?:md|json|ts|js|sh)\b", line))


def _command_matches_skill_slug(command: str, skill_slug: str) -> bool:
    slug = skill_slug.lower().replace("_", "-")
    normalized = command.lower().strip()
    if normalized.startswith("$"):
        return normalized[1:] == slug
    if normalized.startswith("/"):
        return slug in normalized.lstrip("/").replace(":", "-")
    return True


def _worker_label_from_line(line: str) -> str:
    lower = line.lower()
    if "claude" in lower:
        return "Claude CLI worker"
    if "codex" in lower:
        return "Codex CLI worker"
    if "leader" in lower:
        return "Team leader"
    if "reviewer" in lower:
        return "Reviewer agent"
    if "implementer" in lower:
        return "Implementer agent"
    return "Worker"


def _first_matching_line(lines: list[str], needles: frozenset[str]) -> int | None:
    for index, line in enumerate(lines, start=1):
        if any(needle in line for needle in needles):
            return index
    return None


def _first_hook_event_name(line: str, policy: OperationPolicy) -> str | None:
    for event_name in policy.hook_events:
        if event_name in line:
            return event_name
    return None


def _find_line(lines: list[str], needle: str) -> int | None:
    if not needle:
        return None
    for index, line in enumerate(lines, start=1):
        if needle in line:
            return index
    compact = needle.strip("\"'")
    for index, line in enumerate(lines, start=1):
        if compact and compact in line:
            return index
    return None


def _clean_role_name(name: str) -> str:
    cleaned = name.strip().strip("\"'`").replace("-", " ")
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"\b(?:fresh|final)\b", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _clean_label(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().strip("\"'`"))


def _titleish(value: str) -> str:
    cleaned = _clean_label(value.replace("-", " "))
    if not cleaned:
        return value
    return " ".join(part[:1].upper() + part[1:] for part in cleaned.split())


def _has_any(text: str, terms: frozenset[str] | set[str]) -> bool:
    return any(_has_term(text, term) for term in terms)


def _has_term(text: str, term: str) -> bool:
    normalized_term = term.strip().lower()
    if not normalized_term:
        return False
    if " " in normalized_term or "/" in normalized_term:
        return normalized_term in text
    return bool(re.search(rf"(?<![a-z0-9_-]){re.escape(normalized_term)}s?(?![a-z0-9_-])", text))


def _has_runtime_anchor(text: str, context: OperationContext) -> bool:
    if _has_any(text, context.policy.runtime_terms):
        return True
    if context.state_paths(text):
        return True
    return _has_worker_runtime_line(text, context.policy)


def _has_worker_runtime_line(text: str, policy: OperationPolicy) -> bool:
    if not _has_any(text, policy.worker_terms):
        return False
    return _has_any(text, policy.launch_terms | policy.runtime_terms | {"worker"})


def _is_high_quality_role_name(name: str, policy: OperationPolicy) -> bool:
    normalized = _normalized_key(name)
    if not normalized or normalized in policy.low_quality_role_names:
        return False
    words = normalized.split()
    if words and words[0] in {"when", "while", "after", "before", "if"}:
        return False
    if _has_any(normalized, policy.role_anchor_terms):
        return True
    return len(words) >= 2 and len(normalized) >= 8


def _looks_like_sentence(value: str) -> bool:
    return " " in value.strip() and "/" not in value


def _looks_like_shell_fragment(value: str) -> bool:
    stripped = value.strip()
    return bool(re.search(r"\s", stripped)) or stripped.startswith(("rm ", "cat ", "echo ", "mkdir ", "writeFile("))


def _dedupe_command_candidates(candidates: list[CommandCandidate]) -> list[CommandCandidate]:
    by_name: dict[str, CommandCandidate] = {}
    for candidate in candidates:
        existing = by_name.get(candidate.name)
        if existing is None or candidate.confidence > existing.confidence:
            by_name[candidate.name] = candidate
    return list(by_name.values())


def _merge_metadata(left: Any, right: dict[str, Any] | None) -> dict[str, Any]:
    left_dict = left if isinstance(left, dict) else {}
    if not right:
        return dict(left_dict)
    merged = dict(left_dict)
    for key, value in right.items():
        if key not in merged:
            merged[key] = value
        elif merged[key] != value:
            existing_values = merged[key] if isinstance(merged[key], list) else [merged[key]]
            new_values = value if isinstance(value, list) else [value]
            merged[key] = _unique([str(item) for item in [*existing_values, *new_values]])
    return merged


def _normalized_key(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def _stable_id(*parts: object) -> str:
    material = "\0".join(str(part) for part in parts)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _node_rank(node_type: str) -> int:
    order = {
        "Command": 0,
        "HookEvent": 1,
        "PluginSurface": 2,
        "Skill": 3,
        "Workflow": 4,
        "WorkflowStep": 5,
        "RuntimeOperation": 6,
        "HookHandler": 7,
        "AgentRole": 8,
        "PromptTemplate": 9,
        "StateStore": 10,
        "Evidence": 11,
    }
    return order.get(node_type, 99)


def _edge_rank(edge_type: str) -> int:
    order = {
        "REGISTERS": 0,
        "ACTIVATES": 1,
        "LAUNCHES": 2,
        "DISPATCHES": 3,
        "SPAWNS": 4,
        "INJECTS_CONTEXT": 5,
        "ROUTES_KEYWORD_TO": 6,
        "READS_STATE": 7,
        "WRITES_STATE": 8,
        "USES_PROMPT_TEMPLATE": 9,
        "HANDLES_EVENT": 10,
        "SUPPORTED_BY": 11,
    }
    return order.get(edge_type, 99)
