import React, { act } from "react";
import { createRoot } from "react-dom/client";
import ExportMenu, { exportMarkdown, printableHtml } from "./ExportMenu";
import { api } from "../api";

jest.mock("../api", () => ({ api: { exportDocx: jest.fn() } }));
jest.mock("react-markdown", () => ({ children }) => <div className="md">{children}</div>);
jest.mock("remark-gfm", () => () => {});

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  jest.clearAllMocks();
  URL.createObjectURL = jest.fn(() => "blob:x");
  URL.revokeObjectURL = jest.fn();
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const SOURCES = [{ file: "Cours.pdf", page: 5, format: "pdf" }, { file: "Cours.pdf", page: 5, format: "pdf" },
                 { file: "Slides.pptx", page: 2, format: "pptx" }];
const CONTENT = "## Oracle\n- **Séquence** : numéros uniques [Cours.pdf, Page 5]";
const render = () => act(() => root.render(<ExportMenu title="Revision sheet · Oracle/PLSQL" content={CONTENT} sources={SOURCES} />));
const open = () => act(() => container.querySelector("[title^='Export']").click());
const item = (text) => [...container.querySelectorAll("[role=menuitem]")].find(b => b.textContent.includes(text));
const flush = () => act(() => new Promise(r => setTimeout(r, 0)));

test("Markdown: the title, the text, then each cited page once", () => {
  expect(exportMarkdown("Fiche", CONTENT, SOURCES)).toBe(
    `# Fiche\n\n${CONTENT}\n\n## Sources\n\n- Cours.pdf, Page 5\n- Slides.pptx, Slide 2\n`);
  const saved = jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () {
    expect(this.download).toBe("Revision sheet Oracle PLSQL.md");
  });
  render();
  open();
  act(() => item("Markdown").click());
  expect(saved).toHaveBeenCalled();
  saved.mockRestore();
});

test("Word: asked to the backend with the title, the text and the sources", async () => {
  api.exportDocx.mockResolvedValue(new Blob(["docx"]));
  const saved = jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () {
    expect(this.download).toBe("Revision sheet Oracle PLSQL.docx");
  });
  render();
  open();
  act(() => item("Word").click());
  await flush();
  expect(api.exportDocx).toHaveBeenCalledWith({ title: "Revision sheet · Oracle/PLSQL", content: CONTENT, sources: SOURCES });
  expect(saved).toHaveBeenCalled();
  saved.mockRestore();
});

test("Word: an error is shown in the menu", async () => {
  api.exportDocx.mockRejectedValue(new Error("Backend unreachable"));
  render();
  open();
  act(() => item("Word").click());
  await flush();
  expect(container.querySelector(".export-error").textContent).toBe("Backend unreachable");
});

test("PDF: a printable page with the text and the sources", async () => {
  const html = await printableHtml("Fiche <Oracle>", CONTENT, SOURCES);
  expect(html).toContain("<title>Fiche &lt;Oracle&gt;</title>");
  expect(html).toContain("Séquence");
  expect(html).toContain("<li>Slides.pptx, Slide 2</li>");
  const page = { document: { write: jest.fn(), close: jest.fn() }, focus: jest.fn(), print: jest.fn() };
  window.open = jest.fn(() => page);
  render();
  open();
  act(() => item("PDF").click());
  expect(window.open).toHaveBeenCalled();             // at the click itself
  await act(() => new Promise(r => setTimeout(r, 400)));
  expect(page.document.write.mock.calls[0][0]).toContain("Revision sheet · Oracle/PLSQL");
  expect(page.print).toHaveBeenCalled();
});
