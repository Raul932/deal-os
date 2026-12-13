"""The analyzer's ad check: evidence checks, model input, merge and verdict (#183)."""

from app.models.schemas import AdBrand
from app.services.ad_detection import AdFindings, ModelBrand, ModelEvidence, check_evidence
from app.services.content import IngestedPost
from app.services.detection import Brand, BrandTerm, VisualFinding
from app.services.transcripts import Chunk, TranscriptLine, chunk_transcript

RED_BULL = Brand("Red Bull", "energy_drinks", (BrandTerm("Red Bull", "Red Bull", "word"),))
GLOVO = Brand("Glovo", "food_delivery", (BrandTerm("Glovo", "Glovo", "word"),))
LIDL = Brand("Lidl", "retail", (BrandTerm("Lidl", "Lidl", "word"),))

RED_BULL_CHUNKS = chunk_transcript(
    [
        TranscriptLine(2.0, "salut tuturor"),
        TranscriptLine(61.4, "multumim red bull pentru"),
        TranscriptLine(64.0, "sustinere"),
    ]
)


def post(
    title: str | None = "Vlog", caption: str | None = "", sponsored: bool = False
) -> IngestedPost:
    return IngestedPost(
        platform="youtube",
        external_id="vid1",
        url="https://www.youtube.com/watch?v=vid1",
        title=title,
        caption=caption,
        posted_at="2026-12-01T10:00:00Z",
        views=None,
        comments_count=None,
        is_sponsored=sponsored,
    )


def findings(
    brand: str,
    source: str,
    *quotes: str,
    ts: int | None = None,
    tiles: tuple[int | None, ...] = (),
    kind: str = "promotional",
) -> AdFindings:
    evidence = [
        ModelEvidence.model_validate(
            {
                "source": source,
                "quote": q,
                "timestamp_sec": ts,
                "tile_index": tiles[i] if i < len(tiles) else None,
            }
        )
        for i, q in enumerate(quotes)
    ]
    return AdFindings(
        brands=[ModelBrand.model_validate({"brand": brand, "kind": kind, "evidence": evidence})]
    )


def chunks_saying(*lines: tuple[float, str]) -> list[Chunk]:
    return chunk_transcript([TranscriptLine(s, t) for s, t in lines])


def seen(brand: str, tile: int, description: str) -> VisualFinding:
    return VisualFinding(
        brand=brand, tile_index=tile, kind="product", description=description, confidence=0.9
    )


def first(kept: list[AdBrand]) -> AdBrand:
    assert kept
    return kept[0]


def test_speech_quote_takes_the_caption_second() -> None:
    kept, dropped = check_evidence(
        findings("Red Bull", "speech", "multumim red bull pentru sustinere", ts=99),
        post(),
        RED_BULL_CHUNKS,
        [],
        [RED_BULL],
    )
    brand = first(kept)
    assert brand.evidence[0].timestamp_sec == 61 and brand.in_catalog and dropped == 0


def test_quote_not_in_the_post_is_dropped() -> None:
    kept, dropped = check_evidence(
        findings("Brand X", "speech", "foloseste codul X10"), post(), RED_BULL_CHUNKS, [], []
    )
    assert kept == [] and dropped == 1


def test_misspelled_brand_in_captions_is_kept() -> None:
    kept, _ = check_evidence(
        findings("Glovo", "speech", "comandati de pe globo"),
        post(),
        chunks_saying((5.0, "comandati de pe globo")),
        [],
        [GLOVO],
    )
    assert [b.brand for b in kept] == ["Glovo"]


def test_description_quote_folds_diacritics_and_whitespace() -> None:
    p = post(caption="Cod de reducere:\nGLOVO20 la prima comandă")
    kept, _ = check_evidence(
        findings("Glovo", "description", "cod de reducere: glovo20 la prima comanda"),
        p,
        [],
        [],
        [GLOVO],
    )
    assert first(kept).evidence[0].source == "description"


def test_title_quote_is_checked_against_the_title() -> None:
    kept, dropped = check_evidence(
        findings("Glovo", "title", "Haul Glovo", "nu e in titlu"),
        post(title="Haul GLOVO"),
        [],
        [],
        [GLOVO],
    )
    assert len(first(kept).evidence) == 1 and dropped == 1


def test_repeated_quote_uses_the_line_in_the_models_piece() -> None:
    chunks = chunks_saying((10.0, "multumim red bull"), (95.0, "multumim red bull"))
    kept, _ = check_evidence(
        findings("Red Bull", "speech", "multumim red bull", ts=97), post(), chunks, [], [RED_BULL]
    )
    assert first(kept).evidence[0].timestamp_sec == 95


def test_screen_evidence_must_match_a_vision_item() -> None:
    kept, dropped = check_evidence(
        findings("Lidl", "screen", "Lidl bag", "Lidl bag", tiles=(4, 2)),
        post(),
        [],
        [seen("Lidl", 4, "Lidl bag on the counter")],
        [LIDL],
    )
    assert [e.tile_index for e in first(kept).evidence] == [4] and dropped == 1


def test_screen_evidence_without_a_tile_takes_the_items_tile() -> None:
    kept, _ = check_evidence(
        findings("Lidl", "screen", "Lidl"), post(), [], [seen("Lidl", 6, "shopping bag")], [LIDL]
    )
    assert first(kept).evidence[0].tile_index == 6


def test_unknown_brand_is_kept_outside_the_catalog() -> None:
    kept, _ = check_evidence(
        findings("Brand X", "speech", "folositi codul x10"),
        post(),
        chunks_saying((250.0, "folositi codul x10")),
        [],
        [RED_BULL],
    )
    brand = first(kept)
    assert brand.brand == "Brand X" and brand.in_catalog is False


def test_brand_with_no_evidence_left_is_dropped() -> None:
    kept, dropped = check_evidence(
        findings("Red Bull", "speech", "nu s-a spus", "nici asta"),
        post(),
        RED_BULL_CHUNKS,
        [],
        [RED_BULL],
    )
    assert kept == [] and dropped == 2


def test_catalog_brand_takes_the_catalog_spelling_and_merges() -> None:
    answer = AdFindings(
        brands=[
            *findings("red bull", "speech", "multumim red bull pentru").brands,
            *findings("RED BULL", "title", "Vlog").brands,
        ]
    )
    kept, _ = check_evidence(answer, post(), RED_BULL_CHUNKS, [], [RED_BULL])
    assert [b.brand for b in kept] == ["Red Bull"] and len(kept[0].evidence) == 2
