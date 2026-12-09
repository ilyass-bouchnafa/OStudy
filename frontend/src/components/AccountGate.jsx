import React, { useCallback, useEffect, useState } from "react";
import App from "../App";
import SignIn from "./SignIn";
import { api, SIGNED_OUT_EVENT } from "../api";
import { AccountContext } from "../account";

// The app once signed in, else the sign-in page. A session that ends (signed out,
// expired) brings the sign-in page back; another account starts a fresh app.
export default function AccountGate() {
  const [account, setAccount] = useState(undefined);     // undefined: asking the server; null: signed out

  useEffect(() => {
    let alive = true;
    api.me().then(a => alive && setAccount(a)).catch(() => alive && setAccount(null));
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    const ended = () => setAccount(null);
    window.addEventListener(SIGNED_OUT_EVENT, ended);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, ended);
  }, []);

  const signOut = useCallback(async () => {
    try { await api.logout(); } catch { /* the cookie is gone with the session anyway */ }
    setAccount(null);
  }, []);

  if (account === undefined) return null;
  if (!account) return <SignIn onSignedIn={setAccount} />;
  return (
    <AccountContext.Provider value={account}>
      <App key={account.email} account={account} onSignOut={signOut} />
    </AccountContext.Provider>
  );
}
