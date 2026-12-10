import React, { act } from "react";
import { createRoot } from "react-dom/client";
import Onboarding, { ONBOARDED_KEY, shouldOnboard } from "./Onboarding";
import { I18nProvider, applyLanguage } from "../i18n";

jest.mock("react-markdown", () => ({ children }) => children);
jest.mock("remark-gfm", () => () => {});
jest.mock("../api", () => ({
  api: { questionnaire: jest.fn(), questionnaireShown: jest.fn(), answerProfile: jest.fn(), skipQuestion: jest.fn(),
         skipAllQuestions: jest.fn() },
}));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const storage = (value) => ({ getItem: () => value, setItem: jest.fn() });

describe("when the onboarding shows", () => {
  test("at the first launch, once the empty library is known", () => {
    expect(shouldOnboard({ filesLoaded: true, files: [], storage: storage(null) })).toBe(true);
  });
  test("not before the list of files is known (the server may be down)", () => {
    expect(shouldOnboard({ filesLoaded: false, files: [], storage: storage(null) })).toBe(false);
  });
  test("not when there are documents already", () => {
    expect(shouldOnboard({ filesLoaded: true, files: [{ name: "a.pdf", status: "indexed" }], storage: storage(null) }))
      .toBe(false);
  });
  test("never again once finished or skipped", () => {
    expect(shouldOnboard({ filesLoaded: true, files: [], storage: storage("1") })).toBe(false);
  });
});

let container;
let root;
beforeEach(() => {
  const { api } = require("../api");
  api.questionnaire.mockResolvedValue({ version: 1, pending: ["age", "level"], shown: false, completed: false });
  ["questionnaireShown", "answerProfile", "skipQuestion", "skipAllQuestions"].forEach(k => api[k].mockResolvedValue({}));
  localStorage.clear();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  applyLanguage("en");
  container.remove();
});

const props = (over = {}) => ({
  files: [], imports: [], syncing: false, syncError: null, onSync: jest.fn(), onImport: jest.fn(),
  onRefresh: jest.fn(), onAsk: jest.fn(), onDone: jest.fn(), ...over,
});
const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.includes(text));
// Past the first steps: the language of the interface, then the questions about the student
const pastLanguage = () => {
  act(() => button("Continue").click());
  act(() => button("Continue").click());
};

test("Skip for now closes it for good", () => {
  const p = props();
  act(() => root.render(<Onboarding {...p} />));
  act(() => button("Skip for now").click());
  expect(p.onDone).toHaveBeenCalled();
  expect(localStorage.getItem(ONBOARDED_KEY)).toBe("1");
});

test("Google Drive starts the real sync and shows the files as they are read", () => {
  const p = props();
  act(() => root.render(<Onboarding {...p} />));
  pastLanguage();
  act(() => button("Google Drive").click());
  expect(p.onSync).toHaveBeenCalled();
  expect(container.textContent).toContain("Step 4 of 5");
  expect(button("Continue").disabled).toBe(true);                  // nothing read yet

  act(() => root.render(<Onboarding {...p} syncing
                                    files={[{ drive_id: "d1", name: "Chap1_Les processus.pdf", status: "indexed" }]} />));
  expect(container.textContent).toContain("1 file ready to search, more on the way.");
  expect(container.querySelector(".ob-file--indexed").textContent).toContain("Chap1_Les processus.pdf");
  expect(button("Continue").disabled).toBe(false);
});

test("a failed sync says why, from the server's own message", () => {
  act(() => root.render(<Onboarding {...props({ syncError: "Google Drive is not authorized: run python -m src.ingestion.auth" })} />));
  pastLanguage();
  const alert = container.querySelector("[role=alert]");
  expect(alert.textContent).toContain("python -m src.ingestion.auth");
});

test("the last step asks a first question drawn from the courses", () => {
  const p = props({ files: [{ drive_id: "d1", name: "Cours TP PLSQL.pdf", status: "indexed" }] });
  act(() => root.render(<Onboarding {...p} />));
  pastLanguage();
  act(() => button("Google Drive").click());
  act(() => button("Continue").click());
  expect(container.textContent).toContain("Your tutor is ready.");
  const card = container.querySelector(".os-card");
  expect(card.textContent).toContain("Cours TP PLSQL");
  act(() => card.click());
  expect(p.onAsk).toHaveBeenCalledWith(expect.stringContaining("Cours TP PLSQL"));
  expect(localStorage.getItem(ONBOARDED_KEY)).toBe("1");
});

test("Drive never authorized: Google's page first, then the reading step once connected", () => {
  const p = props({ drive: { state: "not_authorized", message: "Google Drive was never authorized." },
                    onConnectDrive: jest.fn() });
  act(() => root.render(<Onboarding {...p} />));
  pastLanguage();
  expect(button("Google Drive").textContent).toContain("Connect your Google account");
  act(() => button("Google Drive").click());
  expect(p.onConnectDrive).toHaveBeenCalled();
  expect(p.onSync).not.toHaveBeenCalled();
  act(() => root.render(<Onboarding {...p} drive={{ state: "connecting" }} />));
  expect(container.textContent).toContain("Finish on Google's page");
  expect(container.textContent).toContain("Step 3 of 5");
  act(() => root.render(<Onboarding {...p} drive={{ state: "connected" }} />));
  expect(container.textContent).toContain("Step 4 of 5");
});

test("a file read by OCR says its page", () => {
  const p = props({ files: [{ drive_id: "d1", name: "Scan.pdf", status: "indexing", ocr: { page: 3, pages: 12 } }] });
  act(() => root.render(<Onboarding {...p} />));
  pastLanguage();
  act(() => button("Upload files").click());
  act(() => button("Google Drive").click());
  expect(container.querySelector(".ob-file--indexing").textContent).toContain("OCR · page 3 of 12");
});

test("the first step chooses the language of the interface, kept and applied at once", () => {
  act(() => root.render(<I18nProvider initial="en"><Onboarding {...props()} /></I18nProvider>));
  expect(container.textContent).toContain("Which language do you study in?");
  act(() => button("العربية").click());
  expect(document.documentElement.dir).toBe("rtl");
  expect(localStorage.getItem("ostudy-lang")).toBe("ar");
  expect(container.querySelector("h1").textContent).toBe("مرحبًا. بأي لغة تدرس؟");
  act(() => button("Français").click());
  expect(document.documentElement.dir).toBe("ltr");
  act(() => button("Continuer").click());
  expect(container.querySelector("h1").textContent).toBe("Quelques questions sur vous");
  act(() => button("Continuer").click());
  expect(container.querySelector("h1").textContent).toBe("Où sont vos cours ?");
});

test("the second step asks about the student, before any document, each question can be skipped", async () => {
  const { api } = require("../api");
  const p = props();
  act(() => root.render(<Onboarding {...p} />));
  act(() => button("Continue").click());
  await act(async () => {});
  expect(container.textContent).toContain("Step 2 of 5");
  expect(api.questionnaireShown).toHaveBeenCalled();
  expect(container.querySelector("[role=radiogroup]").getAttribute("aria-labelledby")).toBe("lp-q-age");
  await act(async () => button("18 or older").click());
  expect(api.answerProfile).toHaveBeenCalledWith("age", "18_plus");
  expect(container.textContent).toContain("Question 2 of 2");
  await act(async () => button("Skip all").click());
  expect(api.skipAllQuestions).toHaveBeenCalled();
  expect(container.querySelector("h1").textContent).toBe("Where are your courses?");
});
