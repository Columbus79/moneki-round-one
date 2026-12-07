from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from kbqa import server
from kbqa.config import load_settings
from kbqa.index import build_index, load_index
from kbqa.loader import load_knowledge_base
from kbqa.service import Service


def test_numbered_markdown_txt_and_html_are_indexable(tmp_path):
    (tmp_path / "README.md").write_text("---\ndoc_id: KB-999\n---\n说明", encoding="utf-8")
    (tmp_path / "KB-901_手册.md").write_text(
        "---\ndoc_id: KB-777\n---\n# 报表手册\n\n正式内容", encoding="utf-8"
    )
    (tmp_path / "KB-902_通知.txt").write_bytes("营业时间调整\n晚间延长开放".encode("gb18030"))
    (tmp_path / "KB-903_帮助.html").write_text(
        "<head><title>门店帮助</title><meta charset='utf-8'></head>"
        "<main><h1>订座</h1><p>可提前预约</p><script>hiddenMarker()</script></main>",
        encoding="utf-8",
    )
    (tmp_path / "KB-904_不支持.bin").write_bytes(b"irrelevant")

    documents, _ = load_knowledge_base(tmp_path)
    by_id = {doc.doc_id: doc for doc in documents}
    assert set(by_id) == {"KB-901", "KB-902", "KB-903"}
    assert "晚间延长开放" in by_id["KB-902"].text
    assert "可提前预约" in by_id["KB-903"].text
    assert "hiddenMarker" not in by_id["KB-903"].text


def test_index_includes_all_sections_of_a_document(tmp_path):
    (tmp_path / "KB-901_手册.md").write_text(
        "# 运营手册\n\n## 财务备案\n\n保留备案凭证\n\n## 库存核对\n\n盘点库存数量", encoding="utf-8"
    )

    chunks = build_index(tmp_path).chunks_of("KB-901")
    assert len(chunks) >= 2
    assert len({chunk.chunk_id for chunk in chunks}) == len(chunks)
    assert any("保留备案凭证" in chunk.source_text for chunk in chunks)
    assert any("盘点库存数量" in chunk.source_text for chunk in chunks)


def test_index_cache_detects_same_size_edit_addition_and_deletion(tmp_path):
    corpus = tmp_path / "knowledge"
    corpus.mkdir()
    cache = tmp_path / "index.json"
    doc = corpus / "KB-901_手册.md"
    doc.write_text("# 营业规则\n上午开放", encoding="utf-8")
    original = load_index(corpus, cache)
    assert load_index(corpus, cache).key == original.key

    doc.write_text("# 营业规则\n下午开放", encoding="utf-8")
    edited = load_index(corpus, cache)
    assert edited.key != original.key
    assert "下午开放" in edited.texts["KB-901"]

    added = corpus / "KB-902_补充.md"
    added.write_text("# 补充提醒\n周末预约", encoding="utf-8")
    expanded = load_index(corpus, cache)
    assert expanded.key != edited.key
    assert "KB-902" in expanded.docs_meta

    added.unlink()
    removed = load_index(corpus, cache)
    assert removed.key != expanded.key
    assert "KB-902" not in removed.docs_meta


def test_health_reports_documents_in_index(tmp_path, monkeypatch):
    (tmp_path / "README.md").write_text("# 目录说明", encoding="utf-8")
    (tmp_path / "KB-901_手册.md").write_text("# 营业规则\n上午开放", encoding="utf-8")
    (tmp_path / "KB-902_不支持.bin").write_bytes(b"not a document")
    settings = replace(load_settings(), kb_dir=tmp_path, var_dir=tmp_path / "var")
    service = Service(settings)
    monkeypatch.setattr(server, "service", lambda: service)

    with TestClient(server.app) as client:
        response = client.get("/api/health")
    assert response.json()["kb_docs"] == 1
    assert response.json()["kb_chunks"] == len(service.index.chunks)
    assert settings.index_path.parent == Path(settings.var_dir)
