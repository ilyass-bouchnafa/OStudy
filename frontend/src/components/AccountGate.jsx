import React, { useCallback, useEffect, useState } from "react";
import App from "../App";
import SignIn from "./SignIn";
import { api, SIGNED_OUT_EVENT } from "../api";
import { AccountContext, SetAccountContext } from "../account";

// The public site, served by the app as its home page (built by scripts/build_site.py)
export const SITE_URL = `${process.env.PUBLIC_URL || ""}/site/index.html`;

// Is the home page there? A missing file is answered with the app itself, so its marker is checked.
export async function siteAvailable() {
  try {
    const res = await fetch(SITE_URL, { cache: "no-store" });
    return res.ok && (await res.text()).includes('name="ostudy-site"');
  } catch {
    return false;
  }
}

// The site's buttons open #signin or #signup: straight to the sign-in page
const asksToSignIn = () => /^#sign(in|up)\b/.test(window.location.hash);
// The links of e-mails: #verify=TOKEN to confirm the address, #reset=TOKEN to choose a new password
const linkOf = (kind) => {
  const match = window.location.hash.match(new RegExp(`^#${kind}=([\\w-]+)$`));
  return match ? match[1] : null;
};
const clearHash = () => window.history.replaceState(null, "", window.location.pathname + window.location.search);
const leaveFor = (url) => window.location.replace(url);

// Signed out, the visitor lands on the home page of the site; signed in, in the app.
// A session that ends (expired, signed out elsewhere) brings the sign-in page back;
// signing out goes back to the home page. Another account starts a fresh app.
export default function AccountGate({ checkSite = siteAvailable, navigate = leaveFor }) {
  const [account, setAccount] = useState(undefined);     // undefined: asking the server; null: signed out
  const [site, setSite] = useState(undefined);           // is the home page there
  const [signInPage, setSignInPage] = useState(() => asksToSignIn() || Boolean(linkOf("reset")) || Boolean(linkOf("verify")));
  const [resetToken, setResetToken] = useState(() => linkOf("reset"));
  const [notice, setNotice] = useState(null);           // a sentence for the sign-in page (address confirmed…)

  const changeAccount = useCallback((a) => setAccount(a ? { ...a, photoVersion: a.photoVersion || Date.now() } : a), []);

  useEffect(() => {
    let alive = true;
    const verify = linkOf("verify");
    const start = verify
      ? api.verifyEmail(verify)
          .then(() => "verified", (err) => (err.code === "bad_link" ? "bad_link" : null))
          .finally(clearHash)
      : Promise.resolve(null);
    start.then(outcome => {
      if (!alive) return;
      setNotice(outcome);
      if (outcome === "verified") window.history.replaceState(null, "", "#settings/profile");
      api.me().then(a => alive && changeAccount(a)).catch(() => alive && setAccount(null));
    });
    checkSite().then(ok => alive && setSite(ok));
    return () => { alive = false; };
  }, [checkSite, changeAccount]);

  useEffect(() => {
    const ended = () => { setSignInPage(true); setAccount(null); };
    window.addEventListener(SIGNED_OUT_EVENT, ended);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, ended);
  }, []);

  const toHome = account === null && !signInPage && site === true;
  useEffect(() => { if (toHome) navigate(SITE_URL); }, [toHome, navigate]);

  const signOut = useCallback(async () => {
    try { await api.logout(); } catch { /* the cookie is gone with the session anyway */ }
    setSignInPage(false);
    setAccount(null);
  }, []);

  const signedIn = useCallback((a) => {
    if (asksToSignIn() || linkOf("reset")) clearHash();
    setResetToken(null);
    setNotice(null);
    changeAccount(a);
  }, [changeAccount]);

  if (account === undefined || (account === null && site === undefined) || toHome) return null;
  if (!account || resetToken) {
    return <SignIn onSignedIn={signedIn} siteUrl={site ? SITE_URL : null} resetToken={resetToken} notice={notice}
                   onResetDone={() => { clearHash(); setResetToken(null); }} />;
  }
  return (
    <SetAccountContext.Provider value={changeAccount}>
      <AccountContext.Provider value={account}>
        <App key={account.email} account={account} onSignOut={signOut} />
      </AccountContext.Provider>
    </SetAccountContext.Provider>
  );
}
