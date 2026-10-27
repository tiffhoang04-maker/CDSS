#!/usr/bin/env python3
"""Step 4 demonstration: connect a real MCP client (stdio) to the new server and run the
required sequence against live integrated2 with SYNTHETIC patient data. Writes a transcript
to var/demo_transcript.json and prints a condensed summary. Read-only against Neo4j."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


def _parse(res):
    for c in res.content:
        if getattr(c, "type", "") == "text":
            try:
                return json.loads(c.text)
            except json.JSONDecodeError:
                return {"raw": c.text}
    return {"raw": str(res)}


async def main() -> int:
    params = StdioServerParameters(command=sys.executable, args=["-m", "cdss.server", "--tiers", "clinical_llm,admin,harness"],
                                   env={"PYTHONPATH": str(ROOT / "src"), "CDSS_STORE_PATH": str(ROOT / "var" / "demo_store.sqlite3")},
                                   cwd=str(ROOT))
    transcript = []
    t_start = time.time()
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            names = sorted(t.name for t in tools.tools)
            print(f"connected; {len(names)} tools: {names}")
            transcript.append({"step": "list_tools", "tools": names})

            async def call(tool, **kw):
                t0 = time.time()
                out = _parse(await s.call_tool(tool, kw))
                transcript.append({"step": tool, "args": kw, "ms": round((time.time() - t0) * 1000, 1), "result": out})
                status = "ok" if out.get("ok") else "ERR " + "; ".join(out.get("errors", []))[:120]
                print(f"  {tool:28} {status}")
                return out

            meta = await call("meta_kg_version")
            fp = meta["data"]["fingerprint"]
            print(f"  KG: nodes={fp['node_count']} rels={fp['rel_count']} fingerprint={fp['counts_sha256'][:12]} self_test_ok={meta['data']['self_test']['ok']}")
            dis = await call("resolve_disease", text_or_id="Mooren ulcer")
            print(f"    Mooren ulcer -> {dis['data']['node']['ref']} ancestors={[a['ref'] for a in dis['data']['hierarchy']['ancestors']]}")
            amb = await call("resolve_disease", text_or_id="AK")
            print(f"    AK -> {amb['data']['status']} {[c['ref'] for c in amb['data']['candidates']]}")
            ph = await call("resolve_phenotype", text_or_hp="hypopyon")
            print(f"    hypopyon -> {ph['data']['node']}")
            dff = await call("kg_diseases_for_findings", finding_refs=["HP:0031615", "HP:0100583"])
            print(f"    findings -> {[ (d['name'], len(d['matched_findings'])) for d in dff['data']['diseases']]}")
            acts = await call("kg_actions_for_targets", target_refs=["CUdisease:005"])
            print(f"    Fungal keratitis actions: {len(acts['data']['actions'])}")
            for a in acts["data"]["actions"]:
                vias = sorted({(e['via'], e['rel_type']) for e in a['retrieval_explanation']})
                print(f"      - {a['name'][:45]:45} {vias}")
            res = await call("kg_resources_for_action", action_ref="CUAction:012")
            d = res["data"]
            one_of = {g: [x['name'] for x in xs] for g, xs in d['one_of'].items()}
            print(f"    Corneal scraping: required={[r['name'] for r in d['required']]} one_of={one_of} conditional={[(c['name'], c['edge'].get('condition_context')) for c in d['conditional']]}")
            res2 = await call("kg_resources_for_action", action_ref="ExMCaction:39")
            d2 = res2["data"]
            print(f"    Culture: one_of groups={list(d2['one_of'])} conditional={[(c['name'], c['edge'].get('condition_context')) for c in d2['conditional']]} required={[r['name'] for r in d2['required']]}")
            tx = await call("kg_treatments_for_disease", disease_ref="CUdisease:002")
            print(f"    Adenoviral treatments: {[(a['name'], [s['name'] for s in a['shared_with_targets']]) for a in tx['data']['actions']]}")
            nt = await call("kg_treatments_for_disease", disease_ref="CUdisease:007")
            print(f"    Neurotrophic treatments: {len(nt['data']['actions'])} uncertainty={nt['uncertainty_state']}")
            diff = await call("kg_differentiating_actions", candidate_disease_refs=["CUdisease:005", "CUdisease:004", "CUdisease:001"])
            print(f"    discriminators: {[(a['name'][:30], a['covers']) for a in diff['data']['actions'] if a['partition_size']>0][:5]}")
            # synthetic patient + encounter
            pc = await call("patient_create", fields={"display_name": "SYNTHETIC DEMO PATIENT", "age_years": 35,
                                                     "current_medications": {"status": "not_documented_in_source"},
                                                     "contact_lens_wear": "yes"})
            pid = pc["data"]["patient_id"]
            lk = await call("patient_lookup", name="synthetic demo patient")
            eo = await call("encounter_open", patient_id=pid, presenting_complaint="SYNTHETIC: painful red eye with corneal infiltrate")
            eid = eo["data"]["encounter_id"]
            ob = await call("obs_submit", patient_id=pid, encounter_id=eid, source="operator", observations=[
                {"text": "Hypopyon", "category": "exam", "status": "reported_present", "reported_by": "synthetic operator"},
                {"text": "ocular pain", "category": "symptom", "status": "reported_present"},
                {"text": "feathery infiltrate margins", "category": "exam", "status": "reported_present"},
                {"text": "ocular trauma with vegetative matter", "category": "history", "status": "unknown"}])
            print(f"    observations grounded: {[(r['text'], r['grounded_ref']) for r in ob['data']['recorded']]} unresolved={len(ob['data']['unresolved'])}")
            ap = await call("action_propose", patient_id=pid, encounter_id=eid, action_refs=["ExMCaction:39", "CUAction:022"], rationale_from_model="synthetic workup")
            rej = await call("obs_submit_result", patient_id=pid, encounter_id=eid, action_ref="ExMCaction:39", documentation_status="result_recorded",
                             structured={"growth": "maybe"}, source="operator")
            acc = await call("obs_submit_result", patient_id=pid, encounter_id=eid, action_ref="ExMCaction:39", documentation_status="pending", source="operator")
            acc2 = await call("obs_submit_result", patient_id=pid, encounter_id=eid, action_ref="CUAction:022", documentation_status="result_recorded",
                              verbatim_result="SYNTHETIC: septate hyphae seen", structured={"organisms_seen": "seen"}, source="operator")
            dx = await call("dx_propose_differential", patient_id=pid, encounter_id=eid, candidates=[
                {"disease_ref": "Fungal keratitis", "rank": 1, "rationale": "synthetic"}, {"disease_ref": "Bacterial keratitis", "rank": 2}])
            ev = await call("dx_record_evidence", patient_id=pid, encounter_id=eid, disease_ref="CUdisease:005",
                            basis_event_ids=[acc2["data"]["event_id"]], verdict="SUPPORTS", rationale="synthetic")
            print(f"    evidence basis: {ev['data']['basis_assessment']['direct_qualifying_results'] and 'direct qualifying result'}")
            wt = await call("workflow_transition", patient_id=pid, encounter_id=eid, to_stage="assessment", source="operator")
            un = await call("workflow_set_uncertainty", patient_id=pid, encounter_id=eid, states=["insufficient_evidence_to_narrow"])
            st = await call("encounter_state", patient_id=pid, encounter_id=eid, sections=["stage", "observations", "actions", "differential", "uncertainty_states"])
            s_ = st["data"]["state"]
            print(f"    state: stage={s_['stage']} obs={len(s_['observations'])} actions={ {k: v['lifecycle'] for k, v in s_['actions'].items()} } differential={[c['disease_ref'] for c in s_['differential']]}")
            tr = await call("audit_trail", patient_id=pid, encounter_id=eid)
            tl = await call("telemetry_query_log")
            q = tl["data"]["queries"]; tc = tl["data"]["tool_calls"]
            print(f"    telemetry: {len(tc)} tool calls, {len(q)} Neo4j queries this run, {sum(1 for x in q if x['error'])} query errors")
            if "kg_cypher" in names:
                rd = await call("kg_cypher", query="MATCH (a:Action)-[r:REQUIRES_ONE_OF]->(m) RETURN a.name AS action, r.option_group AS grp, m.name AS resource ORDER BY action, resource LIMIT 5")
                print(f"    kg_cypher read: ok={rd['ok']} rows={rd['data']['row_count'] if rd['ok'] else None} first={rd['data']['rows'][0] if rd['ok'] else rd['errors']}")
                qid = rd["data"]["query_id"] if rd["ok"] else None
                tlq = await call("telemetry_query_log")
                match = [q for q in tlq["data"]["queries"] if q["query_id"] == qid]
                print(f"    kg_cypher query_id={qid} correlated_in_telemetry={len(match) == 1} name={match[0]['name'] if match else None} rows={match[0]['rows'] if match else None}")
                wr = await call("kg_cypher", query="CREATE (n:__CdssWriteProbe__ {probe:true}) RETURN n")
                print(f"    kg_cypher write attempt: ok={wr['ok']} errors={wr['errors']}")
                nd = await call("kg_cypher", query="MATCH (m:MedKit {identifier:'CUResource:049'}) RETURN m")
                print(f"    kg_cypher node projection keys: {sorted(nd['data']['rows'][0]['m']['properties']) if nd['ok'] else nd['errors']}")
            else:
                print("    kg_cypher not registered (dynamic Cypher disabled or no read-only account)")
            acct = meta["data"]["kg_account"]
            print(f"    startup warnings: {meta['data']['startup_warnings']} using_readonly_account={acct['using_readonly_account']} dynamic_cypher_enabled={meta['data']['dynamic_cypher_enabled']}")
            meta2 = await call("meta_kg_version")
            same = meta2["data"]["fingerprint"]["counts_sha256"] == fp["counts_sha256"]
            print(f"    KG fingerprint unchanged after demo: {same}")
    out = ROOT / "var" / "demo_transcript.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"elapsed_s": round(time.time() - t_start, 2), "transcript": transcript}, indent=2, default=str))
    print(f"transcript written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
