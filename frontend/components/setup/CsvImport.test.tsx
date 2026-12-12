import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { CsvImport } from "./CsvImport";

afterEach(() => vi.clearAllMocks());

const counts = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });
const csv = () => new File(["name,youtube_handle\nINNA,@inna\n"], "creators.csv", { type: "text/csv" });

function renderImport() {
  render(<CsvImport path="/api/creators/import" label="Import creators from CSV" columns="name, youtube_handle" />);
  return screen.getByLabelText("Import creators from CSV", { selector: "input" });
}

describe("CsvImport", () => {
  it("uploads the chosen file as multipart and shows the counts", async () => {
    post.mockImplementation(() => counts({ created: 2, updated: 1, skipped: 0, errors: [] }));
    const file = csv();
    await userEvent.upload(renderImport(), file);
    expect(post).toHaveBeenCalledWith("/api/creators/import", expect.anything());
    const init = post.mock.calls[0][1] as { bodySerializer: () => FormData };
    expect(init.bodySerializer().get("file")).toBe(file);
    expect(await screen.findByRole("status")).toHaveTextContent("2 added, 1 updated, 0 skipped");
    expect(refresh).toHaveBeenCalledOnce();
    expect(screen.getByText("name, youtube_handle", { exact: false })).toBeInTheDocument();
  });

  it("lists the rows the backend could not import", async () => {
    post.mockImplementation(() =>
      counts({ created: 0, updated: 0, skipped: 1, errors: ["Row 3: unknown category bikes"] }),
    );
    await userEvent.upload(renderImport(), csv());
    expect(await screen.findByText("Row 3: unknown category bikes")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("0 added, 0 updated, 1 skipped");
  });

  it("shows the backend's reason for a bad file, without counts", async () => {
    post.mockRejectedValue(new ApiError(422, { detail: "Missing columns: brand" }));
    await userEvent.upload(renderImport(), csv());
    expect(await screen.findByRole("alert")).toHaveTextContent("Missing columns: brand");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("refuses an empty file without uploading", async () => {
    await userEvent.upload(renderImport(), new File([], "empty.csv", { type: "text/csv" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The file is empty.");
    expect(post).not.toHaveBeenCalled();
  });

  it("shows Importing… and takes no second file while one uploads", async () => {
    post.mockReturnValue(new Promise(() => {}));
    const input = renderImport();
    await userEvent.upload(input, csv());
    const button = screen.getByRole("button", { name: /Importing/ });
    expect(button).toBeDisabled();
    expect(input).toBeDisabled();
  });

  it("uploads the same file again when it is picked a second time", async () => {
    post.mockImplementation(() => counts({ created: 1, updated: 0, skipped: 0, errors: [] }));
    const input = renderImport();
    const file = csv();
    await userEvent.upload(input, file);
    await screen.findByRole("status");
    await userEvent.upload(input, file);
    expect(post).toHaveBeenCalledTimes(2);
  });
});
