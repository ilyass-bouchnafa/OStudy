import React, { act } from "react";
import { createRoot } from "react-dom/client";
import ExamSettings from "./ExamSettings";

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

const exam = (extra) => ({ drive_id: "qcm", name: "QCM_VF.pdf", exam: true, ...extra });
const render = (file, props = {}) => act(() => root.render(
  <ExamSettings file={file} folders={["CYBER", "SE_COURSE"]} courseFiles={[{ drive_id: "spark", name: "atelier_spark.pdf" }]}
                onMarkExam={() => {}} onChange={() => {}} onClose={() => {}} {...props} />));
const suggestBtn = () => container.querySelector(".exs-suggest");

test("an exam filed in a folder is for that folder, and another course can be chosen", () => {
  const onChange = jest.fn();
  render(exam({ exam_folder: "SE_COURSE", exam_for: { type: "folder", id: "SE_COURSE" }, exam_for_auto: true }), { onChange });
  const select = container.querySelector("select");
  expect(select.value).toBe("auto");
  expect(select.options[0].textContent).toBe("Its folder (SE_COURSE)");
  act(() => { select.value = "folder:CYBER"; select.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ drive_id: "qcm" }), { type: "folder", id: "CYBER" });
  expect(suggestBtn()).toBeNull();                                    // it has a course
});

test("an exam with no course asks for a suggestion, used on a click", async () => {
  const onChange = jest.fn();
  const suggest = jest.fn().mockResolvedValue({ suggestion: { type: "folder", id: "SE_COURSE", name: "SE_COURSE" } });
  render(exam({ exam_folder: null, exam_for: null, exam_for_auto: true }), { onChange, suggest });
  expect(container.querySelector("select").options[0].textContent).toBe("Its folder (none: at the root)");
  await act(async () => suggestBtn().click());
  expect(suggest).toHaveBeenCalledWith("qcm");
  expect(suggestBtn().textContent).toContain("Use SE_COURSE");
  act(() => suggestBtn().click());
  expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ drive_id: "qcm" }), { type: "folder", id: "SE_COURSE" });
});

test("without a clear match it says to choose", async () => {
  render(exam({ exam_for: null, exam_for_auto: false }), { suggest: jest.fn().mockResolvedValue({ suggestion: null }) });
  expect(container.querySelector("select").value).toBe("none");
  await act(async () => suggestBtn().click());
  expect(container.textContent).toContain("No clear match: choose one above.");
});

test("the switch marks a file as a past exam or not; a course is asked only for an exam", () => {
  const onMarkExam = jest.fn();
  render({ drive_id: "chap2", name: "Chap2.pdf", exam: false }, { onMarkExam });
  const toggle = container.querySelector("[role=switch]");
  expect(toggle.getAttribute("aria-checked")).toBe("false");
  expect(container.querySelector("select")).toBeNull();
  act(() => toggle.click());
  expect(onMarkExam).toHaveBeenCalledWith(expect.objectContaining({ drive_id: "chap2" }), true);
});
