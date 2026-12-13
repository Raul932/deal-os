"""Post-campaign proof (#131 Part C, #41): the checks and the run, with fake clients. No test
reaches YouTube, Apify or a model."""

import json
import sqlite3
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.graphs.inbound import audit_exposures
from app.models.schemas import (
    CreatorCreate,
    CreatorEdit,
    OfferPatch,
    OfferTier,
    Organization,
    ProofReport,
    ProofRequest,
)
from app.services import cache, pricing
from app.services.cache import JsonValue
from app.services.content import IngestedPost
from app.services.ledger import AudioDeps
from app.services.llm import LlmValidationError
from app.services.offers import get_offer, save_offer, update_offer
from app.services.orgs import add_creator
from app.services.post_url import UnsupportedUrlError
from app.services.proof import (
    NOT_ON_CHANNEL,
    TIKTOK_NOTE,
    ProofDemoMiss,
    ProofDeps,
    ProofNotFound,
    ProofNotWon,
    check_disclosure,
    check_messages,
    check_tracking,
    run_proof,
    split_sentiment,
)
from app.services.severity import AskingBrand
from app.services.tiktok_apify import parse_items
from app.services.tracking import tracked_link
from app.services.transcripts import Chunk, TranscriptLine, TranscriptSources
from app.services.youtube import YouTubeClient
from tests.test_offers import YOUTUBE_FORMATS, sample_offer

NOW = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
VIDEO_ID = "dQw4w9WgXcQ"
YOUTUBE_URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
TIKTOK_URL = "https://www.tiktok.com/@mara.stan/video/7312345678901234567"
MESSAGE = "Pepsi Max: gust maxim, zero zahăr"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()


class Answers:
    """A model that answers with each JSON in turn, the last one again after that."""

    def __init__(self, *answers: Any) -> None:
        self.answers = [json.dumps(a) for a in answers]
        self.users: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake-proof"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(user)
        return self.answers[min(len(self.users), len(self.answers)) - 1]


class NoModel:
    @property
    def model_id(self) -> str:
        return "no-model"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        raise AssertionError("no model call expected")


# --- The tracked link and the code ----------------------------------------------------------

LINK = tracked_link("https://www.pepsi.ro/zero", "Pepsi", 42, "Majii")
CODE = "MAJII42"


def test_link_only() -> None:
    found = check_tracking(f"Comandă aici: {LINK} 🔥", LINK, CODE)
    assert (found.link_found, found.code_found) == (True, False)
    assert found.quote is not None and "pepsi.ro/zero" in found.quote
    assert found.quote.endswith("[tracked link]")
    pasted = check_tracking("link: pepsi.ro/zero?utm_source=majii&x=1", LINK, CODE)
    assert pasted.link_found


def test_code_only() -> None:
    found = check_tracking("Folosește codul majii42 la checkout!", LINK, CODE)
    assert (found.link_found, found.code_found) == (False, True)
    assert found.quote == "Folosește codul majii42 la checkout! [promo code]"


def test_both_quote_the_first_hit() -> None:
    found = check_tracking(f"Cod MAJII42, link {LINK}", LINK, CODE)
    assert (found.link_found, found.code_found) == (True, True)
    assert found.quote is not None and found.quote.endswith("[promo code]")


def test_a_landing_with_its_own_utm_source_gives_the_creator_a_link_of_their_own() -> None:
    """I3: the creator's `utm_source` replaces the landing's; nobody else's link, nor the bare
    landing, counts as this creator's."""
    landing = "https://www.pepsi.ro/zero?utm_source=newsletter&a=1"
    mine = tracked_link(landing, "Pepsi", 42, "Majii")
    other = tracked_link(landing, "Pepsi", 42, "Bravo")
    assert mine.count("utm_source=") == 1 and "a=1" in mine and "newsletter" not in mine
    assert check_tracking(f"vezi {mine}", mine, CODE).link_found
    assert not check_tracking(f"vezi {other}", mine, CODE).link_found
    assert not check_tracking(f"vezi {landing}", mine, CODE).link_found
    assert not check_tracking("vezi https://www.pepsi.ro/zero", mine, CODE).link_found


def test_neither() -> None:
    text = "Pepsi e super. Cod MAJII421, link https://www.pepsi.ro/zero?utm_source=other"
    found = check_tracking(text, LINK, CODE)
    assert (found.link_found, found.code_found, found.quote) == (False, False, None)
    assert not check_tracking(f"{LINK}", None, CODE).link_found  # no landing page, no link


# --- The mandatory messages -----------------------------------------------------------------

CHUNKS = [
    Chunk(
        0,
        30,
        (
            TranscriptLine(2.0, "salut tuturor"),
            TranscriptLine(23.0, "pepsi max gust maxim"),
            TranscriptLine(25.5, "zero zahar serios"),
        ),
    ),
    Chunk(60, 90, (TranscriptLine(61.0, "acum mergem la mare"),)),
]
CAPTION = "Vara cu Pepsi Max\nZero zahăr, gust maxim #ad"


def verdict(found: bool, candidate: int | None = None, quote: str | None = None) -> Any:
    return {"verdicts": [{"message": 0, "found": found, "candidate": candidate, "quote": quote}]}


def test_a_message_found_with_its_chunks_second() -> None:
    model = Answers(verdict(True, 0, "pepsi max gust maxim zero zahar"))
    [check] = check_messages([MESSAGE], CHUNKS, CAPTION, client=model)
    assert (check.message, check.found) == (MESSAGE, True)
    assert check.quote == "pepsi max gust maxim zero zahar"
    assert check.timestamp_sec == 23
    assert "MESSAGE 0: Pepsi Max" in model.users[0]
    assert "CANDIDATE 0 (video 0:00-0:30)" in model.users[0]
    assert "CANDIDATE 2 (description)" in model.users[0]


def test_a_message_in_the_description_has_no_second() -> None:
    model = Answers(verdict(True, 2, "Zero zahăr, gust maxim"))
    [check] = check_messages([MESSAGE], CHUNKS, CAPTION, client=model)
    assert check.found and check.timestamp_sec is None


def test_an_invented_quote_is_rejected_and_retried() -> None:
    model = Answers(
        verdict(True, 0, "pepsi e cea mai buna"), verdict(True, 0, "pepsi max gust maxim")
    )
    [check] = check_messages([MESSAGE], CHUNKS, CAPTION, client=model)
    assert len(model.users) == 2
    assert "the quote is not in candidate 0" in model.users[1]
    assert check.quote == "pepsi max gust maxim" and check.timestamp_sec == 23


def test_a_quote_invented_twice_fails() -> None:
    model = Answers(verdict(True, 1, "pepsi max gust maxim"))  # wrong candidate
    with pytest.raises(LlmValidationError):
        check_messages([MESSAGE], CHUNKS, CAPTION, client=model)


def test_a_message_not_found() -> None:
    [check] = check_messages([MESSAGE], CHUNKS, CAPTION, client=Answers(verdict(False)))
    assert (check.found, check.quote, check.timestamp_sec) == (False, None, None)


def test_no_message_or_no_text_asks_no_model() -> None:
    assert check_messages([], CHUNKS, CAPTION, client=NoModel()) == []
    [check] = check_messages([MESSAGE], [], "  ", client=NoModel())
    assert not check.found


# --- The disclosure -------------------------------------------------------------------------


def _post(**fields: Any) -> IngestedPost:
    base: dict[str, Any] = {
        "platform": "youtube",
        "external_id": VIDEO_ID,
        "url": YOUTUBE_URL,
        "posted_at": "2026-12-10T18:00:00Z",
        "views": 140_000,
        "comments_count": 310,
    }
    return IngestedPost(**(base | fields))


def test_a_label_on_the_description() -> None:
    assert check_disclosure(_post(caption="Vara cu Pepsi #ad")) == (True, "#ad")
    assert check_disclosure(_post(title="Parteneriat plătit cu Pepsi")) == (
        True,
        "Parteneriat plătit",
    )
    assert check_disclosure(_post(caption="Pepsi", is_sponsored=True)) == (True, "platform label")
    assert check_disclosure(_post(caption="Folosiți cod de reducere")) == (False, None)


# --- The comments ---------------------------------------------------------------------------


def labels(spec: Sequence[tuple[str, str, int]]) -> Any:
    out: list[dict[str, Any]] = []
    for about, sentiment, count in spec:
        for _ in range(count):
            out.append({"comment": len(out), "about": about, "sentiment": sentiment})
    return {"labels": out}


SPLIT_100 = [
    ("sponsor", "positive", 18),
    ("sponsor", "neutral", 9),
    ("sponsor", "negative", 3),
    ("creator", "positive", 49),
    ("creator", "neutral", 14),
    ("creator", "negative", 7),
]


def test_100_labelled_comments_split_by_count() -> None:
    comments = [f"comentariul {i}" for i in range(100)]
    sponsor, creator = split_sentiment(comments, "Pepsi", client=Answers(labels(SPLIT_100)))
    assert sponsor.comments + creator.comments == 100
    assert (sponsor.comments, sponsor.positive, sponsor.neutral, sponsor.negative) == (
        30,
        0.6,
        0.3,
        0.1,
    )
    assert (creator.comments, creator.positive, creator.neutral, creator.negative) == (
        70,
        0.7,
        0.2,
        0.1,
    )


def test_shares_round_to_four_places() -> None:
    spec = [("sponsor", "positive", 1), ("sponsor", "negative", 2)]
    sponsor, creator = split_sentiment(["a", "b", "c"], "Pepsi", client=Answers(labels(spec)))
    assert (sponsor.positive, sponsor.negative) == (0.3333, 0.6667)
    assert (creator.comments, creator.positive, creator.neutral, creator.negative) == (0, 0, 0, 0)


def test_a_missing_label_is_asked_again() -> None:
    short = {"labels": [{"comment": 0, "about": "sponsor", "sentiment": "positive"}]}
    full = labels([("sponsor", "positive", 1), ("creator", "neutral", 1)])
    model = Answers(short, full)
    sponsor, creator = split_sentiment(["Pepsi e bun", "ce vlog"], "Pepsi", client=model)
    assert len(model.users) == 2
    assert (sponsor.comments, creator.comments) == (1, 1)


def test_no_comments_asks_no_model() -> None:
    sponsor, creator = split_sentiment([], "Pepsi", client=NoModel())
    assert sponsor.comments == creator.comments == 0
    assert (sponsor.positive, sponsor.neutral, sponsor.negative) == (0.0, 0.0, 0.0)


# --- Likes on both platforms ----------------------------------------------------------------


def test_youtube_likes() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        item = {
            "id": VIDEO_ID,
            "snippet": {"channelId": "UC1", "title": "t"},
            "statistics": {"viewCount": "182000", "likeCount": "5200", "commentCount": "310"},
        }
        return httpx2.Response(200, json={"items": [item]})

    meta = YouTubeClient("KEY", httpx2.Client(transport=httpx2.MockTransport(handler))).video(
        VIDEO_ID
    )
    assert meta is not None and (meta.post.views, meta.post.likes) == (182_000, 5_200)


def test_tiktok_likes() -> None:
    raw = json.loads((FIXTURES / "tiktok" / "profile.json").read_text(encoding="utf-8"))
    by_id = {p.external_id: p for p in parse_items(raw)}
    assert by_id[raw[0]["id"]].likes == raw[0]["diggCount"] == 1000


# --- The run --------------------------------------------------------------------------------


class RunModel:
    """Answers the message check and the comment labels, by prompt."""

    def __init__(self, messages: Any, comments: Any) -> None:
        self.messages = json.dumps(messages)
        self.comments = json.dumps(comments)

    @property
    def model_id(self) -> str:
        return "fake-proof-run"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        return self.messages if "mandatory messages" in system else self.comments


def _offline() -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f"no network call expected: {request.url}")

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def _no_download(video_id: str, dest_dir: Path) -> Path:
    raise AssertionError("no audio download expected")


CAPTIONS: JsonValue = {
    "language": "ro",
    "lines": [
        {"start": 2.0, "text": "salut tuturor"},
        {"start": 23.0, "text": "pepsi max gust maxim"},
        {"start": 25.5, "text": "zero zahar serios"},
    ],
}
COMMENTS = ["Pepsi Max e cel mai bun", "ce vlog fain", "iar reclama?"]
COMMENT_LABELS = labels(
    [("sponsor", "positive", 1), ("creator", "positive", 1), ("sponsor", "negative", 1)]
)


def youtube_client(
    *,
    channel_id: str = "UC1",
    views: str = "140000",
    description: str = "Vara cu Pepsi #ad",
    video_id: str = VIDEO_ID,
    refresh: bool = True,
) -> YouTubeClient:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/videos"):
            item = {
                "id": video_id,
                "snippet": {
                    "publishedAt": "2026-12-10T18:00:00Z",
                    "channelId": channel_id,
                    "title": "Vara cu Pepsi Max",
                    "description": description,
                },
                "statistics": {"viewCount": views, "likeCount": "5200", "commentCount": "310"},
            }
            return httpx2.Response(200, json={"items": [item]})
        if request.url.path.endswith("/commentThreads"):
            threads = [
                {
                    "id": f"t{i}",
                    "snippet": {"topLevelComment": {"snippet": {"textOriginal": text}}},
                }
                for i, text in enumerate(COMMENTS)
            ]
            return httpx2.Response(200, json={"items": threads})
        return httpx2.Response(404)

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    return YouTubeClient("KEY", http, refresh=refresh)


def tiktok_http() -> httpx2.Client:
    items = json.loads((FIXTURES / "apify" / "tiktok_post.json").read_text(encoding="utf-8"))

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(201, json=items)

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def proof_deps(
    *, youtube: YouTubeClient | None = None, http: httpx2.Client | None = None
) -> ProofDeps:
    sources = TranscriptSources(
        lambda video_id, languages: CAPTIONS, _no_download, _offline(), None
    )
    return ProofDeps(
        youtube=youtube or youtube_client(),
        tiktok_token="TOKEN",
        http=http or _offline(),
        audio=AudioDeps(sources=sources, collection=None),
        llm=RunModel(verdict(True, 0, "pepsi max gust maxim zero zahar"), COMMENT_LABELS),
    )


def won_deal(
    conn: sqlite3.Connection, org: Organization, *, won: bool = True, posts: int = 1
) -> tuple[int, int]:
    """A Pepsi deal with Majii (€3,500.00, 100,000 median views) included and Bravo on the
    Bench. Returns (offer id, Majii's creator id)."""
    majii = add_creator(
        conn,
        org.id,
        CreatorCreate(name="Majii", youtube_channel_id="UC1", tiktok_handle="@mara.stan"),
    )[0].id
    bench = add_creator(conn, org.id, CreatorCreate(name="Bravo"))[0].id
    base = sample_offer()
    alpha, bravo = base.tier1.creators  # 100,000 median views each; Bravo left out at the run
    tier1 = OfferTier(
        creators=[
            alpha.model_copy(
                update={
                    "creator_id": majii,
                    "name": "Majii",
                    "price_eur": 3500.0,
                    "cpm_eur": 35.0,
                    "main_platform": "youtube",
                    "formats": YOUTUBE_FORMATS,
                }
            ),
            bravo.model_copy(update={"creator_id": bench}),
        ],
        slots=[],
        internal_assets=[],
        total_eur=3500.0,
    )
    brief = base.parsed_brief.model_copy(update={"mandatory_messages": [MESSAGE]})
    offer = base.model_copy(update={"tier1": tier1, "excluded": [], "parsed_brief": brief})
    saved = save_offer(conn, org.id, offer)
    status = "won" if won else "sent"
    edits = {majii: CreatorEdit(included=True, deliverables={"youtube_integration": posts})}
    patch = OfferPatch(status=status, edits=edits if posts > 1 else None)
    assert update_offer(conn, org.id, saved.id, patch, NOW) is not None
    return saved.id, majii


def _run(
    conn: sqlite3.Connection, org: Organization, offer_id: int, creator_id: int, **deps: Any
) -> ProofReport:
    request = ProofRequest(
        offer_id=offer_id, creator_id=creator_id, url=deps.pop("url", YOUTUBE_URL)
    )
    return run_proof(conn, org.id, request, proof_deps(**deps), NOW)


def test_actual_cpm(conn: sqlite3.Connection, org: Organization) -> None:
    """C2: €3,500.00 over 140,000 actual views = €25.00; over 100,000 projected = €35.00."""
    assert pricing.offer_cpm(3500.0, 140_000) == 25.0
    assert pricing.offer_cpm(3500.0, 100_000) == 35.0
    offer_id, majii = won_deal(conn, org)
    report = _run(conn, org, offer_id, majii)
    assert (report.views, report.likes, report.comments) == (140_000, 5_200, 310)
    assert (report.projected_views, report.price_eur) == (100_000, 3500.0)
    assert (report.actual_cpm_eur, report.projected_cpm_eur) == (25.0, 35.0)
    assert report.platform == "youtube" and report.url == YOUTUBE_URL
    assert report.checked_at == NOW
    [message] = report.messages
    assert message.found and message.timestamp_sec == 23
    assert (report.disclosure_found, report.disclosure_term) == (True, "#ad")
    assert report.sponsor_sentiment is not None and report.creator_sentiment is not None
    assert (report.sponsor_sentiment.comments, report.creator_sentiment.comments) == (2, 1)
    assert (report.sponsor_sentiment.positive, report.sponsor_sentiment.negative) == (0.5, 0.5)


def test_the_report_says_where_the_code_is(conn: sqlite3.Connection, org: Organization) -> None:
    """C3: the code in the description is found and quoted; with no landing page, a note."""
    offer_id, majii = won_deal(conn, org)
    code = f"MAJII{offer_id}"
    report = _run(
        conn, org, offer_id, majii, youtube=youtube_client(description=f"Codul {code} #ad")
    )
    assert (report.link_found, report.code_found) == (False, True)
    assert report.tracking_quote is not None
    assert report.tracking_quote.startswith(f"Vara cu Pepsi Max Codul {code} #ad")
    assert report.tracking_quote.endswith("[promo code]")
    assert "No landing page on the deal: only the promo code was looked for" in report.notes


def test_report_is_stored_and_read_with_the_offer(
    conn: sqlite3.Connection, org: Organization
) -> None:
    offer_id, majii = won_deal(conn, org)
    report = _run(conn, org, offer_id, majii)
    offer = get_offer(conn, org.id, offer_id)
    assert offer is not None and offer.proofs == [report]


def test_a_second_check_replaces_the_report(conn: sqlite3.Connection, org: Organization) -> None:
    offer_id, majii = won_deal(conn, org)
    _run(conn, org, offer_id, majii)
    again = _run(conn, org, offer_id, majii, youtube=youtube_client(views="175000"))
    offer = get_offer(conn, org.id, offer_id)
    assert offer is not None and offer.proofs == [again]
    assert again.views == 175_000 and again.actual_cpm_eur == 20.0
    rows = conn.execute("SELECT COUNT(*) FROM proof_reports").fetchone()[0]
    assert rows == 1


def test_new_exposure_hard_blocks_the_competitor(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """The proof writes one paid Pepsi exposure: a Coca-Cola brief then hard-blocks Majii."""
    offer_id, majii = won_deal(conn, org)
    report = _run(conn, org, offer_id, majii)
    exposure = report.new_exposure
    assert exposure is not None
    assert (exposure.brand, exposure.category, exposure.exposure_type) == (
        "Pepsi",
        "soft_drinks",
        "paid_ad",
    )
    assert (exposure.creator_id, exposure.post_url, exposure.confidence) == (
        majii,
        YOUTUBE_URL,
        1.0,
    )
    coke = AskingBrand("Coca-Cola", (), ("Pepsi",), 60, ())
    audits = audit_exposures(conn, org.id, [majii], coke, date(2026, 12, 13), "")
    assert audits[majii].severity == "hard_block"
    # A second check updates the same ledger row.
    again = _run(conn, org, offer_id, majii)
    assert again.new_exposure is not None and again.new_exposure.id == exposure.id


def test_post_on_another_channel_writes_no_exposure(
    conn: sqlite3.Connection, org: Organization
) -> None:  # Review Focus 5
    offer_id, majii = won_deal(conn, org)
    report = _run(conn, org, offer_id, majii, youtube=youtube_client(channel_id="UC-someone"))
    assert report.new_exposure is None
    assert NOT_ON_CHANNEL.format(name="Majii") in report.notes
    assert "This post is not on Majii's channel" in report.notes
    assert conn.execute("SELECT COUNT(*) FROM brand_exposures").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM content_items").fetchone()[0] == 0
    assert report.views == 140_000  # the figures are still reported


def test_tiktok_report_has_no_sentiment_and_says_so(
    conn: sqlite3.Connection, org: Organization
) -> None:
    offer_id, majii = won_deal(conn, org)
    report = _run(conn, org, offer_id, majii, url=TIKTOK_URL, http=tiktok_http())
    assert report.platform == "tiktok"
    assert (report.views, report.comments, report.likes) == (48_000, 120, None)
    assert report.sponsor_sentiment is None and report.creator_sentiment is None
    assert TIKTOK_NOTE in report.notes
    assert TIKTOK_NOTE == "No transcript or comment sentiment for TikTok"
    assert (report.disclosure_found, report.disclosure_term) == (True, "platform label")
    assert report.new_exposure is not None  # the handle matches, case and @ ignored


def test_zero_views_gives_no_cpm(conn: sqlite3.Connection, org: Organization) -> None:
    offer_id, majii = won_deal(conn, org)
    report = _run(conn, org, offer_id, majii, youtube=youtube_client(views="0"))
    assert report.actual_cpm_eur is None and report.projected_cpm_eur == 35.0


def test_refusals_store_nothing(conn: sqlite3.Connection, org: Organization) -> None:
    sent_id, majii = won_deal(conn, org, won=False)
    with pytest.raises(ProofNotWon):
        _run(conn, org, sent_id, majii)
    offer_id = conn.execute("SELECT MAX(id) FROM offers").fetchone()[0]
    with pytest.raises(ProofNotFound):
        _run(conn, org, offer_id + 1, majii)
    bench = conn.execute("SELECT id FROM creators WHERE name = 'Bravo'").fetchone()[0]
    won = update_offer(conn, org.id, sent_id, OfferPatch(status="won"), NOW)
    assert won is not None and won.status == "won"
    with pytest.raises(ProofNotFound):
        _run(conn, org, sent_id, bench)
    with pytest.raises(UnsupportedUrlError):
        _run(conn, org, sent_id, majii, url="https://www.instagram.com/p/Cx1/")
    assert conn.execute("SELECT COUNT(*) FROM proof_reports").fetchone()[0] == 0


def test_a_recheck_with_another_post_replaces_the_first_exposure(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """I4: the wrong video, then the right one: the ledger keeps one paid exposure, for the
    right one. The same post again stays one row."""
    offer_id, majii = won_deal(conn, org)
    wrong = _run(conn, org, offer_id, majii)
    right_url = "https://www.youtube.com/watch?v=abcdefghijk"
    right = _run(
        conn,
        org,
        offer_id,
        majii,
        url=right_url,
        youtube=youtube_client(video_id="abcdefghijk"),
    )
    assert wrong.new_exposure is not None and right.new_exposure is not None
    assert right.new_exposure.content_item_id != wrong.new_exposure.content_item_id
    rows = conn.execute("SELECT evidence_url FROM brand_exposures").fetchall()
    assert [r["evidence_url"] for r in rows] == [right_url]
    again = _run(
        conn,
        org,
        offer_id,
        majii,
        url=right_url,
        youtube=youtube_client(video_id="abcdefghijk"),
    )
    assert again.new_exposure is not None and again.new_exposure.id == right.new_exposure.id
    assert conn.execute("SELECT COUNT(*) FROM brand_exposures").fetchone()[0] == 1
    # A check that finds the post on another channel removes the exposure too.
    off = _run(conn, org, offer_id, majii, youtube=youtube_client(channel_id="UC-someone"))
    assert off.new_exposure is None
    assert conn.execute("SELECT COUNT(*) FROM brand_exposures").fetchone()[0] == 0


def test_demo_mode_reads_the_cache_and_a_miss_is_a_demo_miss(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S2: with DEMO_MODE the proof reads the cache (no forced refresh); an uncached post is a
    ProofDemoMiss, not a 502."""
    offer_id, majii = won_deal(conn, org)
    monkeypatch.setenv("DEMO_MODE", "1")
    with pytest.raises(ProofDemoMiss):
        _run(conn, org, offer_id, majii, youtube=youtube_client(refresh=False))
    monkeypatch.delenv("DEMO_MODE")
    _run(conn, org, offer_id, majii, youtube=youtube_client(refresh=False))  # warms the cache
    monkeypatch.setenv("DEMO_MODE", "1")
    report = _run(conn, org, offer_id, majii, youtube=youtube_client(refresh=False))
    assert report.views == 140_000


def test_projected_views_and_cpm_follow_the_package(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """I2: 3 posts × 100,000 median views = 300,000 projected views, and €10,500.00 over them
    is the deal page's CPM (€35.00), not €105.00 (the package price over one post's views)."""
    offer_id, majii = won_deal(conn, org, posts=3)
    report = _run(conn, org, offer_id, majii)
    assert report.price_eur == 10_500.0
    assert report.projected_views == 300_000
    assert report.projected_cpm_eur == pricing.offer_cpm(10_500.0, 300_000) == 35.0
    deal = get_offer(conn, org.id, offer_id)
    assert deal is not None and deal.reach is not None
    assert (report.projected_views, report.projected_cpm_eur) == (
        deal.reach.projected_views,
        deal.reach.cpm_eur,
    )
    assert report.actual_cpm_eur == 75.0  # the package price over the one post's views
