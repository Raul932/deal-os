import sqlite3
import subprocess
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.api import deps, mocks
from app.api.deps import (
    GoogleDeps,
    analyze_deps,
    fast_llm,
    google_deps,
    image_gen,
    index_deps,
    proof_deps,
    strong_llm,
    track_deps,
)
from app.config import data_dir
from app.graphs.url_analysis import AnalyzeDeps
from app.main import app
from app.models.db import connect, create_tables
from app.models.schemas import Organization
from app.services import cache, images, llm, vault_images
from app.services.cache import JsonValue
from app.services.google_oauth import OAuthConfig
from app.services.indexing import IndexDeps
from app.services.ledger import AudioDeps
from app.services.llm import ModelClient, VisionClient
from app.services.orgs import create_org
from app.services.proof import ProofDeps
from app.services.transcripts import TranscriptSources


@pytest.fixture(autouse=True)
def no_stub_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """SSE stubs stream without pauses in tests."""
    monkeypatch.setattr(mocks, "STUB_EVENT_DELAY_S", 0)


class NoLlm:
    """Stands in for the real client: a test that reaches the LLM without a fake fails."""

    @property
    def model_id(self) -> str:
        return "no-llm"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        raise AssertionError("a test reached the real LLM: inject a fake client")

    def generate_vision(
        self, system: str, user: str, schema: dict[str, JsonValue], images: Sequence[bytes]
    ) -> str:
        raise AssertionError("a test reached the real LLM: inject a fake client")


class NoImages:
    """Stands in for the real image client: a test that reaches it without a fake fails."""

    @property
    def model_id(self) -> str:
        return "no-images"

    def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
        raise AssertionError("a test reached the real image model: inject a fake client")


@pytest.fixture(autouse=True)
def cache_follows_data_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cache is shared through the main checkout (#219): in tests it stays in the test's own
    data folder, never the real one."""
    monkeypatch.setattr(cache, "cache_root", lambda: data_dir() / "cache")


@pytest.fixture(autouse=True)
def fresh_vault_images(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[None]:
    """Vault picture claims are process-wide: every test starts without any. The failures file
    is a tmp path of its own, so no test reads or writes the developer's real one (a test that
    sets DATA_DIR still gets a fresh file next to it)."""
    failures = tmp_path_factory.mktemp("vault-failures") / vault_images.FAILED_FILE
    monkeypatch.setattr(vault_images, "_failures_path", lambda: failures)
    vault_images.reset()
    yield
    vault_images.reset()


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    def client_for(tier: llm.Tier) -> ModelClient:
        return NoLlm()

    def vision_client_for(tier: llm.Tier) -> VisionClient:
        return NoLlm()

    monkeypatch.setattr(llm, "client_for", client_for)
    monkeypatch.setattr(llm, "vision_client_for", vision_client_for)
    monkeypatch.setattr(deps, "client_for", client_for)
    monkeypatch.setattr(images, "image_client", NoImages)


@pytest.fixture(autouse=True)
def no_real_index_clients() -> Iterator[None]:
    """Routes that index creators get no YouTube client and no Apify token unless a test
    overrides `index_deps` with fakes: no test reaches the real services."""
    app.dependency_overrides[index_deps] = lambda: IndexDeps(None, None)
    yield
    app.dependency_overrides.pop(index_deps, None)


def _no_network(request: httpx2.Request) -> httpx2.Response:
    raise AssertionError(f"a test reached the network: {request.url}")


def _no_captions(video_id: str, languages: Sequence[str]) -> JsonValue:
    raise AssertionError("a test reached YouTube captions: override analyze_deps")


def _no_audio(video_id: str, dest_dir: Path) -> Path:
    raise AssertionError("a test downloaded audio: override analyze_deps")


def _no_tools(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    raise AssertionError("a test ran a media tool: override analyze_deps")


def offline_analyze_deps() -> AnalyzeDeps:
    """No YouTube client, no Apify token, no model, no tools, no network."""
    offline = httpx2.Client(transport=httpx2.MockTransport(_no_network))
    sources = TranscriptSources(_no_captions, _no_audio, offline, None)
    return AnalyzeDeps(
        youtube=None,
        tiktok_token=None,
        audio=AudioDeps(sources=sources, collection=None, client=NoLlm()),
        vision=NoLlm(),
        run=_no_tools,
        http=offline,
        ad_client=NoLlm(),
    )


@pytest.fixture(autouse=True)
def no_real_analyze_clients() -> Iterator[None]:
    """`/api/analyze-url` reaches no real service unless a test overrides `analyze_deps`."""
    app.dependency_overrides[analyze_deps] = offline_analyze_deps
    yield
    app.dependency_overrides.pop(analyze_deps, None)


def offline_proof_deps() -> ProofDeps:
    """No YouTube client, no Apify token, no model, no captions, no network."""
    offline = httpx2.Client(transport=httpx2.MockTransport(_no_network))
    sources = TranscriptSources(_no_captions, _no_audio, offline, None)
    return ProofDeps(
        youtube=None,
        tiktok_token=None,
        http=offline,
        audio=AudioDeps(sources=sources, collection=None, client=NoLlm()),
        llm=NoLlm(),
    )


@pytest.fixture(autouse=True)
def no_real_proof_clients() -> Iterator[None]:
    """`POST /api/proof` reaches no real service unless a test overrides `proof_deps` (#131)."""
    app.dependency_overrides[proof_deps] = offline_proof_deps
    yield
    app.dependency_overrides.pop(proof_deps, None)


@pytest.fixture(autouse=True)
def no_real_track_sources() -> Iterator[None]:
    """Reading a catalog track reaches no captions, audio or Groq unless a test overrides
    `track_deps`."""
    offline = httpx2.Client(transport=httpx2.MockTransport(_no_network))
    app.dependency_overrides[track_deps] = lambda: TranscriptSources(
        _no_captions, _no_audio, offline, None
    )
    yield
    app.dependency_overrides.pop(track_deps, None)


def _no_google(request: httpx2.Request) -> httpx2.Response:
    raise AssertionError(f"a test reached Google: {request.url.host}")


@pytest.fixture(autouse=True)
def no_real_google() -> Iterator[None]:
    """No OAuth client and an HTTP client that fails on any request, unless a test calls
    `use_google`."""
    app.dependency_overrides[google_deps] = lambda: GoogleDeps(
        None, httpx2.Client(transport=httpx2.MockTransport(_no_google))
    )
    yield
    app.dependency_overrides.pop(google_deps, None)


GOOGLE_TEST_CONFIG = OAuthConfig(
    "cid", "csecret", "http://localhost:8000/api/connect/youtube/callback"
)


@pytest.fixture
def use_google() -> Callable[[Callable[[httpx2.Request], httpx2.Response]], None]:
    """`use_google(handler)`: the routes get the test OAuth client and Google served by
    `handler`."""

    def use(handler: Callable[[httpx2.Request], httpx2.Response]) -> None:
        http = httpx2.Client(transport=httpx2.MockTransport(handler))
        app.dependency_overrides[google_deps] = lambda: GoogleDeps(GOOGLE_TEST_CONFIG, http)

    return use


@pytest.fixture
def conn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    """A fresh database in a temp directory, with every table created."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    connection = connect()
    create_tables(connection)
    yield connection
    connection.close()


@pytest.fixture
def org(conn: sqlite3.Connection) -> Organization:
    return create_org(conn, "Test Org")


@pytest.fixture
def client(conn: sqlite3.Connection) -> Iterator[TestClient]:
    """The app on the same temp database as `conn`."""
    with TestClient(app) as c:
        yield c


@pytest.fixture
def org_headers(org: Organization) -> dict[str, str]:
    return {"X-Org-Id": str(org.id)}


@pytest.fixture
def use_llm() -> Iterator[list[ModelClient]]:
    """Set `use_llm.append(fake)`; the route gets the last one."""
    clients: list[ModelClient] = []
    app.dependency_overrides[fast_llm] = lambda: clients[-1]
    app.dependency_overrides[strong_llm] = lambda: clients[-1]
    yield clients
    app.dependency_overrides.pop(fast_llm, None)
    app.dependency_overrides.pop(strong_llm, None)


@pytest.fixture
def use_strong_llm() -> Iterator[list[ModelClient]]:
    """Like `use_llm`, for the strong tier."""
    clients: list[ModelClient] = []
    app.dependency_overrides[strong_llm] = lambda: clients[-1]
    yield clients
    app.dependency_overrides.pop(strong_llm, None)


@pytest.fixture
def use_image() -> Iterator[list[images.ImageClient]]:
    """Set `use_image.append(fake)`; the route gets the last one."""
    clients: list[images.ImageClient] = []
    app.dependency_overrides[image_gen] = lambda: clients[-1]
    yield clients
    app.dependency_overrides.pop(image_gen, None)
