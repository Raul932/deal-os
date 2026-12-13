import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  formatPostedAt,
  youtubeEmbedUrl,
  youtubeThumbnailUrl,
  type Exposure,
} from "@/lib/exposure";
import { EvidenceViewer } from "./EvidenceViewer";

const video: Exposure = {
  id: 1,
  creator_id: 1,
  creator_name: "Mock Creator",
  brand: "Northwind Cola",
  category: "beverage",
  exposure_type: "paid_ad",
  platform: "youtube",
  post_url: "https://www.youtube.com/watch?v=abc123&t=83s",
  external_id: "abc123",
  posted_at: "2026-11-03T12:00:00Z",
  timestamp_sec: 83,
  evidence_url: "https://www.youtube.com/watch?v=abc123&t=83s",
  matched_text: "Grab a cold Northwind Cola",
};

const image: Exposure = {
  ...video,
  id: 2,
  exposure_type: "organic_visual",
  platform: "tiktok",
  external_id: null,
  timestamp_sec: null,
  post_url: "https://www.tiktok.com/@mock/video/1",
  evidence_url: "https://www.tiktok.com/@mock/video/1",
  evidence_frame_url: "/mock/cover.svg",
};

const noop = () => {};

describe("EvidenceViewer", () => {
  afterEach(() => vi.useRealTimers());

  it("shows the given label as the dialog description", () => {
    render(
      <EvidenceViewer exposure={video} label="Paid ad · cooldown over" open onOpenChange={noop} />,
    );
    expect(screen.getByRole("dialog")).toHaveAccessibleDescription("Paid ad · cooldown over");
  });

  it("plays the YouTube embed from the given second", () => {
    render(<EvidenceViewer exposure={video} label="Hard Block" open onOpenChange={noop} />);
    const frame = screen.getByTitle("Evidence video");
    expect(frame.tagName).toBe("IFRAME");
    expect(frame).toHaveAttribute("src", youtubeEmbedUrl("abc123", 83));
    expect(frame.getAttribute("src")).toContain("start=83");
  });

  it("shows the video thumbnail and a loading status until the player loads", () => {
    render(<EvidenceViewer exposure={video} label="Hard Block" open onOpenChange={noop} />);
    const poster = screen.getByTestId("video-poster");
    expect(poster).toHaveAttribute("src", youtubeThumbnailUrl("abc123"));
    expect(screen.getByRole("status")).toHaveTextContent("Loading video");
    fireEvent.load(screen.getByTitle("Evidence video"));
    expect(screen.queryByTestId("video-poster")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("shows the image and toggles zoom on and off", async () => {
    render(<EvidenceViewer exposure={image} label="Hard Block" open onOpenChange={noop} />);
    expect(screen.getByAltText("Evidence from the Northwind Cola post")).toBeInTheDocument();
    const zoom = screen.getByRole("button", { name: /zoom/i });
    expect(zoom).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(zoom);
    expect(zoom).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(zoom);
    expect(zoom).toHaveAttribute("aria-pressed", "false");
  });

  it("zooms from the centre when toggled with the keyboard", async () => {
    render(<EvidenceViewer exposure={image} label="Hard Block" open onOpenChange={noop} />);
    screen.getByRole("button", { name: /zoom/i }).focus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getByAltText("Evidence from the Northwind Cola post")).toHaveStyle({ transformOrigin: "50% 50%" });
  });

  it("resets zoom when the viewer reopens", async () => {
    const { rerender } = render(
      <EvidenceViewer exposure={image} label="Hard Block" open onOpenChange={noop} />,
    );
    await userEvent.click(screen.getByRole("button", { name: /zoom/i }));
    rerender(<EvidenceViewer exposure={image} label="Hard Block" open={false} onOpenChange={noop} />);
    rerender(<EvidenceViewer exposure={image} label="Hard Block" open onOpenChange={noop} />);
    expect(await screen.findByRole("button", { name: /zoom/i })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("titles the dialog with the brand and the exposure type", () => {
    render(<EvidenceViewer exposure={video} label="Hard Block" open onOpenChange={noop} />);
    expect(screen.getByRole("heading", { name: "Northwind Cola · Paid ad" })).toBeInTheDocument();
  });

  it("labels the details as v0 does, with the YouTube second", () => {
    render(<EvidenceViewer exposure={video} label="Hard Block" open onOpenChange={noop} />);
    const terms = [...screen.getByRole("dialog").querySelectorAll("dt")].map((dt) => dt.textContent);
    expect(terms).toEqual(["Brand", "Exposure type", "YouTube video", "Posted"]);
    expect(screen.getByText("at 1:23")).toBeInTheDocument();
  });

  it("has no YouTube row for an image", () => {
    render(<EvidenceViewer exposure={image} label="Hard Block" open onOpenChange={noop} />);
    const terms = [...screen.getByRole("dialog").querySelectorAll("dt")].map((dt) => dt.textContent);
    expect(terms).toEqual(["Brand", "Exposure type", "Posted"]);
  });

  it("puts the matched text in a figure captioned Matched text", () => {
    render(<EvidenceViewer exposure={video} label="Hard Block" open onOpenChange={noop} />);
    const figure = screen.getByRole("figure", { name: "Matched text" });
    expect(figure).toHaveTextContent("Grab a cold Northwind Cola");
    expect(figure).toHaveClass("border-border");
  });

  it("colours the pill and the quote's border with the given tone", () => {
    render(<EvidenceViewer exposure={video} label="Hard Block" tone="block" open onOpenChange={noop} />);
    expect(screen.getByText("Hard Block")).toHaveClass("text-block");
    expect(screen.getByRole("figure", { name: "Matched text" })).toHaveClass("border-block");
  });

  it("draws no media box when there is no video or image", () => {
    const bare: Exposure = { ...image, evidence_frame_url: null, platform: "tiktok" };
    render(<EvidenceViewer exposure={bare} label="Clean" open onOpenChange={noop} />);
    expect(screen.queryByTitle("Evidence video")).toBeNull();
    expect(screen.queryByRole("button", { name: /zoom/i })).toBeNull();
  });

  it("captions brand, exposure type, post date and matched text", () => {
    render(<EvidenceViewer exposure={video} label="Hard Block" open onOpenChange={noop} />);
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Northwind Cola");
    expect(dialog).toHaveTextContent("Paid ad");
    expect(dialog).toHaveTextContent(formatPostedAt("2026-11-03T12:00:00Z"));
    expect(dialog).toHaveTextContent("Grab a cold Northwind Cola");
  });

  it("links to the original post in a new tab", () => {
    render(<EvidenceViewer exposure={video} label="Hard Block" open onOpenChange={noop} />);
    const link = screen.getByRole("link", { name: /open original post/i });
    expect(link).toHaveAttribute("href", video.post_url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("omits the matched text row when the exposure has none", () => {
    render(
      <EvidenceViewer exposure={{ ...video, matched_text: null }} label="Clean" open onOpenChange={noop} />,
    );
    expect(screen.queryByText("Matched text")).toBeNull();
  });

  it("shows an unparseable post date as given", () => {
    render(
      <EvidenceViewer
        exposure={{ ...video, posted_at: "unknown" }}
        label="Hard Block"
        open
        onOpenChange={noop}
      />,
    );
    expect(screen.getByRole("dialog")).toHaveTextContent("unknown");
  });

  it("a story still inside its 24 hours does not say the original has expired", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-12T15:00:00Z"));
    const story: Exposure = { ...image, is_story: true, posted_at: "2026-12-12T10:00:00Z", captured_at: null };
    render(<EvidenceViewer exposure={story} label="Paid ad" open onOpenChange={noop} />);
    expect(screen.getByText("Story posted 12 Dec 2026.")).toBeInTheDocument();
    expect(screen.queryByText(/the original has expired/)).toBeNull();
  });

  it("a story shows its saved screenshot, its posted and saved dates, and says the original has expired", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-13T10:00:00Z"));
    const story: Exposure = {
      ...image,
      platform: "instagram",
      is_story: true,
      posted_at: "2026-12-12T09:08:37Z",
      captured_at: "2026-12-13T10:00:08.307Z",
    };
    render(<EvidenceViewer exposure={story} label="Paid ad" open onOpenChange={noop} />);
    expect(screen.getByAltText("Evidence from the Northwind Cola post")).toHaveAttribute("src", "/mock/cover.svg");
    expect(
      screen.getByText("Story posted 12 Dec 2026, saved 13 Dec 2026; the original has expired."),
    ).toBeInTheDocument();
  });

  it("a story without a saved time shows only its posted date", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-20T10:00:00Z"));
    for (const captured_at of [null, undefined]) {
      const story: Exposure = { ...image, platform: "instagram", is_story: true, captured_at };
      const { unmount } = render(<EvidenceViewer exposure={story} label="Paid ad" open onOpenChange={noop} />);
      expect(
        screen.getByText(`Story posted ${formatPostedAt(story.posted_at)}; the original has expired.`),
      ).toBeInTheDocument();
      unmount();
    }
  });

  it("says nothing about expiry for a post that is not a story", () => {
    render(<EvidenceViewer exposure={{ ...image, is_story: null }} label="Paid ad" open onOpenChange={noop} />);
    expect(screen.queryByText(/the original has expired/)).toBeNull();
  });
});
