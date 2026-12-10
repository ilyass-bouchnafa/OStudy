import React, { act } from "react";
import { createRoot } from "react-dom/client";
import SignIn from "./SignIn";
import { api } from "../api";
import { I18nProvider, applyLanguage } from "../i18n";
import { canAddComputerFolders } from "../account";
import { onboardedKey, ONBOARDED_KEY } from "./Onboarding";

jest.mock("../api", () => ({
  api: { authMethods: jest.fn(), login: jest.fn(), register: jest.fn(), googleSignInUrl: () => "http://api/auth/google/start",
         requestReset: jest.fn(), resetPassword: jest.fn() },
}));

jest.mock("react-markdown", () => ({ children }) => children);
jest.mock("remark-gfm", () => () => {});

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;

beforeEach(() => {
  applyLanguage("en");
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  window.history.replaceState(null, "", "/");
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  jest.resetAllMocks();
});

const show = async (onSignedIn = jest.fn(), props = {}) => {
  await act(async () => { root.render(<I18nProvider><SignIn onSignedIn={onSignedIn} {...props} /></I18nProvider>); });
  return onSignedIn;
};

const type = (input, value) => {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  act(() => { setter.call(input, value); input.dispatchEvent(new Event("input", { bubbles: true })); });
};

const fill = (email, password) => {
  type(container.querySelector('input[type="email"]'), email);
  type(container.querySelector('input[autocomplete$="password"]'), password);
};

const submit = async () => {
  await act(async () => { container.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })); });
};

test("signs in with an email and a password", async () => {
  api.authMethods.mockResolvedValue({ password: true, google: false, first: false });
  const account = { email: "ines@example.com", computer_owner: true };
  api.login.mockResolvedValue(account);
  const onSignedIn = await show();
  expect(container.querySelector("h1").textContent).toBe("Welcome back");
  fill(" ines@example.com ", "correct horse battery");
  await submit();
  expect(api.login).toHaveBeenCalledWith({ email: "ines@example.com", password: "correct horse battery" });
  expect(onSignedIn).toHaveBeenCalledWith(account);
});

test("the first visit opens on Create account, saying the first account keeps what is there", async () => {
  api.authMethods.mockResolvedValue({ password: true, google: false, first: true });
  api.register.mockResolvedValue({ email: "ines@example.com" });
  await show();
  expect(container.querySelector("h1").textContent).toBe("Create your account");
  expect(container.textContent).toContain("keeps the courses and conversations already here");
  fill("ines@example.com", "correct horse battery");
  await submit();
  expect(api.register).toHaveBeenCalled();
  expect(api.login).not.toHaveBeenCalled();
});

test("Google is offered only when the server has its client", async () => {
  api.authMethods.mockResolvedValue({ password: true, google: false, first: false });
  await show();
  expect(container.textContent).not.toContain("Continue with Google");
  act(() => root.unmount());
  root = createRoot(container);
  api.authMethods.mockResolvedValue({ password: true, google: true, first: false });
  await show();
  const google = [...container.querySelectorAll("a")].find(a => a.textContent.includes("Continue with Google"));
  expect(google.getAttribute("href")).toBe("http://api/auth/google/start");
});

test("a refusal is told in a sentence, from the server's code", async () => {
  api.authMethods.mockResolvedValue({ password: true, google: false, first: false });
  api.login.mockRejectedValue(Object.assign(new Error("Wrong email or password."), { code: "wrong_credentials", status: 401 }));
  const onSignedIn = await show();
  fill("ines@example.com", "wrong horse battery");
  await submit();
  expect(container.querySelector('[role="alert"]').textContent).toContain("Wrong email or password.");
  expect(container.querySelector('input[autocomplete="current-password"]').getAttribute("aria-invalid")).toBe("true");
  expect(onSignedIn).not.toHaveBeenCalled();
});

test("a Google return that did not finish is explained, and the address cleaned", async () => {
  window.history.replaceState(null, "", "/#signin=google_cancelled");
  api.authMethods.mockResolvedValue({ password: true, google: true, first: false });
  await show();
  expect(container.textContent).toContain("Google sign-in was cancelled.");
  expect(window.location.hash).toBe("");
});

test("the site's Get started opens Create account, and the page leads back to the site", async () => {
  window.history.replaceState(null, "", "/#signup");
  api.authMethods.mockResolvedValue({ password: true, google: false, first: false });
  await act(async () => {
    root.render(<I18nProvider><SignIn onSignedIn={jest.fn()} siteUrl="/site/index.html" /></I18nProvider>);
  });
  expect(container.querySelector("h1").textContent).toBe("Create your account");
  expect(container.querySelector(".si-back").getAttribute("href")).toBe("/site/index.html");
  expect(container.querySelector(".si-zellige").getAttribute("aria-hidden")).toBe("true");
});

test("without the site, no link back to it", async () => {
  api.authMethods.mockResolvedValue({ password: true, google: false, first: false });
  await show();
  expect(container.querySelector(".si-back")).toBeNull();
});

test("without the server, the page says so", async () => {
  api.authMethods.mockRejectedValue(new TypeError("Failed to fetch"));
  await show();
  expect(container.textContent).toContain("can't reach its server");
});

test("the password can be shown, and the page follows the language", async () => {
  api.authMethods.mockResolvedValue({ password: true, google: false, first: false });
  await show();
  const password = container.querySelector('input[autocomplete="current-password"]');
  expect(password.type).toBe("password");
  act(() => container.querySelector(".si-eye").click());
  expect(password.type).toBe("text");
  act(() => {
    const select = container.querySelector(".si-lang select");
    select.value = "fr";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(container.querySelector("h1").textContent).toBe("Bon retour");
});

test("each account has its own onboarding, and only the owner adds the computer's folders", () => {
  expect(onboardedKey({ email: "ines@example.com", computer_owner: true })).toBe(ONBOARDED_KEY);
  expect(onboardedKey({ email: "yanis@example.com", computer_owner: false })).toBe(`${ONBOARDED_KEY}:yanis@example.com`);
  expect(canAddComputerFolders({ computer_owner: true })).toBe(true);
  expect(canAddComputerFolders({ computer_owner: false })).toBe(false);
});

describe("a forgotten password", () => {
  beforeEach(() => window.localStorage.removeItem("ostudy-lang"));
  const byText = (text) => [...container.querySelectorAll("button")].find(b => b.textContent === text);

  test("asks for the address, then says an e-mail is on its way whatever the address", async () => {
    api.authMethods.mockResolvedValue({ password: true, google: true, mail: true, first: false });
    api.requestReset.mockResolvedValue({ sent: true });
    await show();
    await act(async () => byText("Forgot your password?").click());
    expect(container.querySelector("h1").textContent).toBe("Forgot your password?");
    expect(container.querySelector('input[autocomplete$="password"]')).toBe(null);
    expect(container.querySelector(".si-google")).toBe(null);
    type(container.querySelector('input[type="email"]'), " ines@example.com ");
    await submit();
    expect(api.requestReset).toHaveBeenCalledWith("ines@example.com", "en");
    expect(container.textContent).toContain("If an account uses this address");
    await act(async () => byText("Back to sign in").click());
    expect(container.querySelector("h1").textContent).toBe("Welcome back");
  });

  test("without e-mail on the server, it says so", async () => {
    api.authMethods.mockResolvedValue({ password: true, google: false, mail: false, first: false });
    api.requestReset.mockRejectedValue(Object.assign(new Error("not set up"), { code: "mail_off", status: 503 }));
    await show();
    await act(async () => byText("Forgot your password?").click());
    type(container.querySelector('input[type="email"]'), "ines@example.com");
    await submit();
    expect(container.textContent).toContain("E-mail sending is not set up on this server yet");
  });

  test("the link of the e-mail opens the new password, which signs in", async () => {
    api.authMethods.mockResolvedValue({ password: true, google: false, mail: true, first: false });
    const account = { email: "ines@example.com" };
    api.resetPassword.mockResolvedValue(account);
    const onSignedIn = await show(jest.fn(), { resetToken: "tok-123" });
    expect(container.querySelector("h1").textContent).toBe("Choose a new password");
    expect(container.querySelector('input[type="email"]')).toBe(null);
    type(container.querySelector('input[autocomplete="new-password"]'), "a brand new secret");
    await submit();
    expect(api.resetPassword).toHaveBeenCalledWith("tok-123", "a brand new secret");
    expect(onSignedIn).toHaveBeenCalledWith(account);
  });

  test("a link that no longer works says so", async () => {
    api.authMethods.mockResolvedValue({ password: true, google: false, mail: true, first: false });
    await show(jest.fn(), { notice: "bad_link" });
    expect(container.textContent).toContain("This link no longer works");
  });
});
