import threading

import pytest
from fastapi.testclient import TestClient

from app import main

FLAGS = ["CI", "PYTEST_CURRENT_TEST", "SKIP_EMBEDDING_WARMUP", "DEMO_MODE"]


@pytest.fixture
def allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The warm-up is allowed: pytest itself sets PYTEST_CURRENT_TEST, so the gate is faked."""
    monkeypatch.setattr(main, "_warmup_allowed", lambda: True)


def test_start_warmup_runs_the_warmup_in_a_thread(
    monkeypatch: pytest.MonkeyPatch, allowed: None
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(main, "warm_embedding_model", lambda: calls.append("warm"))
    thread = main.start_warmup()
    assert thread is not None
    thread.join(timeout=5)
    assert calls == ["warm"]


def test_lifespan_schedules_warmup_and_survives_its_failure(
    monkeypatch: pytest.MonkeyPatch, allowed: None
) -> None:
    def boom() -> None:
        raise OSError("offline")

    monkeypatch.setattr(main, "warm_embedding_model", boom)
    started: list[threading.Thread | None] = []
    real = main.start_warmup

    def spy() -> threading.Thread | None:
        thread = real()
        started.append(thread)
        return thread

    monkeypatch.setattr(main, "start_warmup", spy)
    with TestClient(main.app) as c:
        assert c.get("/health").status_code == 200
    assert len(started) == 1
    thread = started[0]
    assert thread is not None
    thread.join(timeout=5)
    assert not thread.is_alive()


@pytest.mark.parametrize("flag", FLAGS)
def test_warmup_skipped_by_flags(monkeypatch: pytest.MonkeyPatch, flag: str) -> None:
    for name in FLAGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(flag, "1")
    assert main._warmup_allowed() is False  # pyright: ignore[reportPrivateUsage]
