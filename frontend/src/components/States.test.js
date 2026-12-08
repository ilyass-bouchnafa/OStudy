import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { FolderPlus, WifiOff } from "lucide-react";
import { AnswerSkeleton, EmptyState, Notice } from "./States";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

test("an empty state says what is missing and offers the next step", () => {
  const onUpload = jest.fn();
  act(() => root.render(
    <EmptyState icon={FolderPlus} title="No documents yet" variant="dashed"
                actions={<button onClick={onUpload}>Upload files</button>}>
      Import your course files.
    </EmptyState>));
  const empty = container.querySelector(".os-empty");
  expect(empty.className).toContain("os-empty--dashed");
  expect(empty.querySelector(".os-empty-title").textContent).toBe("No documents yet");
  expect(empty.querySelector(".os-empty-text").textContent).toBe("Import your course files.");
  expect(empty.querySelector(".os-empty-icon svg")).not.toBeNull();
  act(() => empty.querySelector("button").click());
  expect(onUpload).toHaveBeenCalled();
});

test("a notice carries an icon and a sentence; only a danger interrupts", () => {
  act(() => root.render(<Notice tone="danger" icon={WifiOff} title="OStudy can't reach its server">Try again.</Notice>));
  let notice = container.querySelector(".os-notice");
  expect(notice.className).toContain("os-notice--danger");
  expect(notice.getAttribute("role")).toBe("alert");
  expect(notice.querySelector(".os-notice-icon svg")).not.toBeNull();
  expect(notice.textContent).toContain("Try again.");

  act(() => root.render(<Notice tone="warning" title="Answered by a backup model">Groq used its quota.</Notice>));
  notice = container.querySelector(".os-notice");
  expect(notice.getAttribute("role")).toBe("status");
  expect(notice.querySelector(".os-notice-icon svg")).not.toBeNull();     // a default icon for the tone

  act(() => root.render(<Notice title="Scanned pages take longer" />));
  expect(container.querySelector(".os-notice").className).toContain("os-notice--info");
});

test("the answer skeleton is hidden from screen readers", () => {
  act(() => root.render(<AnswerSkeleton />));
  const skeleton = container.querySelector(".os-skeleton");
  expect(skeleton.getAttribute("aria-hidden")).toBe("true");
  expect(skeleton.querySelectorAll(".os-sk")).toHaveLength(5);
});
