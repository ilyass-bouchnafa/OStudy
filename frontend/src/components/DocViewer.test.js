import React, { act } from "react";
import { createRoot } from "react-dom/client";
import DocViewer from "./DocViewer";
import { api } from "../api";

// react-markdown is an ES module Jest does not transform: a plain stand-in renders the text
jest.mock("react-markdown", () => ({ children }) => <div className="md-stub">{children}</div>);
jest.mock("remark-gfm", () => () => {});
jest.mock("../api", () => ({ api: { getFileView: jest.fn() }, driveUrl: (id) => `https://drive/${id}` }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let container;
let root;

beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  Element.prototype.scrollIntoView = jest.fn();
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

async function open(view, source) {
  api.getFileView.mockResolvedValue({ name: source.file, format: source.format, markdown: false, truncated: false,
                                      omitted_images: 0, ...view });
  await act(async () => {
    root.render(<DocViewer source={{ drive_id: "d1", ...source }} onClose={() => {}} />);
  });
}

const marks = () => [...container.querySelectorAll("mark.dv-mark")].map(m => m.textContent).join("|");

const deck = {
  kind: "slides",
  slides: [
    { number: 1, title: "Processus", blocks: [{ type: "text", paragraphs: [{ text: "Un processus a sa memoire.", level: 0 }] }] },
    { number: 2, title: "Threads", notes: "Insister sur le partage du tas.",
      blocks: [{ type: "text", paragraphs: [{ text: "Un thread partage la memoire", level: 0 },
                                            { text: "du processus.", level: 1 }] },
               { type: "table", rows: [["Processus", "Thread"], ["Lourd", "Leger"]] }] },
  ],
};

test("a deck opens at the cited slide with the passage highlighted on it", async () => {
  await open(deck, { file: "cours.pptx", format: "pptx", page: 2,
                     excerpts: ["Threads\nUn thread partage la memoire\ndu processus."] });
  expect(marks()).toBe("Threads|Un thread partage la memoire|du processus");
  const slide2 = container.querySelector('[data-slide="2"]');
  expect(slide2.querySelectorAll("mark")).toHaveLength(3);
  expect(container.querySelector('[data-slide="1"] mark')).toBeNull();
  expect(container.textContent).toContain("2 / 2");
  expect(container.textContent).toContain("Speaker notes");
  expect(container.querySelector(".pv-note")).toBeNull();
});

test("a text file is shown as is with the passage highlighted", async () => {
  await open({ kind: "text", text: "Chapitre 1\n\nLe noyau gere les interruptions materielles.\nFin." },
             { file: "notes.txt", format: "txt", page: 1, excerpts: ["le noyau gère les interruptions matérielles"] });
  expect(container.querySelector("pre.dv-pre")).not.toBeNull();
  expect(marks()).toBe("Le noyau gere les interruptions materielles");
});

test("a Markdown passage is found although the rendered text has no markup", async () => {
  await open({ kind: "text", markdown: true, text: "La **pagination** a la demande charge une page au besoin." },
             { file: "notes.md", format: "md", page: 1, excerpts: ["La **pagination** a la demande charge une page"] });
  expect(container.querySelector(".md-stub")).not.toBeNull();
  expect(marks()).not.toBe("");
});

test("a passage that is not in the document is reported, an old answer without passage is not", async () => {
  await open({ kind: "text", text: "Rien a voir." }, { file: "a.txt", format: "txt", page: 1, excerpts: ["la pagination a la demande"] });
  expect(container.querySelector(".pv-note").textContent).toContain("could not be located");
  await open({ kind: "text", text: "Rien a voir." }, { file: "b.txt", format: "txt", page: 1 });
  expect(container.querySelector(".pv-note")).toBeNull();
});

test("an error from the server is shown in the panel", async () => {
  api.getFileView.mockRejectedValue(new Error("Unknown file."));
  await act(async () => {
    root.render(<DocViewer source={{ drive_id: "x", file: "x.docx", format: "docx", page: 1 }} onClose={() => {}} />);
  });
  expect(container.querySelector(".pv-error").textContent).toContain("Unknown file.");
});
