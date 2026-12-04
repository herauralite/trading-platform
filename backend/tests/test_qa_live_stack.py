"""Safety guards of the local live QA stack (backend/scripts/qa_live_stack.py). No database needed."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("qa_live_stack", Path(__file__).resolve().parents[1] / "scripts" / "qa_live_stack.py")
stack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stack)


@pytest.mark.parametrize("url", [
    "postgresql+asyncpg://postgres@db.railway.internal:5432/talitrade_qa",       # not loopback
    "postgresql+asyncpg://u:p@ep-x.neon.tech/talitrade_qa",                       # not loopback
    "postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade",                    # no "qa" in the name
    "postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_test",
])
def test_refuses_anything_but_a_local_qa_database(url, monkeypatch):
    for k in [k for k in __import__("os").environ if k.startswith("RAILWAY_")]:
        monkeypatch.delenv(k)
    with pytest.raises(SystemExit):
        stack.check_target(url)


def test_accepts_a_local_qa_database(monkeypatch):
    for k in [k for k in __import__("os").environ if k.startswith("RAILWAY_")]:
        monkeypatch.delenv(k)
    stack.check_target("postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local")


def test_refuses_inside_a_railway_environment(monkeypatch):
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    with pytest.raises(SystemExit):
        stack.check_target("postgresql+asyncpg://postgres@127.0.0.1:55433/talitrade_qa_local")


def test_identities_are_synthetic_and_discipline_is_limited():
    ids = [v["id"] for v in stack.QA.values()]
    assert len(set(ids)) == 4 and all(i.startswith("9000000") for i in ids)
