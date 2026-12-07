from dataclasses import replace
from datetime import date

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
