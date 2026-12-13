import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { API_BASE_URL } from "@/lib/api";
import { CreatorAvatar } from "./CreatorAvatar";

// The image has alt="" (the name is next to it), so it is found by tag, not by role.
const image = (container: HTMLElement) => container.querySelector("img");

describe("CreatorAvatar", () => {
  it("loads a stored picture from the backend", () => {
    const { container } = render(<CreatorAvatar name="Ana Pop" src="/media/avatars/3.jpg" size="md" />);
    expect(image(container)).toHaveAttribute("src", `${API_BASE_URL}/media/avatars/3.jpg`);
  });

  it("uses a platform URL as given", () => {
    const url = "https://yt3.ggpht.com/abc=s240-c-k-c0x00ffffff-no-rj";
    const { container } = render(<CreatorAvatar name="Ana Pop" src={url} size="md" />);
    expect(image(container)).toHaveAttribute("src", url);
  });

  it("shows the initials and no image when there is no picture", () => {
    const { container } = render(<CreatorAvatar name="Ana Pop" src={null} size="md" />);
    expect(image(container)).toBeNull();
    expect(screen.getByText("AP")).toBeInTheDocument();
  });

  it("swaps a picture that fails to load for the initials", () => {
    const { container } = render(<CreatorAvatar name="Ana Pop" src="/media/avatars/3.jpg" size="md" />);
    fireEvent.error(image(container)!);
    expect(image(container)).toBeNull();
    expect(screen.getByText("AP")).toBeInTheDocument();
  });

  it("lets the caller change the shape", () => {
    const { container } = render(
      <CreatorAvatar name="Ana Pop" src="/media/avatars/3.jpg" size="md" className="rounded-xl" />,
    );
    expect(image(container)).toHaveClass("rounded-xl");
  });
});
