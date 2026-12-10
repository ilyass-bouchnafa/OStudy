import React, { act } from "react";
import { createRoot } from "react-dom/client";
import AccountGate, { SITE_URL } from "./AccountGate";
import { api } from "../api";

jest.mock("../App", () => ({ account, onSignOut }) => (
  <div>app of {account.email}<button onClick={onSignOut}>out</button></div>
));
jest.mock("./SignIn", () => ({ onSignedIn, siteUrl, notice, resetToken }) => (
  <button data-site={siteUrl || ""} data-notice={notice || ""} data-reset={resetToken || ""}
          onClick={() => onSignedIn({ email: "yanis@example.com" })}>sign-in page</button>
));
jest.mock("../api", () => ({ SIGNED_OUT_EVENT: "ostudy:signed-out",
                             api: { me: jest.fn(), logout: jest.fn(), verifyEmail: jest.fn() } }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => { container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container); });
afterEach(() => { act(() => root.unmount()); container.remove(); jest.resetAllMocks(); });

const noSite = () => Promise.resolve(false);
const show = async (props = { checkSite: noSite }) => { await act(async () => { root.render(<AccountGate {...props} />); }); };

test("a session still open goes straight to the app", async () => {
  api.me.mockResolvedValue({ email: "ines@example.com" });
  await show();
  expect(container.textContent).toContain("app of ines@example.com");
});

test("without a session, the sign-in page; once signed in, the app", async () => {
  api.me.mockRejectedValue(Object.assign(new Error("Sign in first."), { status: 401 }));
  await show();
  expect(container.textContent).toBe("sign-in page");
  await act(async () => container.querySelector("button").click());
  expect(container.textContent).toContain("app of yanis@example.com");
});

test("signing out, or a session that ends elsewhere, brings the sign-in page back", async () => {
  api.me.mockResolvedValue({ email: "ines@example.com" });
  api.logout.mockResolvedValue({ signed_out: true });
  await show();
  await act(async () => container.querySelector("button").click());
  expect(api.logout).toHaveBeenCalled();
  expect(container.textContent).toBe("sign-in page");

  await act(async () => container.querySelector("button").click());
  expect(container.textContent).toContain("app of yanis@example.com");
  await act(async () => { window.dispatchEvent(new Event("ostudy:signed-out")); });
  expect(container.textContent).toBe("sign-in page");
});

describe("with the site served by the app", () => {
  const withSite = () => Promise.resolve(true);
  afterEach(() => window.history.replaceState(null, "", "/"));

  test("a visitor who is not signed in lands on the home page of the site", async () => {
    api.me.mockRejectedValue(Object.assign(new Error("Sign in first."), { status: 401 }));
    const navigate = jest.fn();
    await show({ checkSite: withSite, navigate });
    expect(navigate).toHaveBeenCalledWith(SITE_URL);
    expect(container.textContent).toBe("");
  });

  test("the site's Sign in and Get started open the sign-in page, with a way back to the site", async () => {
    window.history.replaceState(null, "", "/#signup");
    api.me.mockRejectedValue(Object.assign(new Error("Sign in first."), { status: 401 }));
    const navigate = jest.fn();
    await show({ checkSite: withSite, navigate });
    expect(navigate).not.toHaveBeenCalled();
    expect(container.querySelector("button").dataset.site).toBe(SITE_URL);
    await act(async () => container.querySelector("button").click());
    expect(container.textContent).toContain("app of yanis@example.com");
    expect(window.location.hash).toBe("");
  });

  test("signed in, straight to the app; signing out goes back to the home page", async () => {
    api.me.mockResolvedValue({ email: "ines@example.com" });
    api.logout.mockResolvedValue({ signed_out: true });
    const navigate = jest.fn();
    await show({ checkSite: withSite, navigate });
    expect(container.textContent).toContain("app of ines@example.com");
    expect(navigate).not.toHaveBeenCalled();
    await act(async () => container.querySelector("button").click());
    expect(navigate).toHaveBeenCalledWith(SITE_URL);
  });
});

describe("the links of e-mails", () => {
  afterEach(() => window.history.replaceState(null, "", "/"));
  const signedOut = () => api.me.mockRejectedValue(Object.assign(new Error("Sign in first."), { status: 401 }));

  test("an address confirmed while signed out says so on the sign-in page", async () => {
    window.history.replaceState(null, "", "/#verify=tok-1");
    api.verifyEmail.mockResolvedValue({ email: "ines@example.com", email_verified: true });
    signedOut();
    await show();
    expect(api.verifyEmail).toHaveBeenCalledWith("tok-1");
    expect(container.querySelector("button").dataset.notice).toBe("verified");
    expect(window.location.hash).toBe("#settings/profile");
  });

  test("an address confirmed while signed in opens the profile", async () => {
    window.history.replaceState(null, "", "/#verify=tok-1");
    api.verifyEmail.mockResolvedValue({ email: "ines@example.com", email_verified: true });
    api.me.mockResolvedValue({ email: "ines@example.com", email_verified: true });
    await show();
    expect(container.textContent).toContain("app of ines@example.com");
    expect(window.location.hash).toBe("#settings/profile");
  });

  test("a link used already is said, and the address bar is cleaned", async () => {
    window.history.replaceState(null, "", "/#verify=tok-old");
    api.verifyEmail.mockRejectedValue(Object.assign(new Error("no"), { code: "bad_link", status: 400 }));
    signedOut();
    await show();
    expect(container.querySelector("button").dataset.notice).toBe("bad_link");
    expect(window.location.hash).toBe("");
  });

  test("a reset link opens the new password even when signed in", async () => {
    window.history.replaceState(null, "", "/#reset=tok-2");
    api.me.mockResolvedValue({ email: "ines@example.com" });
    await show();
    expect(container.querySelector("button").dataset.reset).toBe("tok-2");
    await act(async () => container.querySelector("button").click());
    expect(container.textContent).toContain("app of yanis@example.com");
    expect(window.location.hash).toBe("");
  });
});
