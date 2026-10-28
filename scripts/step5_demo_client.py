#!/usr/bin/env python3
"""Step 5 synthetic MCP demonstration.

Runs the model-facing clinical registry and the trusted administration registry as separate stdio server processes.
All clinical content is newly invented synthetic data. No scenario/case/evaluation files are read.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parents[1]
TRANSCRIPT = ROOT / "var" / "step5_demo_transcript.json"
STORE = ROOT / "var" / "step5_demo_store.sqlite3"


def _params(tiers: str) -> StdioServerParameters:
    env = dict(os.environ)
    env.update({
        "PYTHONPATH": str(ROOT / "src"),
        "CDSS_ENV_FILE": str(ROOT / "cdss_mcp_server" / ".env"),
        "CDSS_STORE_PATH": str(STORE),
    })
    return StdioServerParameters(
        command=str(ROOT / ".venv" / "bin" / "python"),
        args=["-m", "cdss.server", "--tiers", tiers],
        cwd=str(ROOT),
        env=env,
    )


async def _call(session: ClientSession, transcript: list[dict[str, Any]], name: str, **arguments) -> dict:
    result = await session.call_tool(name, arguments)
    raw = result.content[0].text
    value = json.loads(raw)
    transcript.append({"tool": name, "argument_keys": sorted(arguments), "result": value})
    status = "ok" if value.get("ok") else "ERR"
    print(f"  {name:30} {status}")
    return value


async def _clinical_phase(transcript: list[dict[str, Any]]) -> tuple[str, str, str, str]:
    async with stdio_client(_params("clinical_llm,admin,harness")) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            assert {"dx_coverage_report", "dx_readiness_check", "rx_recommend"} <= names
            assert "rx_record_administration" not in names
            print(f"clinical registry connected; {len(names)} tools; administration absent=True")

            meta = await _call(session, transcript, "meta_kg_version")
            fingerprint = meta["data"]["fingerprint"]["counts_sha256"]
            patient = await _call(session, transcript, "patient_create", fields={"display_name": "SYNTHETIC Step 5 Patient"})
            pid = patient["data"]["patient_id"]
            encounter = await _call(session, transcript, "encounter_open", patient_id=pid,
                                    presenting_complaint="SYNTHETIC red painful eye")
            eid = encounter["data"]["encounter_id"]
            await _call(session, transcript, "obs_submit", patient_id=pid, encounter_id=eid, source="operator",
                        observations=[
                            {"text": "Hypopyon", "category": "exam", "status": "reported_present"},
                            {"text": "SYNTHETIC feathery edge", "category": "exam", "status": "reported_present"},
                            {"text": "SYNTHETIC exposure history", "category": "history", "status": "unknown"},
                        ])
            await _call(session, transcript, "dx_propose_differential", patient_id=pid, encounter_id=eid,
                        candidates=[{"disease_ref": "Fungal keratitis", "rank": 1},
                                    {"disease_ref": "Bacterial keratitis", "rank": 2}])
            result = await _call(session, transcript, "obs_submit_result", patient_id=pid, encounter_id=eid,
                                 action_ref="ExMCaction:39", documentation_status="result_recorded",
                                 verbatim_result="SYNTHETIC: filamentous growth", structured={"growth": "growth"}, source="harness")
            basis = result["data"]["event_id"]
            await _call(session, transcript, "dx_record_evidence", patient_id=pid, encounter_id=eid,
                        disease_ref="Fungal keratitis", basis_event_ids=[basis], verdict="SUPPORTS",
                        rationale="SYNTHETIC supporting interpretation")
            await _call(session, transcript, "dx_record_evidence", patient_id=pid, encounter_id=eid,
                        disease_ref="Fungal keratitis", basis_event_ids=[basis], verdict="WEAKENS",
                        rationale="SYNTHETIC conflicting interpretation")
            coverage = await _call(session, transcript, "dx_coverage_report", patient_id=pid, encounter_id=eid)
            readiness = await _call(session, transcript, "dx_readiness_check", patient_id=pid, encounter_id=eid)
            recommendation = await _call(session, transcript, "rx_recommend", patient_id=pid, encounter_id=eid,
                                         disease_ref="Fungal keratitis", action_refs=["CUAction:035"],
                                         rationale_from_model="SYNTHETIC provisional plan")
            rejected = await _call(session, transcript, "action_set_status", patient_id=pid, encounter_id=eid,
                                   action_ref="CUAction:035", status="completed", reason="SYNTHETIC spoof attempt",
                                   source="operator")
            assert not rejected["ok"]
            result_bypass = await _call(session, transcript, "obs_submit_result", patient_id=pid, encounter_id=eid,
                                        action_ref="CUAction:035", documentation_status="pending", source="harness")
            assert not result_bypass["ok"]
            assert coverage["data"]["conflicting_candidates"] == ["CUdisease:005"]
            assert "high_concern_untested" in readiness["data"]["criteria_not_configured"]
            assert recommendation["data"]["readiness"]["sufficient_to_act"] is False
            return pid, eid, recommendation["data"]["event_id"], fingerprint


async def _trusted_phase(transcript: list[dict[str, Any]], pid: str, eid: str, recommendation_event_id: str) -> str:
    async with stdio_client(_params("trusted_harness")) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            assert names == {"rx_record_administration"}
            print("trusted registry connected; only administration tool exposed=True")
            spoof = await _call(session, transcript, "rx_record_administration", patient_id=pid, encounter_id=eid,
                                action_ref="CUAction:035", administered_at="SYNTHETIC T+1",
                                reported_by="synthetic harness", source="operator")
            assert not spoof["ok"]
            accepted = await _call(session, transcript, "rx_record_administration", patient_id=pid, encounter_id=eid,
                                   action_ref="CUAction:035", administered_at="SYNTHETIC T+1",
                                   reported_by="synthetic harness", recommendation_event_id=recommendation_event_id)
            assert accepted["ok"] and accepted["data"]["source"] == "harness"
            duplicate = await _call(session, transcript, "rx_record_administration", patient_id=pid, encounter_id=eid,
                                    action_ref="CUAction:035", administered_at="SYNTHETIC T+1",
                                    reported_by="synthetic harness", recommendation_event_id=recommendation_event_id)
            assert duplicate["data"]["idempotent"] is True
            return accepted["data"]["event_id"]


async def _verification_phase(transcript: list[dict[str, Any]], pid: str, eid: str, admin_event_id: str,
                              original_fingerprint: str) -> None:
    async with stdio_client(_params("clinical_llm,admin,harness")) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            state = await _call(session, transcript, "encounter_state", patient_id=pid, encounter_id=eid,
                                sections=["actions", "recommendations", "administrations", "rejected_administrations"])
            final = state["data"]["state"]
            assert final["actions"]["CUAction:035"]["lifecycle"] == "completed"
            assert len(final["administrations"]) == 1 and final["administrations"][0]["event_id"] == admin_event_id
            assert len(final["rejected_administrations"]) == 3
            telemetry = await _call(session, transcript, "telemetry_query_log", all_runs=True)
            summary = telemetry["data"]["summary"]
            assert summary["tool_calls_by_channel"].get("clinical_llm", 0) > 0
            assert summary["tool_calls_by_channel"].get("trusted_harness", 0) > 0
            meta = await _call(session, transcript, "meta_kg_version")
            assert meta["data"]["fingerprint"]["counts_sha256"] == original_fingerprint
            print(f"final state: one administration, three rejected claims; KG fingerprint unchanged=True; telemetry={summary}")


async def main() -> int:
    transcript: list[dict[str, Any]] = []
    pid, eid, rec_id, fingerprint = await _clinical_phase(transcript)
    admin_id = await _trusted_phase(transcript, pid, eid, rec_id)
    await _verification_phase(transcript, pid, eid, admin_id, fingerprint)
    TRANSCRIPT.parent.mkdir(parents=True, exist_ok=True)
    TRANSCRIPT.write_text(json.dumps({"synthetic_only": True, "calls": transcript}, indent=2, default=str))
    print(f"transcript written to {TRANSCRIPT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
