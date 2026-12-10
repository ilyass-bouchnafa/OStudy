import React, { useEffect, useRef, useState } from "react";
import { ArrowLeft, Eye, EyeOff, Languages, Loader2 } from "lucide-react";
import { api } from "../api";
import { BrandWide } from "./Brand";
import { Notice } from "./States";
import { LANGUAGES, useI18n } from "../i18n";

// Why a sign-in did not go through, from the server's code (backend/accounts_routes.py)
const REASONS = (t) => ({
  wrong_credentials: t("Wrong email or password."),
  email_taken: t("An account already uses this address. Sign in instead."),
  weak_password: t("The password needs at least 8 characters."),
  invalid_email: t("This email address is not valid."),
  too_many_attempts: t("Too many attempts. Wait a few minutes, then try again."),
  google_account: t("This account signs in with Google."),
  google_failed: t("Google sign-in did not finish. Try again."),
  google_cancelled: t("Google sign-in was cancelled."),
});

// Google sends the browser back to #signin=<code> when it did not finish
const googleReturn = () => {
  const match = window.location.hash.match(/^#signin=(\w+)$/);
  if (match) window.history.replaceState(null, "", window.location.pathname + window.location.search);
  return match ? match[1] : null;
};

// The site's "Sign in" and "Get started" open #signin and #signup
const askedMode = () => (window.location.hash === "#signup" ? "up" : "in");

const ZELLIGE = { "--zellige": `url(${process.env.PUBLIC_URL || ""}/patterns/zellige-sombre.svg)` };

function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 2 2 19h20L12 2z" /><path d="M7.5 12h9" />
    </svg>
  );
}

// The sign-in page: Sign in / Create account, Google when the server has its
// client, an email and a password. Nothing here promises what is not set up.
export default function SignIn({ onSignedIn, siteUrl = null }) {
  const { t, lang, setLang } = useI18n();
  const [methods, setMethods] = useState(null);           // GET /auth/methods
  const [mode, setMode] = useState(askedMode);            // in | up
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(() => googleReturn());
  const titleRef = useRef(null);

  useEffect(() => {
    let alive = true;
    api.authMethods()
      .then(m => { if (!alive) return; setMethods(m); if (m.first) setMode("up"); })
      .catch(() => { if (alive) { setMethods({ password: true, google: false, first: false }); setError("offline"); } });
    return () => { alive = false; };
  }, []);

  const signIn = mode === "in";
  const choose = (next) => { setMode(next); setError(null); titleRef.current?.focus(); };

  const submit = async (e) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const body = { email: email.trim(), password };
      const account = signIn ? await api.login(body) : await api.register(body);
      onSignedIn(account);
    } catch (err) {
      setError(err.code || (err.status ? "message:" + err.message : "offline"));
      setBusy(false);
    }
  };

  const reason = !error ? null
    : error === "offline" ? t("OStudy can't reach its server. Try again once it is back.")
    : error.startsWith("message:") ? error.slice(8)
    : REASONS(t)[error] || t("Request failed");

  return (
    <div className="si-page">
      <aside className="si-hero">
        <div className="si-hero-glow" aria-hidden="true" />
        <div className="si-zellige" style={ZELLIGE} aria-hidden="true" />
        {siteUrl && (
          <a className="si-back" href={siteUrl}><ArrowLeft size={15} className="flip-rtl" aria-hidden="true" />{t("Back to the website")}</a>
        )}
        <div className="si-hero-body">
          <BrandWide className="si-logo os-rise" style={{ "--i": 1 }} />
          <p className="si-tagline os-rise" style={{ "--i": 2 }}>{t("Your courses, explained page by page.")}</p>
          <ul className="si-points os-rise" style={{ "--i": 3 }}>
            <li>{t("Answers that cite the file and page")}</li>
            <li>{t("Quizzes and revision sheets from your notes")}</li>
            <li>{t("Your Google Drive folder, kept in sync")}</li>
          </ul>
        </div>
      </aside>

      <main className="si-main">
        <label className="si-lang" title={t("Language of the interface")}>
          <Languages size={14} aria-hidden="true" />
          <select value={lang} onChange={e => setLang(e.target.value)} aria-label={t("Language of the interface")}>
            {LANGUAGES.map(l => <option key={l.code} value={l.code} lang={l.code}>{l.name}</option>)}
          </select>
        </label>

        <div className="si-card os-rise" style={{ "--i": 1 }}>
          <div className="si-tabs" role="tablist" aria-label={t("Account")}>
            <button type="button" role="tab" className="si-tab" aria-selected={signIn} onClick={() => choose("in")}>
              {t("Sign in")}
            </button>
            <button type="button" role="tab" className="si-tab" aria-selected={!signIn} onClick={() => choose("up")}>
              {t("Create account")}
            </button>
          </div>

          <div>
            <h1 className="si-title" ref={titleRef} tabIndex={-1}>
              {signIn ? t("Welcome back") : t("Create your account")}
            </h1>
            <p className="si-sub">
              {signIn ? t("Sign in to continue with your courses.") : t("Connect your first course folder in a few steps.")}
            </p>
          </div>

          {methods?.first && !signIn && (
            <Notice compact>{t("The first account on this computer keeps the courses and conversations already here.")}</Notice>
          )}

          {methods?.google && (
            <>
              <a className="os-btn os-btn--secondary si-google" href={api.googleSignInUrl()}>
                <GoogleMark />{t("Continue with Google")}
              </a>
              <div className="si-or"><span />{t("or with your email")}<span /></div>
            </>
          )}

          <form className="si-form" onSubmit={submit} noValidate>
            <label className="si-label">
              {t("Email")}
              <input className="si-field" type="email" autoComplete="email" inputMode="email" dir="ltr"
                     placeholder={t("you@school.edu")} value={email} onChange={e => setEmail(e.target.value)} required
                     aria-invalid={error === "invalid_email" || error === "email_taken" || undefined} />
            </label>
            <label className="si-label">
              {t("Password")}
              <span className="si-password">
                <input className="si-field" type={shown ? "text" : "password"} dir="ltr"
                       autoComplete={signIn ? "current-password" : "new-password"} minLength={signIn ? undefined : 8}
                       value={password} onChange={e => setPassword(e.target.value)} required
                       aria-invalid={error === "wrong_credentials" || error === "weak_password" || undefined}
                       aria-describedby={signIn ? undefined : "si-password-hint"} />
                <button type="button" className="si-eye" onClick={() => setShown(v => !v)}
                        aria-label={shown ? t("Hide the password") : t("Show the password")} aria-pressed={shown}>
                  {shown ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </span>
              {!signIn && <small id="si-password-hint" className="si-hint">{t("At least 8 characters.")}</small>}
            </label>

            {reason && <Notice tone="danger" compact>{reason}</Notice>}

            <button className="os-btn os-btn--primary si-submit" type="submit" disabled={busy || !methods}>
              {busy && <Loader2 size={16} className="spin" aria-hidden="true" />}
              {signIn ? t("Sign in") : t("Create my account")}
            </button>
          </form>
        </div>
      </main>
    </div>
  );
}
