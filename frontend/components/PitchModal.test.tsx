import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import mock from "../../contracts/mocks/pitch_email.json";
import { PRINT_KEY_PREFIX, emailText, formText, type PitchEmail } from "@/lib/pitch";

const post = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));

import { PitchModal, WritePitchButton } from "./PitchModal";

const pitch = mock as PitchEmail;
const contact = pitch.contact!;
const REQUEST = { campaign_id: 1, brand: "Glovo" };
const ok = (data: unknown) => ({ data, response: new Response(null, { status: 200 }) });

function stubClipboard(writeText: (text: string) => Promise<void>) {
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
}

afterEach(() => {
  vi.clearAllMocks();
  vi.restoreAllMocks();
  Reflect.deleteProperty(navigator, "clipboard");
  window.localStorage.clear();
});

function renderModal(props: Partial<Parameters<typeof PitchModal>[0]> = {}) {
  return render(
    <PitchModal request={REQUEST} brand="Glovo" open onOpenChange={() => {}} {...props} />,
  );
}

async function ready() {
  return screen.findByRole("textbox", { name: "Subject" });
}

describe("PitchModal (#37)", () => {
  it("fetches once with the request and says it is writing meanwhile", async () => {
    post.mockReturnValue(new Promise(() => {}));
    renderModal();
    expect(screen.getByText("Writing the pitch…")).toBeInTheDocument();
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith("/api/pitches", expect.objectContaining({ body: REQUEST }));
  });

  it("closing the modal aborts the pitch request (#119 S4)", async () => {
    post.mockReturnValue(new Promise(() => {}));
    const view = renderModal();
    const signal = post.mock.calls[0][1].signal as AbortSignal;
    expect(signal.aborted).toBe(false);
    view.rerender(<PitchModal request={REQUEST} brand="Glovo" open={false} onOpenChange={() => {}} />);
    await waitFor(() => expect(signal.aborted).toBe(true));
  });

  it("fills the subject, body, evidence and To line", async () => {
    post.mockResolvedValue(ok(pitch));
    renderModal();
    expect(await ready()).toHaveValue(pitch.subject);
    expect(screen.getByRole("textbox", { name: "Body" })).toHaveValue(pitch.body);
    const evidence = screen.getByRole("region", { name: "Evidence" });
    expect(within(evidence).getAllByRole("listitem")).toHaveLength(pitch.evidence_bullets.length);
    expect(within(evidence).getByText("Antonia · 10.11.2026")).toBeInTheDocument();
    const link = within(evidence).getByRole("link", { name: "https://example.com/mock/wolt/post-1" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(screen.getByText(contact.value)).toBeInTheDocument();
    expect(screen.getByText("Unverified")).toBeInTheDocument();
  });

  it("copies the edited email and confirms it", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    stubClipboard(writeText);
    const onCopied = vi.fn();
    post.mockResolvedValue(ok(pitch));
    renderModal({ onCopied });
    const subject = await ready();
    await userEvent.clear(subject);
    await userEvent.type(subject, "Edited subject");
    await userEvent.click(screen.getByRole("button", { name: "Copy email" }));
    expect(writeText).toHaveBeenCalledWith(
      emailText({ subject: "Edited subject", body: pitch.body, evidence: pitch.evidence_bullets }),
    );
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Pitch copied");
    expect(onCopied).toHaveBeenCalledWith("copy_email", contact.id);
  });

  it("copies the contact-form text without links", async () => {
    const writeText = vi.fn((_text: string) => Promise.resolve());
    stubClipboard(writeText);
    post.mockResolvedValue(ok(pitch));
    renderModal();
    await ready();
    await userEvent.click(screen.getByRole("button", { name: "Copy for contact form" }));
    const text = writeText.mock.calls[0]![0];
    expect(text).toBe(formText({ body: pitch.body, evidence: pitch.evidence_bullets }));
    expect(text).not.toContain("http");
  });

  it("has no Open form button before contacts carry a channel", async () => {
    post.mockResolvedValue(ok(pitch));
    renderModal();
    await ready();
    expect(screen.queryByRole("button", { name: /open form/i })).toBeNull();
  });

  it("says so when the brand has no contact, and still copies", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    stubClipboard(writeText);
    post.mockResolvedValue(ok({ ...pitch, contact: null }));
    renderModal();
    await ready();
    expect(screen.getByText("No contact found yet: find the brand's address before sending.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Copy email" }));
    expect(writeText).toHaveBeenCalledTimes(1);
  });

  it("shows the API's message and fetches again on Try again", async () => {
    post.mockResolvedValueOnce({
      error: { detail: "No LLM key" },
      response: new Response(null, { status: 503 }),
    });
    post.mockResolvedValueOnce(ok(pitch));
    renderModal();
    expect(await screen.findByRole("alert")).toHaveTextContent("No LLM key");
    expect(screen.queryByRole("textbox", { name: "Subject" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await ready()).toHaveValue(pitch.subject);
    expect(post).toHaveBeenCalledTimes(2);
  });

  it("falls back to a select-all field when the clipboard refuses, and reports no copy", async () => {
    stubClipboard(() => Promise.reject(new Error("denied")));
    const onCopied = vi.fn();
    post.mockResolvedValue(ok(pitch));
    renderModal({ onCopied });
    await ready();
    await userEvent.click(screen.getByRole("button", { name: "Copy email" }));
    const fallback = await screen.findByRole("textbox", { name: /Copy the text yourself/ });
    expect(fallback).toHaveAttribute("readonly");
    expect(fallback).toHaveValue(
      emailText({ subject: pitch.subject, body: pitch.body, evidence: pitch.evidence_bullets }),
    );
    expect(onCopied).not.toHaveBeenCalled();
  });

  it("has no send action", async () => {
    post.mockResolvedValue(ok(pitch));
    renderModal();
    await ready();
    expect(screen.queryByRole("button", { name: /send/i })).toBeNull();
  });

  it("shows the partner warning when given", async () => {
    post.mockResolvedValue(ok(pitch));
    renderModal({ warning: "Wolt is an ecosystem partner." });
    expect(screen.getByText("Wolt is an ecosystem partner.")).toBeInTheDocument();
  });

  it("hands the edited pitch to the print page in a new tab", async () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    post.mockResolvedValue(ok(pitch));
    renderModal();
    await userEvent.type(await screen.findByRole("textbox", { name: "Body" }), " Extra.");
    await userEvent.click(screen.getByRole("button", { name: "PDF" }));
    expect(open).toHaveBeenCalledTimes(1);
    const [url, target] = open.mock.calls[0]!;
    expect(target).toBe("_blank");
    const key = new URL(String(url), "http://localhost").searchParams.get("key");
    expect(String(url)).toMatch(/^\/pitch\/print\?key=/);
    const stored = JSON.parse(window.localStorage.getItem(PRINT_KEY_PREFIX + key)!);
    expect(stored).toEqual({
      brand: "Glovo",
      to: contact.value,
      subject: pitch.subject,
      body: `${pitch.body} Extra.`,
      evidence: pitch.evidence_bullets,
    });
  });

});

describe("WritePitchButton (#37)", () => {
  it("opens the modal and fetches the pitch for its request", async () => {
    post.mockResolvedValue(ok(pitch));
    render(<WritePitchButton request={{ offer_id: 7 }} brand="Glovo" />);
    expect(post).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Write pitch for Glovo" }));
    expect(await ready()).toHaveValue(pitch.subject);
    expect(post).toHaveBeenCalledWith("/api/pitches", expect.objectContaining({ body: { offer_id: 7 } }));
  });
});
