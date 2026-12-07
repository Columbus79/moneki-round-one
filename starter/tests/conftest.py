"""用本地输入、独立运行目录和真实检索启动接口测试。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

@pytest.fixture(scope="session")
def client(tmp_path_factory):
    from fastapi.testclient import TestClient

    from kbqa import server

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("VAR_DIR", str(tmp_path_factory.mktemp("var")))
        for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
            patch.delenv(key, raising=False)
        patch.setattr(server, "_service", None)
        with TestClient(server.app) as client:
            yield client
