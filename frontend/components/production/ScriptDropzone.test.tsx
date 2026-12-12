import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ScriptDropzone } from "./ScriptDropzone";

const pdf = new File(["%PDF-1.4"], "weekend.pdf", { type: "application/pdf" });
const txt = new File(["INT. PLAJA - ZI"], "a.txt", { type: "text/plain" });
const docx = new File(["x"], "a.docx", {
  type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
});

/** Holds the file like the intake form does, and reports every change. */
function Harness({ onFile }: { onFile: (file: File | null) => void }) {
  const [file, setFile] = useState<File | null>(null);
  return (
    <ScriptDropzone
      file={file}
      onFile={(next) => {
        onFile(next);
        setFile(next);
      }}
    />
  );
}

const input = () => screen.getByLabelText("Script file");
const zone = () => screen.getByRole("button", { name: "Choose a script" });

describe("ScriptDropzone", () => {
  it("accepts a PDF picked with the file input", async () => {
    const onFile = vi.fn();
    render(<ScriptDropzone file={null} onFile={onFile} />);
    await userEvent.upload(input(), pdf);
    expect(onFile).toHaveBeenCalledWith(pdf);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("refuses another file type with a message", async () => {
    const onFile = vi.fn();
    render(<ScriptDropzone file={null} onFile={onFile} />);
    await userEvent.setup({ applyAccept: false }).upload(input(), docx);
    expect(screen.getByRole("alert")).toHaveTextContent("Use a PDF or a .txt file");
    expect(onFile).not.toHaveBeenCalled();
  });

  it("accepts a dropped text file", () => {
    const onFile = vi.fn();
    render(<ScriptDropzone file={null} onFile={onFile} />);
    fireEvent.drop(zone(), { dataTransfer: { files: [txt] } });
    expect(onFile).toHaveBeenCalledWith(txt);
  });

  it("keeps only the first of several dropped files", () => {
    const onFile = vi.fn();
    render(<ScriptDropzone file={null} onFile={onFile} />);
    fireEvent.drop(zone(), { dataTransfer: { files: [txt, pdf] } });
    expect(onFile).toHaveBeenCalledTimes(1);
    expect(onFile).toHaveBeenCalledWith(txt);
  });

  it("refuses a dropped file of another type", () => {
    const onFile = vi.fn();
    render(<ScriptDropzone file={null} onFile={onFile} />);
    fireEvent.drop(zone(), { dataTransfer: { files: [docx] } });
    expect(screen.getByRole("alert")).toHaveTextContent("Use a PDF or a .txt file");
    expect(onFile).not.toHaveBeenCalled();
  });

  it("ignores a drop while disabled", () => {
    const onFile = vi.fn();
    render(<ScriptDropzone file={null} onFile={onFile} disabled />);
    fireEvent.drop(screen.getByRole("button", { name: "Choose a script" }), {
      dataTransfer: { files: [txt] },
    });
    expect(onFile).not.toHaveBeenCalled();
  });

  it("shows the kept file with Replace and Remove", async () => {
    const onFile = vi.fn();
    render(<Harness onFile={onFile} />);
    await userEvent.upload(input(), pdf);
    expect(screen.getByText("weekend.pdf")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Replace" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(onFile).toHaveBeenLastCalledWith(null);
    expect(zone()).toBeInTheDocument();
  });

  it("clears the refusal after a good file", async () => {
    render(<ScriptDropzone file={null} onFile={vi.fn()} />);
    await userEvent.setup({ applyAccept: false }).upload(input(), docx);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    await userEvent.upload(input(), pdf);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
