import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import {
  formatPostedAt,
  youtubeEmbedUrl,
  youtubeThumbnailUrl,
  type Exposure,
} from "@/lib/exposure";
import { EvidenceViewer } from "./EvidenceViewer";

const video: Exposure = {
  id: "v",
  brand: "Northwind Cola",
  exposureType: "Paid",
  postedAt: "2026-11-03",
  matchedText: "Grab a cold Northwind Cola",
  url: "https://www.youtube.com/watch?v=abc123&t=83s",
  severity: "hard_block",
  media: { kind: "youtube", videoId: "abc123", startSeconds: 83.7 },
};

const image: Exposure = {
  ...video,
  id: "i",
  severity: "soft_warning",
  media: { kind: "image", src: "/mock/cover.svg", alt: "Mock cover" },
};

const noop = () => {};

describe("EvidenceViewer", () => {
  it("plays the YouTube embed from the given second", () => {
    render(<EvidenceViewer exposure={video} open onOpenChange={noop} />);
    const frame = screen.getByTitle("Evidence video");
    expect(frame.tagName).toBe("IFRAME");
    expect(frame).toHaveAttribute("src", youtubeEmbedUrl("abc123", 83.7));
    expect(frame.getAttribute("src")).toContain("start=83");
  });

  it("shows the video thumbnail and a loading status until the player loads", () => {
    render(<EvidenceViewer exposure={video} open onOpenChange={noop} />);
    const poster = screen.getByTestId("video-poster");
    expect(poster).toHaveAttribute("src", youtubeThumbnailUrl("abc123"));
    expect(screen.getByRole("status")).toHaveTextContent("Loading video");
    fireEvent.load(screen.getByTitle("Evidence video"));
    expect(screen.queryByTestId("video-poster")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("shows the image and toggles zoom on and off", async () => {
    render(<EvidenceViewer exposure={image} open onOpenChange={noop} />);
    expect(screen.getByAltText("Mock cover")).toBeInTheDocument();
    const zoom = screen.getByRole("button", { name: /zoom/i });
    expect(zoom).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(zoom);
    expect(zoom).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(zoom);
    expect(zoom).toHaveAttribute("aria-pressed", "false");
  });

  it("zooms from the centre when toggled with the keyboard", async () => {
    render(<EvidenceViewer exposure={image} open onOpenChange={noop} />);
    screen.getByRole("button", { name: /zoom/i }).focus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getByAltText("Mock cover")).toHaveStyle({ transformOrigin: "50% 50%" });
  });

  it("resets zoom when the viewer reopens", async () => {
    const { rerender } = render(
      <EvidenceViewer exposure={image} open onOpenChange={noop} />,
    );
    await userEvent.click(screen.getByRole("button", { name: /zoom/i }));
    rerender(<EvidenceViewer exposure={image} open={false} onOpenChange={noop} />);
    rerender(<EvidenceViewer exposure={image} open onOpenChange={noop} />);
    expect(await screen.findByRole("button", { name: /zoom/i })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("captions brand, exposure type, post date and matched text", () => {
    render(<EvidenceViewer exposure={video} open onOpenChange={noop} />);
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Northwind Cola");
    expect(dialog).toHaveTextContent("Paid");
    expect(dialog).toHaveTextContent(formatPostedAt("2026-11-03"));
    expect(dialog).toHaveTextContent("Grab a cold Northwind Cola");
  });

  it("links to the original post in a new tab", () => {
    render(<EvidenceViewer exposure={video} open onOpenChange={noop} />);
    const link = screen.getByRole("link", { name: /open original post/i });
    expect(link).toHaveAttribute("href", video.url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("shows an unparseable post date as given", () => {
    render(
      <EvidenceViewer
        exposure={{ ...video, postedAt: "unknown" }}
        open
        onOpenChange={noop}
      />,
    );
    expect(screen.getByRole("dialog")).toHaveTextContent("unknown");
  });
});
