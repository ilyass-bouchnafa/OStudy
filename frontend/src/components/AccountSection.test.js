import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { api } from "../api";
import { AccountContext, SetAccountContext } from "../account";
import { I18nProvider, applyLanguage } from "../i18n";
import { AppearanceSection, ProfileSection, SecuritySection } from "./AccountSection";
import { LanguageMenu, ProfileMenu, UserAvatar } from "./AccountMenu";

jest.mock("../api", () => ({
  SIGNED_OUT_EVENT: "ostudy:signed-out",
  api: { updateProfile: jest.fn(), uploadPhoto: jest.fn(), removePhoto: jest.fn(), photoUrl: (v) => `photo?v=${v}`,
         sendVerification: jest.fn(), changePassword: jest.fn(), getSessions: jest.fn(), endSession: jest.fn(),
         endOtherSessions: jest.fn(), deleteAccount: jest.fn() },
}));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const INES = { email: "ines@example.com", name: "Inès Haddad", password: true, google: false, computer_owner: false,
               email_verified: false, photo: false };
let container;
let root;
let setAccount;
beforeEach(() => {
  applyLanguage("en");
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  setAccount = jest.fn();
});
afterEach(() => { act(() => root.unmount()); container.remove(); jest.resetAllMocks(); });

const show = async (node, account = INES) => {
  await act(async () => root.render(
    <I18nProvider>
      <SetAccountContext.Provider value={setAccount}>
        <AccountContext.Provider value={account}>{node}</AccountContext.Provider>
      </SetAccountContext.Provider>
    </I18nProvider>));
};
const flush = () => act(() => new Promise(resolve => setTimeout(resolve, 0)));
const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.trim() === text);
const typeIn = (input, value) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
});
const submit = (form) => act(async () => form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));

describe("Profile", () => {
  test("the name is saved and shown everywhere", async () => {
    api.updateProfile.mockResolvedValue({ ...INES, name: "Inès H." });
    await show(<ProfileSection />);
    expect(container.querySelector(".user-avatar").textContent).toBe("IH");
    expect(button("Save").disabled).toBe(true);
    await typeIn(container.querySelector("#ac-name"), "  Inès H. ");
    await submit(container.querySelector("#ac-name").closest("form"));
    expect(api.updateProfile).toHaveBeenCalledWith("Inès H.");
    expect(setAccount.mock.calls[0][0].name).toBe("Inès H.");
    expect(container.textContent).toContain("Saved.");
  });

  test("a photo is sent, and a refused one says why", async () => {
    api.uploadPhoto.mockRejectedValueOnce(Object.assign(new Error("The photo can weigh at most 2 MB."), { code: "bad_photo" }));
    await show(<ProfileSection />);
    const input = container.querySelector('input[type="file"]');
    const file = new File(["x"], "me.png", { type: "image/png" });
    Object.defineProperty(input, "files", { value: [file], configurable: true });
    await act(async () => input.dispatchEvent(new Event("change", { bubbles: true })));
    await flush();
    expect(api.uploadPhoto).toHaveBeenCalledWith(file);
    expect(container.textContent).toContain("at most 2 MB");
  });

  test("an address not confirmed gets a link, in the language of the interface", async () => {
    api.sendVerification.mockResolvedValue({ sent: true });
    await show(<ProfileSection />);
    expect(container.textContent).toContain("Not confirmed");
    await act(async () => button("Send a confirmation link").click());
    await flush();
    expect(api.sendVerification).toHaveBeenCalledWith("en");
    expect(container.textContent).toContain("E-mail sent to ines@example.com");
  });

  test("without e-mail on the server, the button says it is not set up", async () => {
    api.sendVerification.mockRejectedValue(Object.assign(new Error("x"), { code: "mail_off", status: 503 }));
    await show(<ProfileSection />);
    await act(async () => button("Send a confirmation link").click());
    await flush();
    expect(container.textContent).toContain("E-mail sending is not set up on this server yet.");
  });

  test("a confirmed address says so and offers no link", async () => {
    await show(<ProfileSection />, { ...INES, email_verified: true, google: true });
    expect(container.textContent).toContain("Confirmed");
    expect(button("Send a confirmation link")).toBeUndefined();
    expect(container.querySelector(".ac-methods").textContent).toContain("Google");
  });
});

describe("Security", () => {
  beforeEach(() => api.getSessions.mockResolvedValue({ sessions: [
    { id: "aaaa", device: "Firefox on Windows", created_at: 1, last_used: 1765000000, current: true },
    { id: "bbbb", device: "Chrome on Android", created_at: 1, last_used: 1765000000, current: false }] }));

  test("the password is changed with the current one", async () => {
    api.changePassword.mockResolvedValue(INES);
    await show(<SecuritySection />);
    const [current, next] = container.querySelectorAll('input[type="password"]');
    await typeIn(current, "correct horse battery");
    await typeIn(next, "a brand new secret");
    await submit(current.closest("form"));
    expect(api.changePassword).toHaveBeenCalledWith("correct horse battery", "a brand new secret");
    expect(container.textContent).toContain("Your other sessions were signed out.");
  });

  test("a Google account sets a password without a current one", async () => {
    api.changePassword.mockResolvedValue({ ...INES, password: true });
    await show(<SecuritySection />, { ...INES, password: false, google: true });
    const forms = container.querySelectorAll("form");
    expect(forms[0].querySelectorAll("input").length).toBe(1);
    await typeIn(forms[0].querySelector("input"), "a brand new secret");
    await submit(forms[0]);
    expect(api.changePassword).toHaveBeenCalledWith(null, "a brand new secret");
  });

  test("the devices are listed; another one or all the others are signed out", async () => {
    api.endSession.mockResolvedValue({ ended: 1 });
    api.endOtherSessions.mockResolvedValue({ ended: 1 });
    await show(<SecuritySection />);
    await flush();
    const rows = [...container.querySelectorAll(".ac-session")];
    expect(rows.map(r => r.querySelector(".ac-session-device").textContent)).toEqual(["Firefox on Windows", "Chrome on Android"]);
    expect(rows[0].textContent).toContain("This device");
    expect(rows[0].querySelector("button")).toBe(null);
    await act(async () => rows[1].querySelector("button").click());
    await flush();
    expect(api.endSession).toHaveBeenCalledWith("bbbb");
    await act(async () => button("Sign out of all other devices").click());
    await flush();
    expect(api.endOtherSessions).toHaveBeenCalled();
    expect(container.textContent).toContain("1 session signed out.");
  });

  test("deleting the account asks for the password, then signs out", async () => {
    api.deleteAccount.mockResolvedValue({ signed_out: true });
    const ended = jest.fn();
    window.addEventListener("ostudy:signed-out", ended);
    await show(<SecuritySection />);
    const form = container.querySelector(".ac-danger");
    expect(button("Delete my account").disabled).toBe(true);
    await typeIn(form.querySelector("input"), "correct horse battery");
    await submit(form);
    expect(api.deleteAccount).toHaveBeenCalledWith("correct horse battery");
    expect(ended).toHaveBeenCalled();
    window.removeEventListener("ostudy:signed-out", ended);
  });

  test("the computer owner's account explains why it cannot be deleted", async () => {
    await show(<SecuritySection />, { ...INES, computer_owner: true });
    expect(button("Delete my account")).toBeUndefined();
    expect(container.querySelector(".ac-danger").textContent).toContain("cannot be deleted from the app");
  });
});

test("Appearance chooses the theme", async () => {
  const theme = { choice: "system", choose: jest.fn() };
  await show(<AppearanceSection theme={theme} />);
  const radios = [...container.querySelectorAll('[role="radio"]')];
  expect(radios.map(r => r.getAttribute("aria-checked"))).toEqual(["true", "false", "false"]);
  await act(async () => radios[2].click());
  expect(theme.choose).toHaveBeenCalledWith("dark");
});

describe("the sidebar", () => {
  test("the photo, else the initials, else the first letter of the address", async () => {
    await show(<UserAvatar account={{ ...INES, photo: true, photoVersion: 7 }} />);
    expect(container.querySelector("img").getAttribute("src")).toBe("photo?v=7");
    await show(<UserAvatar account={{ ...INES, name: null }} />);
    expect(container.textContent).toBe("I");
  });

  test("the profile opens its menu, each item leads to its part", async () => {
    const onOpenPart = jest.fn();
    const onSignOut = jest.fn();
    await show(<ProfileMenu account={INES} onOpenPart={onOpenPart} onOpenSettings={jest.fn()} onSignOut={onSignOut} />);
    expect(container.querySelector(".pm-name").textContent).toBe("Inès Haddad");
    await act(async () => container.querySelector(".pm-trigger").click());
    const items = [...container.querySelectorAll('[role="menuitem"]')].map(i => i.textContent);
    expect(items).toEqual(["Profile", "Security", "Appearance", "Settings", "Sign out"]);
    await act(async () => container.querySelectorAll('[role="menuitem"]')[1].click());
    expect(onOpenPart).toHaveBeenCalledWith("security");
    expect(container.querySelector(".pm-menu")).toBe(null);
    await act(async () => container.querySelector(".pm-trigger").click());
    await act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
    expect(container.querySelector(".pm-menu")).toBe(null);
  });

  test("the globe changes the language", async () => {
    await show(<LanguageMenu />);
    await act(async () => container.querySelector(".pm-icon").click());
    const french = [...container.querySelectorAll('[role="menuitemradio"]')].find(b => b.textContent === "Français");
    await act(async () => french.click());
    expect(container.querySelector(".pm-icon").getAttribute("aria-label")).toBe("Langue de l'interface");
    applyLanguage("en");
  });
});
