"""Evaluation framework (Phase 11): metrics, runs via API, agent success, CLI gate."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.jobs import drain_inline_jobs
from app.modules.evals import metrics as m
from app.modules.evals.service import check_thresholds, compare_metrics
from app.providers.base import ChatMessage
from tests.conftest import add_member, register
from tests.corpus import DATASETS, ingest_corpus, load_eval
from tests.helpers import create_assistant

API_ROOT = Path(__file__).resolve().parents[2]


# --------------------------------------------------------------------------- pure metrics
def test_rank_metrics():
    titles = ["a.md", "b.md", "c.md"]
    assert m.source_rank(titles, ["B.md"]) == 2
    assert m.hit_at_k(2, 5) == 1.0 and m.hit_at_k(2, 1) == 0.0 and m.hit_at_k(None, 5) == 0.0
    assert m.reciprocal_rank(2) == 0.5 and m.reciprocal_rank(None) == 0.0


def test_answer_and_citation_metrics():
    assert m.answer_f1("Employees get 25 days per year", "25 days per year") > 0.7
    assert m.answer_f1("no idea", "25 days") == 0.0
    assert m.citation_validity(3, 1) == 0.75 and m.citation_validity(0, 0) == 1.0
    assert m.citation_correctness(["a.md", "x.md"], ["a.md"]) == 0.5
    assert m.citation_correctness([], ["a.md"]) is None
    assert m.agent_success("completed", ["knowledge_search", "remember"], ["knowledge_search"]) == 1.0
    assert m.agent_success("failed", ["knowledge_search"], ["knowledge_search"]) == 0.0
    assert m.mean([1.0, None, 0.0]) == 0.5


def test_thresholds_and_regressions():
    assert check_thresholds(
        {"mrr": 0.5, "hit_rate_at_k": 0.9}, {"mrr": 0.6, "hit_rate_at_k": 0.8, "faithfulness": 0.9}
    ) == ["mrr=0.500 < 0.6"]
    deltas, regressions = compare_metrics({"mrr": 0.8, "faithfulness": 0.9}, {"mrr": 0.7, "faithfulness": 0.89})
    assert regressions == ["mrr"] and deltas["faithfulness"] == -0.01


def test_fake_judge_flags_unsupported_claims():
    prompt = (
        '<sources>\n<source id="1" title="t">Full-time employees receive 25 days of annual leave per year.</source>\n</sources>'
        "\n\n<answer>Full-time employees receive 25 days of annual leave per year [1]. "
        "Contractors are paid weekly through the payroll portal.</answer>"
    )
    verdict = m._fake_judge("", [ChatMessage(role="user", content=prompt)])
    assert verdict.score == 0.5 and len(verdict.unsupported_claims) == 1


# --------------------------------------------------------------------------- API runs
async def _dataset(acc, kb, cases=None):
    ds = load_eval()
    r = await acc.post(
        "/api/v1/evals/datasets",
        json={"name": ds["name"], "knowledge_base_ids": [kb], "cases": cases if cases is not None else ds["cases"]},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _run(acc, dataset_id, **config):
    r = await acc.post(f"/api/v1/evals/datasets/{dataset_id}/runs", json=config)
    assert r.status_code == 202, r.text
    await drain_inline_jobs(timeout=300)
    detail = (await acc.get(f"/api/v1/evals/runs/{r.json()['id']}")).json()
    assert detail["status"] == "completed", detail
    return detail


async def test_rag_eval_run_produces_metrics(account):
    kb = await ingest_corpus(account)
    ds = await _dataset(account, kb)
    assert ds["case_count"] == 20
    detail = await _run(account, ds["id"], mode="hybrid", top_k=5)
    mt = detail["metrics"]
    assert mt["cases"] == 20 and len(detail["results"]) == 20
    assert mt["hit_rate_at_k"] >= 0.8 and mt["mrr"] >= 0.6
    assert mt["citation_validity"] >= 0.95
    assert 0 <= mt["faithfulness"] <= 1 and mt["answer_f1"] is not None
    assert mt["passed"] is True and mt["threshold_failures"] == []
    r0 = detail["results"][0]
    assert r0["retrieved"] and r0["answer"] and "hit_at_k" in r0["metrics"]

    # eval LLM calls are metered like any other usage
    usage = await account.get("/api/v1/usage/summary")
    ops = {row["key"] for row in usage.json()["by_operation"]}
    assert {"eval_answer", "eval_judge"} <= ops

    # a retrieval-only keyword run with an impossible threshold fails the gate, and compare shows deltas
    strict = await _run(
        account,
        ds["id"],
        mode="keyword",
        top_k=1,
        generate_answers=False,
        judge=False,
        thresholds={"hit_rate_at_k": 1.01},
    )
    assert strict["metrics"]["passed"] is False and "faithfulness" not in strict["metrics"]
    cmp = (await account.get("/api/v1/evals/runs/compare", params={"base": detail["id"], "run": strict["id"]})).json()
    assert "hit_rate_at_k" in cmp["deltas"]
    runs = (await account.get("/api/v1/evals/runs", params={"dataset_id": ds["id"]})).json()
    assert len(runs["items"]) == 2 and runs["next_cursor"] is None
    first = (await account.get("/api/v1/evals/runs", params={"dataset_id": ds["id"], "limit": 1})).json()
    assert [r["id"] for r in first["items"]] == [runs["items"][0]["id"]] and first["next_cursor"]
    rest = (
        await account.get(
            "/api/v1/evals/runs", params={"dataset_id": ds["id"], "limit": 1, "cursor": first["next_cursor"]}
        )
    ).json()
    assert [r["id"] for r in rest["items"]] == [runs["items"][1]["id"]] and rest["next_cursor"] is None


async def test_agent_eval_scores_tool_use(account):
    kb = await ingest_corpus(account)
    a = await create_assistant(
        account, name="Agent", mode="agent", knowledge_base_ids=[kb], builtin_tools=["knowledge_search"]
    )
    cases = [
        {"question": 'tool:knowledge_search {"query": "annual leave days"}', "expected_tools": ["knowledge_search"]},
        {"question": "How long is parental leave?", "expected_tools": ["summarize_document"]},
    ]
    ds = await _dataset(account, kb, cases)
    detail = await _run(account, ds["id"], assistant_id=a["id"], thresholds={})
    by_q = {c["id"]: c for c in (await account.get(f"/api/v1/evals/datasets/{ds['id']}/cases")).json()}
    results = {by_q[r["case_id"]]["question"]: r for r in detail["results"]}
    assert results[cases[0]["question"]]["metrics"]["agent_success"] == 1.0, json.dumps(detail["results"], indent=1)[
        :3000
    ]
    assert results[cases[1]["question"]]["metrics"]["agent_success"] == 0.0  # expected tool never called
    assert detail["metrics"]["agent_success"] == 0.5


async def test_eval_rbac_and_tenancy(client, account, other_account):
    kb = await ingest_corpus(account)
    ds = await _dataset(account, kb, cases=[{"question": "q", "expected_sources": ["x.md"]}])
    # another tenant cannot see or run it, nor reference our KB
    assert (await other_account.get(f"/api/v1/evals/datasets/{ds['id']}")).status_code == 404
    assert (await other_account.post(f"/api/v1/evals/datasets/{ds['id']}/runs", json={})).status_code == 404
    r = await other_account.post("/api/v1/evals/datasets", json={"name": "x", "knowledge_base_ids": [kb]})
    assert r.status_code == 404
    # a viewer can read but not manage evaluations
    member = await register(client)
    await add_member(account, member, role="viewer")
    member.org_id = account.org_id
    assert (await member.get("/api/v1/evals/datasets")).status_code == 200
    assert (await member.post(f"/api/v1/evals/datasets/{ds['id']}/runs", json={})).status_code == 403
    # empty dataset cannot be run
    empty = await _dataset(account, kb, cases=[])
    assert (await account.post(f"/api/v1/evals/datasets/{empty['id']}/runs", json={})).status_code == 422


# --------------------------------------------------------------------------- CLI gate
def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "JOBS_MODE": "inline"}
    return subprocess.run(
        [sys.executable, "-m", "app.evals", "run", *args],
        cwd=API_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )


@pytest.mark.slow
def test_cli_gate_passes_and_fails(tmp_path):
    out = tmp_path / "report.json"
    ok = _cli(
        "--dataset", str(DATASETS / "retrieval_eval.json"), "--corpus", str(DATASETS / "corpus"), "--out", str(out)
    )
    assert ok.returncode == 0, ok.stderr[-3000:]
    report = json.loads(out.read_text())
    assert report["metrics"]["hit_rate_at_k"] >= 0.8

    strict = tmp_path / "strict.json"
    spec = load_eval()
    spec["thresholds"] = {"hit_rate_at_k": 1.01}
    strict.write_text(json.dumps(spec))
    bad = _cli(
        "--dataset", str(strict), "--corpus", str(DATASETS / "corpus"), "--retrieval-only", "--baseline", str(out)
    )
    assert bad.returncode == 1
    assert "THRESHOLD FAILED: hit_rate_at_k" in bad.stderr
