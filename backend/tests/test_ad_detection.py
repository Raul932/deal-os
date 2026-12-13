"""The analyzer's ad check: evidence checks, model input, merge and verdict (#183)."""

from pathlib import Path

import pytest

from app.graphs.url_analysis import YOUTUBE_RUN_TIMEOUT_S
from app.models.schemas import AdBrand
from app.services.ad_detection import (
    MAX_TRANSCRIPT_CHARS,
    YOUTUBE_AD_LIMIT_S,
    AdFindings,
    ModelBrand,
    ModelEvidence,
    ad_input,
    ad_verdict,
    check_evidence,
    merge_brands,
    run_ad_check,
)
from app.services.content import IngestedPost
from app.services.detection import AudioHit, Brand, BrandTerm, Detection, VisualFinding
from app.services.llm import LlmError
from app.services.transcripts import Chunk, TranscriptLine, chunk_transcript
from tests.analyze_fakes import FailingModel, FakeAdModel, SlowModel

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
        findings("Glovo", "title", "Haul Glovo cu cod de reducere", "nu e in titlu glovo"),
        post(title="Haul GLOVO cu cod de reducere"),
        [],
        [],
        [GLOVO],
    )
    assert len(first(kept).evidence) == 1 and dropped == 1


def test_repeated_quote_uses_the_line_in_the_models_piece() -> None:
    said = "multumim red bull pentru sustinere"
    chunks = chunks_saying((10.0, said), (95.0, said))
    kept, _ = check_evidence(
        findings("Red Bull", "speech", said, ts=97), post(), chunks, [], [RED_BULL]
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
        findings("Brand X", "speech", "folositi codul brand x pentru reducere"),
        post(),
        chunks_saying((250.0, "folositi codul brand x pentru reducere")),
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
            *findings("RED BULL", "title", "Vlog cu Red Bull la munte").brands,
        ]
    )
    kept, _ = check_evidence(
        answer, post(title="Vlog cu Red Bull la munte"), RED_BULL_CHUNKS, [], [RED_BULL]
    )
    assert [b.brand for b in kept] == ["Red Bull"] and len(kept[0].evidence) == 2


def test_speech_quote_across_a_chunk_boundary_is_kept() -> None:
    chunks = chunks_saying((28.5, "multumim red bull"), (31.0, "pentru sustinere"))
    assert len(chunks) == 2
    kept, dropped = check_evidence(
        findings("Red Bull", "speech", "multumim red bull pentru sustinere", ts=28),
        post(),
        chunks,
        [],
        [RED_BULL],
    )
    assert first(kept).evidence[0].timestamp_sec == 28 and dropped == 0


def test_screen_match_needs_whole_words() -> None:
    kept, dropped = check_evidence(
        findings("Ola", "screen", "Ola", tiles=(None,)),
        post(),
        [],
        [seen("Coca-Cola", 4, "a Coca-Cola bottle")],
        [],
    )
    assert kept == [] and dropped == 1


def test_hashtag_only_disclosure_is_kept_as_tags_evidence() -> None:
    p = post().model_copy(update={"hashtags": ["reclama", "parteneriat", "brandx", "colaborare"]})
    kept, dropped = check_evidence(
        findings("BrandX", "tags", "#reclama #parteneriat #brandx #colaborare"), p, [], [], []
    )
    assert first(kept).evidence[0].source == "tags" and dropped == 0


def test_tags_quote_not_in_the_tags_is_dropped() -> None:
    kept, dropped = check_evidence(
        findings("BrandX", "tags", "#reclama #parteneriat #brandx #colaborare"),
        post(caption="#reclama #parteneriat #brandx #colaborare"),
        [],
        [],
        [],
    )
    assert kept == [] and dropped == 1


def test_two_word_quote_is_dropped() -> None:
    kept, dropped = check_evidence(
        findings("Glovo", "description", "Glovo azi"), post(caption="Glovo azi"), [], [], [GLOVO]
    )
    assert kept == [] and dropped == 1


def test_quote_without_the_brand_is_dropped() -> None:
    caption = "Ne vedem sus, link in bio pentru toate detaliile"
    kept, dropped = check_evidence(
        findings("Foo", "description", "link in bio pentru toate detaliile"),
        post(caption=caption),
        [],
        [],
        [],
    )
    assert kept == [] and dropped == 1


def test_misheard_name_in_speech_still_names_the_brand() -> None:
    said = "multumim elfie pentru sustinere"
    kept, _ = check_evidence(
        findings("Elfi", "speech", said), post(), chunks_saying((5.0, said)), [], []
    )
    assert [b.brand for b in kept] == ["Elfi"]


# --- model input, call, merge, verdict ------------------------------------------------------


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))


def long_chunks(chars: int) -> list[Chunk]:
    line = "vorbim despre vreme si despre mare azi "  # 39 characters
    return chunk_transcript([TranscriptLine(float(i), line) for i in range(chars // len(line) + 1)])


def ad(
    brand: str, kind: str, source: str = "speech", quote: str = "q", ts: int | None = 10
) -> AdBrand:
    return AdBrand.model_validate(
        {
            "brand": brand,
            "in_catalog": brand in {"Glovo", "Red Bull"},
            "kind": kind,
            "evidence": [{"source": source, "quote": quote, "timestamp_sec": ts}],
        }
    )


def layer1(brand: str) -> Detection:
    return Detection(brand, "food_delivery", 0.9, "cod GLOVO20 [#ad]")


def audio(brand: str, sponsored: bool) -> AudioHit:
    return AudioHit(brand, "energy_drinks", sponsored, "multumim red bull", 61, 0.9)


def test_input_lists_every_part_and_marks_no_transcript() -> None:
    text, cut = ad_input(post(title="Haul", caption=""), [], [], [])
    assert "PAID FLAG: no" in text and "TITLE: Haul" in text
    assert "TRANSCRIPT: (none)" in text and cut is None


def test_input_has_caption_seconds_screen_items_and_text_brands() -> None:
    text, _ = ad_input(
        post(sponsored=True), RED_BULL_CHUNKS, [seen("Lidl", 4, "Lidl bag")], ["Glovo"]
    )
    assert "PAID FLAG: yes" in text and "[61] multumim red bull pentru" in text
    assert "tile 4, product: Lidl (Lidl bag)" in text and "ALREADY FOUND IN THE TEXT: Glovo" in text


def test_long_transcript_is_cut_at_a_caption_line() -> None:
    text, cut = ad_input(post(), long_chunks(60_000), [], [])
    assert cut is not None and len(text) <= MAX_TRANSCRIPT_CHARS + 2_000
    assert f"[{cut}] " not in text


def test_run_ad_check_drops_made_up_quotes() -> None:
    model = FakeAdModel(
        [
            {
                "brand": "Brand X",
                "kind": "promotional",
                "evidence": [{"source": "speech", "quote": "not said"}],
            }
        ]
    )
    check = run_ad_check(post(), RED_BULL_CHUNKS, [], [], [], client=model, limit_s=5)
    assert check.brands == [] and check.dropped == 1 and model.calls == 1


def test_run_ad_check_keeps_checked_brands_and_reports_the_cut() -> None:
    model = FakeAdModel(
        [
            {
                "brand": "Red Bull",
                "kind": "disclosed",
                "evidence": [{"source": "speech", "quote": "multumim red bull pentru sustinere"}],
            }
        ]
    )
    check = run_ad_check(post(), RED_BULL_CHUNKS, [], [], [RED_BULL], client=model, limit_s=5)
    assert [b.brand for b in check.brands] == ["Red Bull"] and check.cut_at_sec is None


def test_run_ad_check_times_out() -> None:
    with pytest.raises(TimeoutError):
        run_ad_check(post(), [], [], [], [], client=SlowModel(seconds=2), limit_s=0.1)


def test_run_ad_check_raises_a_model_failure() -> None:
    with pytest.raises(LlmError):
        run_ad_check(post(), [], [], [], [], client=FailingModel(), limit_s=5)


def test_disclosed_beats_promotional_in_the_merge() -> None:
    merged = merge_brands([ad("Glovo", "promotional")], [layer1("Glovo")], [], [GLOVO])
    assert len(merged) == 1 and merged[0].kind == "disclosed"
    assert {e.source for e in merged[0].evidence} == {"speech", "description"}


def test_sponsored_audio_hit_is_disclosed_speech() -> None:
    merged = merge_brands([], [], [audio("Red Bull", sponsored=True)], [RED_BULL])
    assert merged[0].kind == "disclosed" and merged[0].evidence[0].timestamp_sec == 61
    assert merged[0].in_catalog


def test_unsponsored_audio_mention_is_not_an_ad() -> None:
    assert merge_brands([], [], [audio("Red Bull", sponsored=False)], [RED_BULL]) == []


def test_merge_puts_disclosed_brands_first() -> None:
    merged = merge_brands([ad("Brand X", "promotional"), ad("Glovo", "disclosed")], [], [], [GLOVO])
    assert [b.brand for b in merged] == ["Glovo", "Brand X"]


@pytest.mark.parametrize(
    ("flag", "kinds", "verdict"),
    [
        (True, [], "ad"),
        (False, ["disclosed"], "ad"),
        (False, ["promotional"], "likely_ad"),
        (False, [], "not_ad"),
    ],
)
def test_verdict_rules(flag: bool, kinds: list[str], verdict: str) -> None:
    merged = [ad(f"Brand {i}", k) for i, k in enumerate(kinds)]
    assert ad_verdict(flag, merged).verdict == verdict


def test_paid_flag_adds_evidence_and_leads_the_reason() -> None:
    result = ad_verdict(True, [ad("Glovo", "promotional", source="description", ts=None)])
    assert result.reason == "Paid flag on; Glovo in the description"
    assert result.brands[0].kind == "disclosed"
    assert result.brands[0].evidence[0].source == "paid_flag"


def test_reason_for_an_undisclosed_promo() -> None:
    assert ad_verdict(False, [ad("Brand X", "promotional", ts=252)]).reason == (
        "Brand X at 4:12, no disclosure"
    )


def test_reason_for_no_ad() -> None:
    assert ad_verdict(False, []).reason == "No brand is advertised"


def test_youtube_ad_limit_fits_a_long_transcript_inside_the_run() -> None:
    # A 40,000-character transcript took 8.7 s on Gemini Flash (real run, #183): 7 s was too
    # tight. The call runs beside Layer 2, so it must still end well inside the run's limit.
    assert YOUTUBE_AD_LIMIT_S >= 15
    assert YOUTUBE_AD_LIMIT_S + 10 <= YOUTUBE_RUN_TIMEOUT_S


def test_layer1_hit_names_its_field_and_quotes_the_raw_text() -> None:
    p = post(title="Vlog la mare", caption="Pauza cu Red Bull azi #ad\nMai multe pe canal")
    d = Detection("Red Bull", "energy_drinks", 0.9, "…Pauza cu Red Bull azi #ad Mai… [#ad]")
    (item,) = merge_brands([], [d], [], [RED_BULL], p)
    evidence = item.evidence[0]
    assert evidence.source == "description"
    assert evidence.quote == "Pauza cu Red Bull azi #ad Mai multe pe canal"


def test_layer1_hit_in_the_title_is_a_title_source() -> None:
    p = post(title="Vlog cu Red Bull #ad", caption="")
    d = Detection("Red Bull", "energy_drinks", 0.9, "Vlog cu Red Bull #ad [#ad]")
    (item,) = merge_brands([], [d], [], [RED_BULL], p)
    assert (item.evidence[0].source, item.evidence[0].quote) == ("title", "Vlog cu Red Bull #ad")


def test_layer1_hit_without_the_post_loses_the_snippet_marks() -> None:
    (item,) = merge_brands([], [layer1("Glovo")], [], [GLOVO])
    assert item.evidence[0].quote == "cod GLOVO20"


def test_reason_numbers_tiles_from_one_like_the_evidence_row() -> None:
    screen = AdBrand.model_validate(
        {
            "brand": "Coca-Cola",
            "in_catalog": True,
            "kind": "disclosed",
            "evidence": [{"source": "screen", "quote": "Coca-Cola", "tile_index": 4}],
        }
    )
    assert ad_verdict(False, [screen]).reason == "Disclosed: Coca-Cola on screen, tile 5"
