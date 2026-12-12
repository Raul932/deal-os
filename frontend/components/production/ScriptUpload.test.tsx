import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
const refresh = vi.fn(async () => {});
vi.mock("@/lib/production-runs", () => ({ useProductionRuns: () => ({ refresh }) }));

import { ScriptUpload } from "./ScriptUpload";

const txt = new File(["INT. PLAJA - ZI"], "weekend.txt", { type: "text/plain" });
const docx = new File(["x"], "a.docx", { type: "application/msword" });
const created = () => Promise.resolve({ data: { production_id: 7 }, response: new Response(null, { status: 201 }) });

beforeEach(() => {
  post.mockReset();
  refresh.mockClear();
});

describe("ScriptUpload", () => {
  it("uploads the dropped file alone, then reads the list again", async () => {
    post.mockImplementation(created);
    render(<ScriptUpload />);
    fireEvent.drop(screen.getByRole("button", { name: "Choose a script" }), { dataTransfer: { files: [txt] } });
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(post).toHaveBeenCalledOnce();
    const [path, options] = post.mock.calls[0] as [string, { bodySerializer: () => FormData }];
    expect(path).toBe("/api/productions");
    const body = options.bodySerializer();
    expect([...body.keys()]).toEqual(["file"]);
    expect(body.get("file")).toBeInstanceOf(File);
    expect((body.get("file") as File).name).toBe("weekend.txt");
  });

  it("sends nothing for a refused file", async () => {
    render(<ScriptUpload />);
    await userEvent.setup({ applyAccept: false }).upload(screen.getByLabelText("Script file"), docx);
    expect(screen.getByRole("alert")).toHaveTextContent("Use a PDF or a .txt file");
    expect(post).not.toHaveBeenCalled();
  });

  it("shows why an upload failed", async () => {
    post.mockResolvedValue({
      error: { detail: "The file has no text" },
      response: new Response(null, { status: 422 }),
    });
    render(<ScriptUpload />);
    fireEvent.drop(screen.getByRole("button", { name: "Choose a script" }), { dataTransfer: { files: [txt] } });
    expect(await screen.findByText("The file has no text")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("uploads one drop once, even when dropped twice before it answers", async () => {
    let answer: (value: unknown) => void = () => {};
    post.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    render(<ScriptUpload />);
    const zone = screen.getByRole("button", { name: "Choose a script" });
    fireEvent.drop(zone, { dataTransfer: { files: [txt] } });
    fireEvent.drop(zone, { dataTransfer: { files: [txt] } });
    expect(post).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "Uploading…" })).toBeDisabled();
    answer(await created());
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
  });
});
