import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ScriptDropzone } from "./ScriptDropzone";

const pdf = new File(["%PDF-1.4"], "weekend.pdf", { type: "application/pdf" });
const txt = new File(["INT. PLAJA - ZI"], "a.txt", { type: "text/plain" });
const docx = new File(["x"], "a.docx", {
  type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
});

const input = () => screen.getByLabelText("Script file");
const zone = () => screen.getByRole("button", { name: "Choose a script" });

describe("ScriptDropzone", () => {
  it("accepts a PDF picked with the file input", async () => {
    const onFile = vi.fn();
    render(<ScriptDropzone onFile={onFile} />);
    await userEvent.upload(input(), pdf);
    expect(onFile).toHaveBeenCalledWith(pdf);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("refuses another file type with a message", async () => {
    const onFile = vi.fn();
    render(<ScriptDropzone onFile={onFile} />);
    await userEvent.setup({ applyAccept: false }).upload(input(), docx);
    expect(screen.getByRole("alert")).toHaveTextContent("Use a PDF or a .txt file");
    expect(onFile).not.toHaveBeenCalled();
  });

  it("accepts a dropped text file", () => {
    const onFile = vi.fn();
    render(<ScriptDropzone onFile={onFile} />);
    fireEvent.drop(zone(), { dataTransfer: { files: [txt] } });
    expect(onFile).toHaveBeenCalledWith(txt);
  });

  it("keeps only the first of several dropped files", () => {
    const onFile = vi.fn();
    render(<ScriptDropzone onFile={onFile} />);
    fireEvent.drop(zone(), { dataTransfer: { files: [txt, pdf] } });
    expect(onFile).toHaveBeenCalledTimes(1);
    expect(onFile).toHaveBeenCalledWith(txt);
  });

  it("refuses a dropped file of another type", () => {
    const onFile = vi.fn();
    render(<ScriptDropzone onFile={onFile} />);
    fireEvent.drop(zone(), { dataTransfer: { files: [docx] } });
    expect(screen.getByRole("alert")).toHaveTextContent("Use a PDF or a .txt file");
    expect(onFile).not.toHaveBeenCalled();
  });

  it("shows the upload and ignores a drop while busy", () => {
    const onFile = vi.fn();
    render(<ScriptDropzone onFile={onFile} busy />);
    const busyZone = screen.getByRole("button", { name: "Uploading…" });
    expect(busyZone).toBeDisabled();
    fireEvent.drop(busyZone, { dataTransfer: { files: [txt] } });
    expect(onFile).not.toHaveBeenCalled();
  });

  it("keeps no file: the zone takes the next script at once", async () => {
    const onFile = vi.fn();
    render(<ScriptDropzone onFile={onFile} />);
    await userEvent.upload(input(), pdf);
    expect(screen.queryByText("weekend.pdf")).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
    fireEvent.drop(zone(), { dataTransfer: { files: [txt] } });
    expect(onFile.mock.calls).toEqual([[pdf], [txt]]);
  });

  it("clears the refusal after a good file", async () => {
    render(<ScriptDropzone onFile={vi.fn()} />);
    await userEvent.setup({ applyAccept: false }).upload(input(), docx);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    await userEvent.upload(input(), pdf);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
