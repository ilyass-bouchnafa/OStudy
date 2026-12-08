import React, { act } from "react";
import { createRoot } from "react-dom/client";
import ExamCourse from "./ExamCourse";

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
  <ExamCourse file={file} folders={["CYBER", "SE_OUATIK"]} courseFiles={[{ drive_id: "spark", name: "atelier_spark.pdf" }]}
              onChange={() => {}} {...props} />));

test("an exam filed in a folder is for that folder, and another course can be chosen", () => {
  const onChange = jest.fn();
  render(exam({ exam_folder: "SE_OUATIK", exam_for: { type: "folder", id: "SE_OUATIK" }, exam_for_auto: true }), { onChange });
  const select = container.querySelector("select");
  expect(select.value).toBe("auto");
  expect(select.options[0].textContent).toBe("its folder: SE_OUATIK");
  act(() => { select.value = "folder:CYBER"; select.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ drive_id: "qcm" }), { type: "folder", id: "CYBER" });
  expect(container.textContent).not.toContain("Suggest");          // it has a course
});

test("an exam with no course asks for a suggestion, used on a click", async () => {
  const onChange = jest.fn();
  const suggest = jest.fn().mockResolvedValue({ suggestion: { type: "folder", id: "SE_OUATIK", name: "SE_OUATIK" } });
  render(exam({ exam_folder: null, exam_for: null, exam_for_auto: true }), { onChange, suggest });
  expect(container.querySelector("select").options[0].textContent).toBe("no course yet (not in a folder)");
  await act(async () => container.querySelector(".exam-course-btn").click());
  expect(suggest).toHaveBeenCalledWith("qcm");
  const use = container.querySelector(".exam-course-btn");
  expect(use.textContent).toBe("Use SE_OUATIK");
  act(() => use.click());
  expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ drive_id: "qcm" }), { type: "folder", id: "SE_OUATIK" });
});

test("without a clear match it says to choose", async () => {
  render(exam({ exam_for: null, exam_for_auto: false }), { suggest: jest.fn().mockResolvedValue({ suggestion: null }) });
  expect(container.querySelector("select").value).toBe("none");
  await act(async () => container.querySelector(".exam-course-btn").click());
  expect(container.textContent).toContain("No clear match: choose one.");
});
