import React, { act } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { I18nProvider } from "./i18n";

jest.mock("react-markdown", () => ({ children }) => children);
jest.mock("remark-gfm", () => () => {});
jest.mock("react-pdf", () => ({ Document: () => null, Page: () => null, pdfjs: { GlobalWorkerOptions: {} } }), { virtual: true });

// Every call to the server stays pending: the app renders as it does while it loads
jest.mock("./api", () => {
  const pending = () => new Promise(() => {});
  return {
    SIGNED_OUT_EVENT: "ostudy:signed-out",
    api: new Proxy({}, { get: () => jest.fn(pending) }),
    fileContentUrl: (id) => `/files/${id}/content`,
    driveUrl: (id) => `https://drive.google.com/file/d/${id}/view`,
  };
});

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
// The browser's ids and media queries, missing from the test window
if (!globalThis.crypto?.randomUUID) {
  Object.defineProperty(globalThis, "crypto", { value: require("crypto").webcrypto, configurable: true });
}
window.matchMedia = window.matchMedia || (() => ({ matches: false, addEventListener() {}, removeEventListener() {},
                                                   addListener() {}, removeListener() {} }));

test("the whole app renders: no hook uses a function declared after it", () => {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  const errors = jest.spyOn(console, "error").mockImplementation(() => {});
  act(() => root.render(<I18nProvider><App account={{ email: "a@b.c" }} onSignOut={() => {}} /></I18nProvider>));
  expect(container.querySelector(".inputbar")).not.toBeNull();
  expect(errors.mock.calls.filter(c => String(c[0]).includes("Cannot access"))).toEqual([]);
  act(() => root.unmount());
  errors.mockRestore();
  container.remove();
});
