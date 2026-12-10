import shutil
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kbqa import rebuild, server
from kbqa.config import load_settings
from kbqa.index import build_index
from kbqa.retriever import Retriever
from kbqa.service import Service


TODAY = date(2026, 9, 1)


def test_chinese_substrings_match_inside_continuous_text(tmp_path):
    (tmp_path / "KB-900_说明.md").write_text("# 寄存物品\n前台登记失物", encoding="utf-8")
    (tmp_path / "KB-901_停车.md").write_text(
        "# 交通指南\n领取停车券需出示收银凭证。", encoding="utf-8"
    )

    hit = Retriever(build_index(tmp_path), TODAY).search("停车券怎么领取？", top_k=1).hits[0]
    assert hit.doc_id == "KB-901"
    assert hit.score > 0


def test_partial_product_alias_matches_english_material(tmp_path):
    (tmp_path / "KB-901_别名.md").write_text(
        "# 商品别名\n| 数据库写法 | 别名 |\n|---|---|\n| 桂花茶Latte | Osmanthus Latte |",
        encoding="utf-8",
    )
    (tmp_path / "KB-902_邮件.txt").write_text(
        "Subject: Osmanthus shipment\n\nThe osmanthus shipment is delayed.", encoding="utf-8"
    )

    hits = Retriever(build_index(tmp_path), TODAY).search("桂花茶那次缺货", top_k=2).hits
    assert any(hit.doc_id == "KB-902" and hit.score > 0 for hit in hits)


def write_policy(root, doc_id, starts, successor=None):
    metadata = f"---\neffective_from: {starts}\n"
    if successor:
        metadata += f"superseded_by: {successor}\n"
    (root / f"{doc_id}_policy.md").write_text(
        metadata + "---\n# 停车券使用说明\n\n停车券可在收银台领取。",
        encoding="utf-8",
    )


def test_public_retrieval_ranks_version_active_during_requested_period(tmp_path):
    write_policy(tmp_path, "KB-900", "2025-04-01", successor="KB-901")
    write_policy(tmp_path, "KB-901", "2026-04-01", successor="KB-902")
    write_policy(tmp_path, "KB-902", "2026-07-01")
    settings = replace(load_settings(), kb_dir=tmp_path, var_dir=tmp_path / "var", today=TODAY)
    service = Service(settings)

    assert service.retrieve("现在如何领取停车券", top_k=1)["results"][0]["doc_id"] == "KB-902"
    assert service.retrieve("2026年5月如何领取停车券", top_k=1)["results"][0]["doc_id"] == "KB-901"
    assert service.retrieve("2026年8月当时怎么领停车券", top_k=1)["results"][0]["doc_id"] == "KB-902"
    assert service.retrieve("2025年如何领取停车券", top_k=1)["results"][0]["doc_id"] == "KB-900"


def test_public_retrieval_fills_top_k_even_after_policy_filtering(tmp_path):
    write_policy(tmp_path, "KB-901", "2026-04-01", successor="KB-902")
    write_policy(tmp_path, "KB-902", "2026-07-01")
    settings = replace(load_settings(), kb_dir=tmp_path, var_dir=tmp_path / "var", today=TODAY)
    service = Service(settings)

    all_results = service.retrieve("现在如何领取停车券", top_k=100)["results"]
    assert len(all_results) == len(service.index.chunks)
    assert len({item["chunk_id"] for item in all_results}) == len(all_results)
    assert all_results[0]["doc_id"] == "KB-902"
    scores = [item["score"] for item in all_results]
    assert scores == sorted(scores, reverse=True)


@pytest.fixture
def isolated_knowledge_base(tmp_path, monkeypatch):
    project_dir = Path(__file__).resolve().parents[2]
    knowledge_base = tmp_path / "knowledge_base"
    shutil.copytree(project_dir / "knowledge_base", knowledge_base)
    monkeypatch.setenv("DATA_DIR", str(project_dir / "data"))
    monkeypatch.setenv("KB_DIR", str(knowledge_base))
    monkeypatch.setenv("VAR_DIR", str(tmp_path / "var"))
    monkeypatch.setenv("TODAY", TODAY.isoformat())
    monkeypatch.setattr(server, "_service", None)
    return knowledge_base


def append_store_alias(knowledge_base, store_id, alias):
    alias_file = next((knowledge_base / "handbook").glob("KB-003_*.md"))
    original = alias_file.read_text(encoding="utf-8")
    store_cell = f"| {store_id} | "
    assert original.count(store_cell) == 1
    alias_file.write_text(
        original.replace(store_cell, f"{store_cell}{alias}、", 1),
        encoding="utf-8",
    )


def write_store_notice(knowledge_base, doc_id, store_id, title, body):
    notice_file = knowledge_base / "notices" / f"{doc_id}_{title}.md"
    notice_file.write_text(
        f"---\nstores: [{store_id}]\n---\n# {title}\n\n{body}\n",
        encoding="utf-8",
    )


def retrieve_after_rebuild(query):
    assert rebuild.main() == 0
    with TestClient(server.app) as client:
        response = client.post("/api/retrieve", json={"query": query, "top_k": 5})
    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert len(results) == 5
    assert len({hit["chunk_id"] for hit in results}) == 5
    scores = [hit["score"] for hit in results]
    assert scores == sorted(scores, reverse=True)
    return {hit["doc_id"]: hit for hit in results}


@pytest.mark.parametrize("revenue_notes", [0, 5], ids=["reported-case", "same-store-revenue"])
def test_public_retrieval_finds_new_store_notice_by_alias(isolated_knowledge_base, revenue_notes):
    append_store_alias(isolated_knowledge_base, "S04", "三明治店")
    write_store_notice(
        isolated_knowledge_base, "KB-901", "S04", "营业时间调整通知",
        "自 2026-08-22 起，周五、周六营业至 22:00。",
    )
    for offset in range(revenue_notes):
        write_store_notice(
            isolated_knowledge_base, f"KB-{920 + offset}", "S04", f"门店周报 {offset + 1}",
            "本周周五营业额环比提升。周五营业额计算以台账为准，下个周五登记营业额。",
        )

    hits = retrieve_after_rebuild("三明治店周五开到几点")
    scores = {doc_id: hit["score"] for doc_id, hit in hits.items()}

    assert "KB-901" in hits, f"Top 5 {scores}"
    assert hits["KB-901"]["score"] > 0
    assert "22:00" in hits["KB-901"]["text"]


def test_public_retrieval_prefers_matching_store_and_topic(isolated_knowledge_base):
    append_store_alias(isolated_knowledge_base, "S03", "蒸笼食堂")
    write_store_notice(
        isolated_knowledge_base, "KB-915", "S03", "周末服务调整",
        "自 2026-08-29 起，周六营业至 21:30。",
    )
    write_store_notice(
        isolated_knowledge_base, "KB-916", "S05", "周六营业时间",
        "周六营业到几点？周六营业到 20:00。",
    )
    write_store_notice(
        isolated_knowledge_base, "KB-917", "S03", "取餐柜清洁安排",
        "蒸笼食堂每周六晚 21:30 清洁取餐柜，请将抹布放回置物架。",
    )

    hits = retrieve_after_rebuild("蒸笼食堂周六营业到几点")
    scores = {doc_id: hit["score"] for doc_id, hit in hits.items()}

    assert "KB-915" in scores, f"Top 5 {scores}"
    assert "21:30" in hits["KB-915"]["text"]
    assert scores["KB-915"] > max(0, scores.get("KB-916", 0), scores.get("KB-917", 0)), f"Top 5 {scores}"
