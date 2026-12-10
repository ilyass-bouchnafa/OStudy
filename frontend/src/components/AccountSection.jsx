import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Check, CircleAlert, Eye, EyeOff, Loader2, LogOut, Mail, Monitor, Moon, ShieldCheck, Sun, Trash2,
} from "lucide-react";
import { api, SIGNED_OUT_EVENT } from "../api";
import { useAccount, useSetAccount } from "../account";
import { LANGUAGES, formatDate, formatTime, useI18n } from "../i18n";
import { UserAvatar } from "./AccountMenu";
import { Notice } from "./States";

// The account's parts of the settings: Profile, Security, Appearance.

const GOOGLE = "Google";       // a name, the same in every language

// Why the server refused, from its code (backend/accounts_routes.py)
const REASONS = (t) => ({
  wrong_password: t("The current password is not right."),
  weak_password: t("The password needs at least 8 characters."),
  bad_photo: null,                                   // the server's sentence says which rule
  mail_off: t("E-mail sending is not set up on this server yet."),
  mail_failed: null,
  too_many_mails: t("Several e-mails were just sent. Wait a few minutes."),
  already_verified: t("This address is already confirmed."),
  wrong_confirmation: t("Type the address of the account to confirm."),
  computer_owner: t("The account that owns this computer's data cannot be deleted here."),
});
const reasonOf = (t, err) => REASONS(t)[err.code] || err.message;

function Result({ result }) {
  if (!result) return null;
  const Icon = result.ok ? Check : CircleAlert;
  return <p className={`st-result st-result--${result.ok ? "ok" : "error"}`}><Icon size={12} /> {result.text}</p>;
}

// Runs an action of the page: busy while it runs, then its result in a sentence
function useAction() {
  const { t } = useI18n();
  const [busy, setBusy] = useState(null);
  const [result, setResult] = useState({});
  const run = useCallback(async (key, fn, done) => {
    setBusy(key);
    setResult(r => ({ ...r, [key]: null }));
    try {
      const value = await fn();
      setResult(r => ({ ...r, [key]: done ? { ok: true, text: done(value) } : null }));
      return value;
    } catch (err) {
      setResult(r => ({ ...r, [key]: { ok: false, text: reasonOf(t, err) } }));
      return undefined;
    } finally {
      setBusy(null);
    }
  }, [t]);
  return { busy, result, run };
}

// ─── Profile ─────────────────────────────────────────────

export function ProfileSection() {
  const { t, lang } = useI18n();
  const account = useAccount();
  const setAccount = useSetAccount();
  const { busy, result, run } = useAction();
  const [name, setName] = useState(account.name || "");
  const fileRef = useRef(null);

  const changed = (next) => setAccount({ ...next, photoVersion: Date.now() });
  const saveName = (e) => {
    e.preventDefault();
    run("name", async () => changed(await api.updateProfile(name.trim() || null)), () => t("Saved."));
  };
  const pickPhoto = (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) run("photo", async () => changed(await api.uploadPhoto(file)));
  };

  return (
    <>
      <p className="sp-lead">{t("How you appear in OStudy, and the address it writes to.")}</p>
      <div className="st-card ac-photo">
        <UserAvatar account={account} size={72} />
        <div className="ac-photo-body">
          <span className="st-card-title">{t("Photo")}</span>
          <span className="st-note">{t("PNG, JPEG or WebP, up to 2 MB. Without one, your initials are shown.")}</span>
          <div className="st-row">
            <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={pickPhoto} />
            <button className="st-btn" onClick={() => fileRef.current?.click()} disabled={Boolean(busy)}>
              {busy === "photo" ? <Loader2 size={13} className="st-spin" /> : null}{t("Change photo")}
            </button>
            {account.photo && (
              <button className="st-btn st-btn--danger" disabled={Boolean(busy)}
                      onClick={() => run("photo", async () => changed(await api.removePhoto()))}>{t("Remove")}</button>
            )}
          </div>
          <Result result={result.photo} />
        </div>
      </div>

      <form className="st-card" onSubmit={saveName}>
        <label className="st-card-title" htmlFor="ac-name">{t("Name")}</label>
        <div className="st-row ac-field-row">
          <input id="ac-name" className="st-input" maxLength={80} value={name} autoComplete="name"
                 placeholder={account.email.split("@")[0]} onChange={(e) => setName(e.target.value)} />
          <button className="st-btn st-btn--primary" type="submit" disabled={Boolean(busy) || name.trim() === (account.name || "")}>
            {busy === "name" && <Loader2 size={13} className="st-spin" />}{t("Save")}
          </button>
        </div>
        <Result result={result.name} />
      </form>

      <div className="st-card">
        <div className="st-card-head">
          <span className="st-card-title">{t("Email")}</span>
          {account.email_verified
            ? <span className="st-badge st-badge--ok"><ShieldCheck size={12} /> {t("Confirmed")}</span>
            : <span className="st-badge st-badge--warn">{t("Not confirmed")}</span>}
        </div>
        <p className="ac-email" dir="ltr">{account.email}</p>
        {!account.email_verified && (
          <>
            <p className="st-note">{t("Confirm it to be able to choose a new password if you forget yours.")}</p>
            <button className="st-btn" disabled={Boolean(busy)}
                    onClick={() => run("verify", () => api.sendVerification(lang),
                                       () => t("E-mail sent to {email}. Open its link within 24 hours.", { email: account.email }))}>
              {busy === "verify" ? <Loader2 size={13} className="st-spin" /> : <Mail size={13} />} {t("Send a confirmation link")}
            </button>
          </>
        )}
        <Result result={result.verify} />
        <div className="ac-methods">
          <span className="st-note">{t("Signs in with:")}</span>
          {account.password && <span className="st-badge">{t("Password")}</span>}
          {account.google && <span className="st-badge">{GOOGLE}</span>}
        </div>
      </div>
    </>
  );
}

// ─── Security ────────────────────────────────────────────

function PasswordCard() {
  const { t } = useI18n();
  const account = useAccount();
  const setAccount = useSetAccount();
  const { busy, result, run } = useAction();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [shown, setShown] = useState(false);
  const hasPassword = account.password;

  const submit = (e) => {
    e.preventDefault();
    run("password", async () => {
      const changed = await api.changePassword(hasPassword ? current : null, next);
      setAccount({ ...account, ...changed });
      setCurrent("");
      setNext("");
    }, () => t("Password changed. Your other sessions were signed out."));
  };

  return (
    <form className="st-card" onSubmit={submit}>
      <span className="st-card-title">{hasPassword ? t("Change the password") : t("Set a password")}</span>
      {!hasPassword && <p className="st-note">{t("You sign in with Google. A password lets you sign in with your address too.")}</p>}
      {hasPassword && (
        <label className="ac-label">{t("Current password")}
          <input className="st-input st-input--block" type={shown ? "text" : "password"} autoComplete="current-password"
                 dir="ltr" value={current} onChange={(e) => setCurrent(e.target.value)} />
        </label>
      )}
      <label className="ac-label">{t("New password")}
        <span className="ac-password">
          <input className="st-input st-input--block" type={shown ? "text" : "password"} autoComplete="new-password"
                 dir="ltr" minLength={8} value={next} onChange={(e) => setNext(e.target.value)} />
          <button type="button" className="ac-eye" onClick={() => setShown(v => !v)} aria-pressed={shown}
                  aria-label={shown ? t("Hide the password") : t("Show the password")}>
            {shown ? <EyeOff size={15} /> : <Eye size={15} />}
          </button>
        </span>
        <small className="st-note">{t("At least 8 characters.")}</small>
      </label>
      <div className="st-row st-row--end">
        <button className="st-btn st-btn--primary" type="submit" disabled={Boolean(busy) || next.length < 8 || (hasPassword && !current)}>
          {busy === "password" && <Loader2 size={13} className="st-spin" />}{hasPassword ? t("Change the password") : t("Set a password")}
        </button>
      </div>
      <Result result={result.password} />
    </form>
  );
}

function SessionsCard() {
  const { t } = useI18n();
  const { busy, result, run } = useAction();
  const [sessions, setSessions] = useState(null);
  const load = useCallback(() => run("load", async () => setSessions((await api.getSessions()).sessions)), [run]);
  useEffect(() => { load(); }, [load]);
  const others = (sessions || []).filter(s => !s.current).length;

  return (
    <div className="st-card">
      <span className="st-card-title">{t("Signed-in devices")}</span>
      <p className="st-note">{t("Sign out a device you do not recognize, then change your password.")}</p>
      {!sessions && busy === "load" && <p className="st-note"><Loader2 size={13} className="st-spin" /> {t("Loading…")}</p>}
      {sessions && (
        <ul className="ac-sessions">
          {sessions.map(s => (
            <li key={s.id} className="ac-session">
              <Monitor size={15} aria-hidden="true" />
              <span className="ac-session-body">
                <span className="ac-session-device">{s.device}</span>
                <span className="st-note">
                  {s.current ? t("This device")
                    : t("Last used {date}, {time}", { date: formatDate(s.last_used * 1000), time: formatTime(s.last_used * 1000) })}
                </span>
              </span>
              {!s.current && (
                <button className="st-btn" disabled={Boolean(busy)}
                        onClick={() => run("end", async () => { await api.endSession(s.id); await load(); })}>
                  {t("Sign out")}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {others > 0 && (
        <div className="st-row st-row--end">
          <button className="st-btn" disabled={Boolean(busy)}
                  onClick={() => run("others", async () => { const r = await api.endOtherSessions(); await load(); return r; },
                                     (r) => t("{n} sessions signed out.", { n: r.ended }))}>
            <LogOut size={13} className="flip-rtl" /> {t("Sign out of all other devices")}
          </button>
        </div>
      )}
      <Result result={result.load || result.end || result.others} />
    </div>
  );
}

function DeleteCard() {
  const { t } = useI18n();
  const account = useAccount();
  const { busy, result, run } = useAction();
  const [confirmation, setConfirmation] = useState("");

  if (account.computer_owner) {
    return (
      <div className="st-card ac-danger">
        <span className="st-card-title">{t("Delete the account")}</span>
        <Notice compact>
          {t("This account owns the courses and conversations that were on this computer before accounts: it cannot be deleted from the app.")}
        </Notice>
      </div>
    );
  }
  const submit = (e) => {
    e.preventDefault();
    run("delete", async () => {
      await api.deleteAccount(confirmation);
      window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
    });
  };
  return (
    <form className="st-card ac-danger" onSubmit={submit}>
      <span className="st-card-title">{t("Delete the account")}</span>
      <p className="st-note">
        {t("Your documents, conversations, notes and settings are deleted with it. This cannot be undone.")}
      </p>
      <label className="ac-label">
        {account.password ? t("Your password, to confirm") : t("Your address, to confirm")}
        <input className="st-input st-input--block" dir="ltr" value={confirmation}
               type={account.password ? "password" : "email"} autoComplete={account.password ? "current-password" : "off"}
               placeholder={account.password ? "" : account.email} onChange={(e) => setConfirmation(e.target.value)} />
      </label>
      <div className="st-row st-row--end">
        <button className="st-btn st-btn--danger-solid" type="submit" disabled={Boolean(busy) || !confirmation}>
          {busy === "delete" ? <Loader2 size={13} className="st-spin" /> : <Trash2 size={13} />} {t("Delete my account")}
        </button>
      </div>
      <Result result={result.delete} />
    </form>
  );
}

export function SecuritySection() {
  const { t } = useI18n();
  return (
    <>
      <p className="sp-lead">{t("Your password, the devices signed in to your account, and its deletion.")}</p>
      <PasswordCard />
      <SessionsCard />
      <DeleteCard />
    </>
  );
}

// ─── Appearance ──────────────────────────────────────────

export function AppearanceSection({ theme }) {
  const { t, lang, setLang } = useI18n();
  const choices = [
    ["system", Monitor, t("Like the system")],
    ["light", Sun, t("Light")],
    ["dark", Moon, t("Dark")],
  ];
  return (
    <>
      <p className="sp-lead">{t("How OStudy looks on this device.")}</p>
      <div className="st-card">
        <span className="st-card-title" id="ac-theme">{t("Theme")}</span>
        <div className="ac-themes" role="radiogroup" aria-labelledby="ac-theme">
          {choices.map(([value, Icon, label]) => (
            <button key={value} role="radio" aria-checked={theme.choice === value}
                    className={`ac-theme ac-theme--${value}${theme.choice === value ? " ac-theme--on" : ""}`}
                    onClick={() => theme.choose(value)}>
              <Icon size={20} aria-hidden="true" />
              <span className="ac-theme-label">{label}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="st-card">
        <label className="st-card-title" htmlFor="ac-lang">{t("Language of the interface")}</label>
        <select id="ac-lang" className="st-input st-input--block" value={lang} onChange={(e) => setLang(e.target.value)}>
          {LANGUAGES.map(l => <option key={l.code} value={l.code} lang={l.code}>{l.name}</option>)}
        </select>
      </div>
    </>
  );
}
