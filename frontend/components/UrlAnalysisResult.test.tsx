import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import eventsFixture from "../../contracts/mocks/events_analyze_url.json";
import { videoAt, type AnalyzeUrlEvent, type UrlAnalysis } from "@/lib/analyze-url";
import { UrlAnalysisResult } from "./UrlAnalysisResult";

const EVENTS = eventsFixture as AnalyzeUrlEvent[];
const ANALYSIS = EVENTS[EVENTS.length - 1].result as UrlAnalysis;
const QUOTE = ANALYSIS.audio_mentions[0].quote;

function show(analysis: UrlAnalysis = ANALYSIS, elapsedSec: number | null = null) {
  return render(<UrlAnalysisResult analysis={analysis} elapsedSec={elapsedSec} />);
}

describe("UrlAnalysisResult", () => {
  it("shows the title, the platform and a link to the original", () => {
    show();
    expect(screen.getByText("Vlog la mare (mock)")).toBeInTheDocument();
    expect(screen.getByText("YouTube")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open original/ })).toHaveAttribute("href", ANALYSIS.url);
  });

  it('shows "Analyzed in 4 s" only when the time is known', () => {
    const { rerender } = show(ANALYSIS, 4);
    expect(screen.getByText("Analyzed in 4 s")).toBeInTheDocument();
    rerender(<UrlAnalysisResult analysis={ANALYSIS} elapsedSec={null} />);
    expect(screen.queryByText(/Analyzed in/)).not.toBeInTheDocument();
  });

  it("lists each detected brand with its sources", () => {
    show();
    const list = screen.getByRole("list", { name: "Detected brands" });
    const card = within(list);
    expect(card.getByText("Red Bull")).toBeInTheDocument();
    expect(card.getByText("Sponsored")).toBeInTheDocument();
    expect(card.getByText(/0:42/)).toBeInTheDocument();
    expect(card.getByText("93%")).toBeInTheDocument();
    expect(card.getByText(QUOTE, { exact: false })).toBeInTheDocument();
    expect(card.getByText("Tile 5 · Product")).toBeInTheDocument();
  });

  it("opens the evidence at the mention's second", async () => {
    show();
    await userEvent.click(screen.getByRole("button", { name: "Evidence" }));
    const dialog = await screen.findByRole("dialog", { name: "Red Bull" });
    expect(within(dialog).getByTitle("Evidence video").getAttribute("src")).toContain("start=42");
  });

  it("links to the video at the mention's second when there is no saved exposure", () => {
    show({ ...ANALYSIS, exposures: [] });
    expect(screen.queryByRole("button", { name: "Evidence" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Watch at 0:42" })).toHaveAttribute(
      "href",
      videoAt(ANALYSIS.url, 42),
    );
  });

  it("highlights the mention line in the transcript excerpt", () => {
    show();
    const region = screen.getByRole("region", { name: "Transcript excerpt" });
    const line = within(region).getByText(QUOTE).closest("li");
    expect(line).toHaveAttribute("data-mention", "true");
  });

  it("marks the tiles with detections on the contact sheet", () => {
    show();
    const region = screen.getByRole("region", { name: "Contact sheet" });
    expect(within(region).getByRole("img", { name: /contact sheet/i })).toHaveAttribute(
      "src",
      ANALYSIS.contact_sheet_url,
    );
    expect(within(region).getAllByLabelText(/^Tile \d+:/)).toHaveLength(1);
    expect(within(region).getByLabelText("Tile 5: Red Bull")).toBeInTheDocument();
  });

  it("hides the transcript and contact sheet when absent", () => {
    show({ ...ANALYSIS, transcript: [], contact_sheet_url: null });
    expect(screen.queryByRole("heading", { name: "Transcript excerpt" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Contact sheet" })).not.toBeInTheDocument();
  });

  it("lists but does not place a detection outside the 3×3 grid", () => {
    show({
      ...ANALYSIS,
      visual_detections: [{ ...ANALYSIS.visual_detections[0], tile_index: 12 }],
    });
    expect(screen.getByText("Tile 13 · Product")).toBeInTheDocument();
    expect(screen.queryByLabelText(/^Tile 13:/)).not.toBeInTheDocument();
  });

  it("says when nothing was detected", () => {
    show({ ...ANALYSIS, audio_mentions: [], visual_detections: [], text_detections: [], exposures: [] });
    expect(screen.getByText("No brands detected in this video.")).toBeInTheDocument();
  });

  it("does not say the video is clean when a check did not complete", () => {
    render(
      <UrlAnalysisResult
        analysis={{ ...ANALYSIS, audio_mentions: [], visual_detections: [], text_detections: [], exposures: [] }}
        elapsedSec={null}
        notes={["Audio check failed: quota"]}
      />,
    );
    expect(screen.getByText("Audio check failed: quota")).toBeInTheDocument();
    expect(screen.queryByText("No brands detected in this video.")).not.toBeInTheDocument();
  });

  it("styles a risk detection as a hard block", () => {
    show({
      ...ANALYSIS,
      visual_detections: [{ ...ANALYSIS.visual_detections[0], kind: "risk", description: "Weapon" }],
    });
    const chip = screen.getByText("Tile 5 · Risk").closest("li");
    expect(chip).toHaveAttribute("data-risk", "true");
    expect(chip?.className).toContain("text-severity-hard");
  });
});
