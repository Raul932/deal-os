import { afterEach, describe, expect, it } from "vitest";
import { YOUTUBE_ORIGINS, preconnectYouTube } from "./preconnect";

const links = () =>
  [...document.head.querySelectorAll('link[rel="preconnect"]')].map((l) =>
    l.getAttribute("href"),
  );

describe("preconnectYouTube", () => {
  afterEach(() => {
    document.head.innerHTML = "";
  });

  it("adds a preconnect hint for each YouTube origin", () => {
    preconnectYouTube();
    expect(links()).toEqual([...YOUTUBE_ORIGINS]);
  });

  it("adds the hints only once", () => {
    preconnectYouTube();
    preconnectYouTube();
    expect(links()).toHaveLength(YOUTUBE_ORIGINS.length);
  });
});
