import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import opportunities from "../../../contracts/mocks/opportunities.json";
import type { BrandContact } from "@/lib/radar";

const patch = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { PATCH: (...args: unknown[]) => patch(...args) },
}));

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { ContactRow } from "./ContactRow";

afterEach(() => vi.clearAllMocks());

const contact = opportunities[0]!.contact as BrandContact;
const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const menu = () => screen.getByRole("button", { name: `Contact actions for ${contact.value}` });

async function mark(name: string) {
  await userEvent.click(menu());
  await userEvent.click(await screen.findByRole("menuitem", { name }));
}

describe("ContactRow", () => {
  it("shows the value, kind, status badge and a Source link in a new tab", () => {
    render(<ContactRow contact={contact} />);
    expect(screen.getByText(contact.value)).toBeInTheDocument();
    expect(screen.getByText("Email · Generic")).toBeInTheDocument();
    expect(screen.getByText("Unverified")).toBeInTheDocument();
    const source = screen.getByRole("link", { name: /Source/ });
    expect(source).toHaveAttribute("href", contact.source_url);
    expect(source).toHaveAttribute("target", "_blank");
    expect(source).toHaveAttribute("rel", "noreferrer");
  });

  it("Mark opted out sends the status, then the contact is gone", async () => {
    patch.mockResolvedValue(ok({ ...contact, status: "opted_out" }));
    render(<ContactRow contact={contact} />);
    await mark("Mark opted out");
    expect(patch).toHaveBeenCalledWith("/api/brand-contacts/{contact_id}", {
      params: { path: { contact_id: contact.id } },
      body: { status: "opted_out" },
    });
    expect(await screen.findByText("No contact found yet")).toBeInTheDocument();
    expect(screen.queryByText(contact.value)).toBeNull();
  });

  it("refreshes the page after a status change so every card with this contact updates", async () => {
    patch.mockResolvedValue(ok({ ...contact, status: "opted_out" }));
    render(<ContactRow contact={contact} />);
    await mark("Mark opted out");
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("takes the new contact when the server sends one after a refresh", async () => {
    const { rerender } = render(<ContactRow contact={contact} />);
    expect(screen.getByText(contact.value)).toBeInTheDocument();
    rerender(<ContactRow contact={null} />);
    expect(screen.getByText("No contact found yet")).toBeInTheDocument();
  });

  it("Mark bounced also removes the contact", async () => {
    patch.mockResolvedValue(ok({ ...contact, status: "bounced" }));
    render(<ContactRow contact={contact} />);
    await mark("Mark bounced");
    expect(await screen.findByText("No contact found yet")).toBeInTheDocument();
  });

  it("Mark verified keeps the contact and shows Verified", async () => {
    patch.mockResolvedValue(ok({ ...contact, status: "verified" }));
    render(<ContactRow contact={contact} />);
    await mark("Mark verified");
    expect(await screen.findByText("Verified")).toBeInTheDocument();
    expect(screen.getByText(contact.value)).toBeInTheDocument();
  });

  it("a failed request keeps the contact and shows an error line", async () => {
    patch.mockResolvedValue({ error: { detail: "Contact not found" }, response: { ok: false, status: 404 } });
    render(<ContactRow contact={contact} />);
    await mark("Mark opted out");
    expect(await screen.findByRole("alert")).toHaveTextContent("Contact not found");
    expect(screen.getByText(contact.value)).toBeInTheDocument();
  });

  it("uses an injected status handler when given one", async () => {
    const onStatusChange = vi.fn(async () => ({ ...contact, status: "opted_out" as const }));
    render(<ContactRow contact={contact} onStatusChange={onStatusChange} />);
    await mark("Mark opted out");
    expect(onStatusChange).toHaveBeenCalledWith(contact.id, "opted_out");
    expect(patch).not.toHaveBeenCalled();
    expect(await screen.findByText("No contact found yet")).toBeInTheDocument();
  });

  it("says No contact found yet without a contact", () => {
    render(<ContactRow contact={null} />);
    expect(screen.getByText("No contact found yet")).toBeInTheDocument();
  });

  it("links a contact form instead of printing its URL (#160)", () => {
    const url = "https://www.persil.ro/contact.html";
    render(<ContactRow contact={{ ...contact, value: url, channel: "form" }} />);
    const form = screen.getByRole("link", { name: "Contact form" });
    expect(form).toHaveAttribute("href", url);
    expect(form).toHaveAttribute("target", "_blank");
    expect(screen.queryByText(url)).toBeNull();
  });

  it("shows a phone number with its channel (#160)", () => {
    render(<ContactRow contact={{ ...contact, value: "031 630.53.33", channel: "phone" }} />);
    expect(screen.getByText("031 630.53.33")).toBeInTheDocument();
    expect(screen.getByText("Phone · Generic")).toBeInTheDocument();
  });
});
