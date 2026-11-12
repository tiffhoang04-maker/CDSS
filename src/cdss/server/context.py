"""Composition root. Builds every dependency once; tools receive an AppContext."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

import yaml

from ..kg.adapter import KGAdapter, KGReadError
from ..kg.cypher_guard import BoundedCypherExecutor, GuardPolicy
from ..kg.fingerprint import KGFingerprint, compute_fingerprint
from ..kg.property_policy import PropertyPolicy
from ..kg.reader import KGReader, Neo4jKGReader
from ..services.aliases import AliasTable
from ..services.clinical import ClinicalOps
from ..services.decision import DecisionOps
from ..services.grounding import DiseaseGrounder, PhenotypeGrounder, TermIndex
from ..services.intake import IntakeSchema
from ..services.pathway import PathwayService
from ..services.resources import ResourceResolver
from ..services.results import ResultSchemaRegistry
from ..settings import Settings, load_settings
from ..store.sqlite_store import SQLiteStore
from ..telemetry.run_context import RunContext, code_version

log = logging.getLogger("cdss")


def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text()) or {}


@dataclass
class AppContext:
    settings: Settings
    config_dir: Path
    server_cfg: dict
    exposure: dict
    store: SQLiteStore
    reader: KGReader
    policy: PropertyPolicy
    aliases: AliasTable
    intake: IntakeSchema
    results: ResultSchemaRegistry
    resources: ResourceResolver
    pathway: PathwayService
    index: TermIndex
    disease_grounder: DiseaseGrounder
    phenotype_grounder: PhenotypeGrounder
    clinical: ClinicalOps
    decision: DecisionOps
    readiness_cfg: dict
    scenario_cfg: dict
    run: RunContext
    fingerprint: Optional[KGFingerprint] = None
    adapter: Optional[KGAdapter] = None
    self_test: Optional[dict] = None
    cypher_executor: Optional[BoundedCypherExecutor] = None
    dynamic_cypher_enabled: bool = False
    startup_warnings: list[str] = field(default_factory=list)
    tool_counters: dict[str, int] = field(default_factory=dict)

    def record_tool_call(self, tool: str, started: float, ok: bool, error: Optional[str], arg_keys: list[str],
                         encounter_id: Optional[str], channel: Optional[str] = None) -> None:
        self.tool_counters[tool] = self.tool_counters.get(tool, 0) + 1
        try:
            self.store.record_tool_call(uuid4().hex, tool, started, (time.time() - started) * 1000.0, ok, error,
                                        self.run.run_id, encounter_id, arg_keys, channel)
        except Exception as e:  # noqa: BLE001  (telemetry must never break a tool)
            log.warning("tool telemetry failed: %s", e)


def build_context(settings: Optional[Settings] = None, reader: Optional[KGReader] = None,
                  store: Optional[SQLiteStore] = None, config_dir: Optional[str] = None,
                  kg_fingerprint: Optional[str] = None) -> AppContext:
    settings = settings or load_settings()
    cfg_dir = Path(config_dir or settings.config_dir)
    server_cfg = _yaml(cfg_dir / "server.yaml")
    exposure = _yaml(cfg_dir / "tool_exposure.yaml")
    policy = PropertyPolicy.from_yaml(cfg_dir / "kg_property_allowlist.yaml")
    aliases = AliasTable.from_yaml(cfg_dir / "etiology_aliases.yaml")
    intake = IntakeSchema.from_yaml(cfg_dir / "intake_schema.yaml")
    results = ResultSchemaRegistry.from_yaml(cfg_dir / "result_schemas.yaml")
    readiness_cfg = _yaml(cfg_dir / "readiness.yaml")
    scenario_cfg = _yaml(cfg_dir / "operator_profiles.yaml")
    kg_cfg = server_cfg.get("kg", {})
    run = RunContext(code_version=code_version(), kg_version_label=kg_cfg.get("version_label", settings.kg_version_label))
    warnings: list[str] = []
    adapter: Optional[KGAdapter] = None
    fp: Optional[KGFingerprint] = None
    self_test = None
    store = store or SQLiteStore(settings.store_path, code_version=run.code_version)
    if reader is None:
        use_ro = settings.has_readonly_account
        adapter = KGAdapter(settings, telemetry=store, use_readonly_account=use_ro, run_id=run.run_id)
        if not use_ro:
            warnings.append("no dedicated read-only Neo4j account configured; running with READ_ACCESS sessions only")
        adapter.default_category = "startup"      # self-test + fingerprint queries are categorised separately
        try:
            adapter.verify_connectivity()
            rep = adapter.self_test()
            self_test = rep.__dict__
            if not rep.ok:
                warnings.append(f"KG self-test failed: missing labels {rep.labels_missing}, missing rels {rep.rel_types_missing}, notes {rep.notes}")
            fp = compute_fingerprint(adapter)
            run.kg_fingerprint = fp.short
        except KGReadError as e:
            raise RuntimeError(f"cannot reach Neo4j: {e}") from e
        finally:
            adapter.default_category = "named"
        reader = Neo4jKGReader(adapter, kg_cfg.get("isa_max_depth", 4))
    else:
        run.kg_fingerprint = kg_fingerprint or "fixture"
    resources = ResourceResolver(reader, policy)
    confirmatory = list(kg_cfg.get("confirmatory_edge_types", ["DIAGNOSES_AdD"]))
    assessment = list(kg_cfg.get("assessment_edge_types", ["ASSESSES_AaD"]))
    legacy = kg_cfg.get("diagnostic_edge_types")          # pre-split configs: everything retrievable, only DIAGNOSES_AdD confirmatory
    retrieval_types = list(legacy) if legacy else confirmatory + [t for t in assessment if t not in confirmatory]
    pathway = PathwayService(reader, policy, resources, results, retrieval_types,
                             kg_cfg.get("isa_max_depth", 4), run.kg_fingerprint)
    index = TermIndex(reader)
    dg = DiseaseGrounder(index, aliases, reader)
    pg = PhenotypeGrounder(index, reader)
    decision = DecisionOps(store, reader, pathway, dg, readiness_cfg, scenario_cfg, run.kg_fingerprint, run.code_version,
                           confirmatory, assessment, results)
    interactive_cfg = server_cfg.get("interactive_simulation", {}) or {}
    clinical = ClinicalOps(store, reader, dg, pg, index, results, pathway, intake, run.kg_fingerprint, run.code_version,
                           confirmatory, assessment, channel="clinical_llm", decision=decision,
                           max_request_rounds=interactive_cfg.get("max_request_rounds_per_decision_point", 2))
    ctx = AppContext(settings, cfg_dir, server_cfg, exposure, store, reader, policy, aliases, intake, results, resources, pathway,
                     index, dg, pg, clinical, decision, readiness_cfg, scenario_cfg, run, fp, adapter, self_test, startup_warnings=warnings)
    dc = server_cfg.get("dynamic_cypher", {})
    if dc.get("enabled") and adapter is not None:
        if dc.get("requires_readonly_account", True) and not adapter.using_readonly_account:
            warnings.append("dynamic_cypher.enabled but no read-only account in use: kg_cypher NOT registered")
        else:
            gp = GuardPolicy(max_rows=dc.get("max_rows", 200), timeout_s=dc.get("timeout_s", 5),
                             max_query_chars=dc.get("max_query_chars", 4000),
                             allowed_procedures=frozenset(dc.get("allowed_procedures", [])),
                             denied_property_names=policy.internal_property_names())

            def runner(cypher, params, max_rows, timeout_s):
                r = adapter.execute_with_id("dynamic_cypher", cypher, params, max_rows=max_rows, raw=True, timeout_s=timeout_s,
                                            category="dynamic")
                return r.rows, r.truncated, r.query_id
            ctx.cypher_executor = BoundedCypherExecutor(runner, gp, policy)
            ctx.dynamic_cypher_enabled = True
    return ctx
