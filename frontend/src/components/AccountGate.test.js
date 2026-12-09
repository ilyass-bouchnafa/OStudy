import React, { act } from "react";
import { createRoot } from "react-dom/client";
import AccountGate from "./AccountGate";
import { api } from "../api";

jest.mock("../App", () => ({ account, onSignOut }) => (
  <div>app of {account.email}<button onClick={onSignOut}>out</button></div>
));
jest.mock("./SignIn", () => ({ onSignedIn }) => (
  <button onClick={() => onSignedIn({ email: "yanis@example.com" })}>sign-in page</button>
));
jest.mock("../api", () => ({ SIGNED_OUT_EVENT: "ostudy:signed-out", api: { me: jest.fn(), logout: jest.fn() } }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => { container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container); });
afterEach(() => { act(() => root.unmount()); container.remove(); jest.resetAllMocks(); });

const show = async () => { await act(async () => { root.render(<AccountGate />); }); };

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
