import { describe, expect, it } from "vitest";
import fixture from "../../contracts/mocks/offer.json";
import { buildLines } from "./offer-build";
import type { Offer, OfferCreator } from "./offer-state";

const offer = fixture as Offer;
const byId = (id: number) => offer.tier1.creators.find((c) => c.creator_id === id) as OfferCreator;
const SORINA = byId(10); // base fee 10,000 × her own 1.5
const IOANA = byId(5); // 300K views × €6.40 × the organization's 1.25

const INNA: OfferCreator = {
  ...SORINA,
  name: "INNA",
  price_eur: 125000,
  price_build: {
    mode: "premium",
    base_eur: 25000,
    base_cpm_eur: null,
    category: "betting",
    category_factor: 5,
    factor_source: "creator",
    partner_factor: 1,
  },
};

describe("buildLines", () => {
  it("a base fee with the creator's own rule", () => {
    expect(buildLines(INNA)).toEqual([
      { what: "€25,000.00", why: "base fee", own: false },
      { what: "× 5 betting", why: "INNA's own rule", own: true },
    ]);
    expect(buildLines(SORINA)[1]).toEqual({
      what: "× 1.5 soft drinks",
      why: "Sorina Vlad (mock)'s own rule",
      own: true,
    });
  });

  it("views × CPM with an organization default", () => {
    expect(buildLines(IOANA)).toEqual([
      { what: "300K views × €6.40 CPM", why: "views × CPM", own: false },
      { what: "× 1.25 soft drinks", why: "organization default", own: false },
    ]);
  });

  it("the default for all other categories reads as the organization's", () => {
    const c = {
      ...IOANA,
      price_build: { ...IOANA.price_build!, category: "cars", category_factor: 1, factor_source: "default" as const },
    };
    expect(buildLines(c)[1]).toEqual({ what: "× 1 cars", why: "organization default", own: false });
  });

  it("adds the partner discount for an ecosystem partner", () => {
    const c = { ...INNA, price_build: { ...INNA.price_build!, partner_factor: 0.9 } };
    expect(buildLines(c)).toEqual([
      { what: "€25,000.00", why: "base fee", own: false },
      { what: "× 5 betting", why: "INNA's own rule", own: true },
      { what: "× 0.9 ecosystem partner", why: "partner discount", own: false },
    ]);
  });

  it("a brief with no category", () => {
    const c = { ...IOANA, price_build: { ...IOANA.price_build!, category: null, category_factor: 1, factor_source: "default" as const } };
    expect(buildLines(c)[1]).toEqual({ what: "× 1", why: "no category on the brief", own: false });
  });

  it("nothing for an offer saved before the build-up", () => {
    expect(buildLines({ ...IOANA, price_build: null })).toEqual([]);
    const old: Partial<OfferCreator> = { ...IOANA };
    delete old.price_build;
    expect(buildLines(old as OfferCreator)).toEqual([]);
  });
});

describe("buildLines with deliverables (#131)", () => {
  const TUDOR = byId(2); // YouTube formats, default package: 1 integration

  it("adds the deliverables line when the package is not the default", () => {
    const lines = buildLines(TUDOR, {
      quantities: { youtube_integration: 1, youtube_short: 1 },
      totalCents: 1_025_000,
    });
    expect(lines.at(-1)).toEqual({
      what: "× 1.25 deliverables = €10,250.00",
      why: "1 integration + 1 Short",
      own: false,
    });
  });

  it("adds nothing for the default package or without one", () => {
    const plain = buildLines(TUDOR);
    expect(buildLines(TUDOR, { quantities: { youtube_integration: 1 }, totalCents: 820_000 })).toEqual(plain);
    expect(plain.some((l) => l.what.includes("deliverables"))).toBe(false);
  });
});

describe("buildLines with deal terms (#131)", () => {
  const TUDOR = byId(2);
  const THREE_MONTHS = { label: "Exclusivity, 3 months", factor: 1.3 };

  it("appends one line per set term, after the deliverables", () => {
    const lines = buildLines(
      TUDOR,
      { quantities: { youtube_integration: 1, youtube_short: 1 }, totalCents: 1_025_000 },
      [THREE_MONTHS, { label: "Peak season", factor: 1.2 }],
    );
    expect(lines.slice(-3)).toEqual([
      { what: "× 1.25 deliverables = €10,250.00", why: "1 integration + 1 Short", own: false },
      { what: "× 1.3 exclusivity, 3 months", why: "deal term", own: false },
      { what: "× 1.2 peak season", why: "deal term", own: false },
    ]);
  });

  it("adds nothing with no term set", () => {
    expect(buildLines(TUDOR, undefined, [])).toEqual(buildLines(TUDOR));
  });

  it("shows the term lines on an offer saved before the build-up", () => {
    expect(buildLines({ ...IOANA, price_build: null }, undefined, [THREE_MONTHS])).toEqual([
      { what: "× 1.3 exclusivity, 3 months", why: "deal term", own: false },
    ]);
  });
});
