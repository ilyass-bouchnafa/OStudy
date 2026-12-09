import React, { useCallback, useEffect, useState } from "react";
import { ChevronRight, CircleAlert, Cloud, Folder, Loader2, Plus, UserRound, X } from "lucide-react";
import { api } from "../api";
import { t, useT } from "../i18n";

// Google Drive in the sources: the folders of each connected Google account
// (a school one, a personal one…), chosen in a list or from a pasted link, and
// the accounts themselves (connect another one, reconnect, remove).

const PLACES = [
  { id: "root", get label() { return t("My Drive"); } },
  { id: "shared", get label() { return t("Shared with me"); } },
];

export const accountLabel = (account) => account?.email || (account?.main ? t("Main Google account") : t("Google account"));

export function AddDriveFolder({ accounts, onAdded }) {
  const t = useT();
  const usable = accounts.filter(a => a.state === "connected");
  const [account, setAccount] = useState(usable[0]?.id || "main");
  const [trail, setTrail] = useState([PLACES[0]]);       // where we are: a place, then the folders opened
  const [folders, setFolders] = useState(null);
  const [link, setLink] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const here = trail[trail.length - 1];

  const open = useCallback(async (acc, parent) => {
    setFolders(null);
    setError(null);
    try {
      setFolders((await api.getDriveFolders(acc, parent)).folders);
    } catch (err) {
      setFolders([]);
      setError(err.message);
    }
  }, []);

  useEffect(() => { if (usable.length) open(account, here.id); }, [open, account, here.id, usable.length]);

  const add = async (folderOrLink) => {
    setBusy(true);
    setError(null);
    try {
      onAdded(await api.addDriveSource(folderOrLink, null, account));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  if (!usable.length) {
    return (
      <div className="st-card">
        <p className="st-note"><CircleAlert size={13} /> {t("No Google account is connected: connect one below.")}</p>
      </div>
    );
  }

  const isPlace = trail.length === 1;
  return (
    <div className="st-card">
      <div className="st-card-head"><span className="st-card-title"><Cloud size={14} /> {t("A Google Drive folder")}</span></div>
      {usable.length > 1 && (
        <div className="drv-accounts" role="radiogroup" aria-label={t("Google account")}>
          {usable.map(a => (
            <button key={a.id} role="radio" aria-checked={a.id === account}
                    className={`drv-chip${a.id === account ? " drv-chip--on" : ""}`}
                    onClick={() => { setAccount(a.id); setTrail([PLACES[0]]); }}>
              <UserRound size={12} /> {accountLabel(a)}
            </button>
          ))}
        </div>
      )}
      <div className="drv-places" role="tablist" aria-label={t("Where")}>
        {PLACES.map(p => (
          <button key={p.id} role="tab" aria-selected={trail[0].id === p.id}
                  className={`drv-place${trail[0].id === p.id ? " drv-place--on" : ""}`} onClick={() => setTrail([p])}>
            {p.label}
          </button>
        ))}
      </div>
      {!isPlace && (
        <nav className="drv-trail" aria-label={t("Folder")}>
          {trail.map((step, i) => (
            <React.Fragment key={`${step.id}-${i}`}>
              {i > 0 && <ChevronRight size={11} aria-hidden="true" className="flip-rtl" />}
              {i < trail.length - 1
                ? <button onClick={() => setTrail(trail.slice(0, i + 1))}>{step.label}</button>
                : <span>{step.label}</span>}
            </React.Fragment>
          ))}
        </nav>
      )}
      <ul className="src-folders" aria-label={t("Drive folders")}>
        {folders === null && <li className="src-empty"><Loader2 size={12} className="st-spin" /> {t("Loading…")}</li>}
        {folders && folders.length === 0 && !error && <li className="src-empty">{t("No folder here.")}</li>}
        {(folders || []).map(f => (
          <li key={f.id}>
            <button onClick={() => setTrail([...trail, { id: f.id, label: f.name }])}>
              <Folder size={13} aria-hidden="true" /> {f.name}
            </button>
          </li>
        ))}
      </ul>
      <div className="st-row st-row--end">
        <span className="src-count">{isPlace ? t("Open the folder of your courses") : t("Every document inside {name}, sub-folders included", { name: here.label })}</span>
        <button className="st-btn st-btn--primary" onClick={() => add(here.id)} disabled={busy || isPlace}>
          {busy ? <Loader2 size={13} className="st-spin" /> : t("Add this folder")}
        </button>
      </div>
      <form className="drv-link" onSubmit={(e) => { e.preventDefault(); add(link.trim()); }}>
        <input className="st-input" value={link} onChange={(e) => setLink(e.target.value)} spellCheck={false}
               placeholder={t("Or paste a folder link")} aria-label={t("Drive folder address")} />
        <button className="st-btn" type="submit" disabled={busy || !link.trim()}>{t("Add")}</button>
      </form>
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
    </div>
  );
}

function AccountRow({ account, onConnect, onRemoved }) {
  const t = useT();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.removeAccount(account.id);
      onRemoved(t("{name} removed from OStudy.", { name: accountLabel(account) }));
    } catch (err) {
      setError(err.message);
      setBusy(false);
      setConfirm(false);
    }
  };

  const used = account.sources.length;
  return (
    <li className="src-row">
      <UserRound size={15} className="src-icon" aria-hidden="true" />
      <div className="src-text">
        <span className="src-name">{accountLabel(account)}</span>
        <span className="src-where">
          {account.main ? `${t("Main account")} · ` : ""}
          {used ? t("{n} folders: {names}", { n: used, names: account.sources.join(", ") }) : t("No folder yet")}
        </span>
        {account.state !== "connected" && (
          <span className="drv-warn"><CircleAlert size={12} /> {account.message || t("Needs reconnecting.")}</span>
        )}
        {confirm && !busy && <span className="src-confirm">{t("OStudy forgets this account. Your Drive is not touched.")}</span>}
        {error && <span className="st-result st-result--error"><CircleAlert size={12} /> {error}</span>}
      </div>
      <span className="src-actions">
        {account.state !== "connected" && <button className="st-btn" onClick={onConnect}>{t("Reconnect")}</button>}
        {!account.main && (confirm ? (
          <>
            <button className="st-btn st-btn--danger" onClick={remove} disabled={busy}>
              {busy ? <Loader2 size={13} className="st-spin" /> : t("Remove")}
            </button>
            <button className="st-icon" onClick={() => setConfirm(false)} disabled={busy} title={t("Keep it")}><X size={14} /></button>
          </>
        ) : (
          <button className="st-btn" onClick={() => setConfirm(true)} title={t("Remove {name}", { name: accountLabel(account) })}>{t("Remove")}</button>
        ))}
      </span>
    </li>
  );
}

export function GoogleAccounts({ status, onChanged }) {
  const t = useT();
  const [error, setError] = useState(null);

  const connect = async () => {
    setError(null);
    try {
      await api.connectAccount();
      onChanged();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="drv-block">
      <h4 className="drv-title">{t("Google accounts")}</h4>
      <ul className="src-list">
        {status.accounts.map(a => <AccountRow key={a.id} account={a} onConnect={connect} onRemoved={onChanged} />)}
      </ul>
      {status.connecting ? (
        <p className="st-note" role="status">
          <Loader2 size={13} className="st-spin" /> {t("Choose the account on Google's page that opened in your browser.")}
        </p>
      ) : (
        <button className="st-btn" onClick={connect}><Plus size={13} /> {t("Connect another Google account")}</button>
      )}
      {status.connected && !status.connecting && (
        <p className="st-result st-result--ok" role="status">{t("{name} is connected: add its folders above.", { name: status.connected })}</p>
      )}
      {(error || status.error) && !status.connecting && (
        <p className="st-result st-result--error"><CircleAlert size={12} /> {error || status.error}</p>
      )}
      <p className="st-note drv-hint">
        {t("While the app is in testing on Google Cloud, an account can only connect once it is added as a test user there.")}
      </p>
      <style>{`
        .drv-block { margin-top: 14px; }
        .drv-title { font-size: 12px; font-weight: 600; color: var(--text-2); margin-bottom: 6px; }
        .drv-warn { display: flex; align-items: center; gap: 4px; font-size: 12px; color: var(--danger); }
        .drv-hint { margin-top: 8px; color: var(--text-3); }
        .drv-accounts { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
        .drv-chip {
          display: inline-flex; align-items: center; gap: 5px; max-width: 100%;
          border: 1px solid var(--border-hi); border-radius: 999px; padding: 4px 10px;
          background: var(--surface); color: var(--text-2); font: inherit; font-size: 12px; cursor: pointer;
          overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
        }
        .drv-chip--on { border-color: var(--accent); color: var(--accent-2); background: var(--surface-2); }
        .drv-places { display: flex; gap: 4px; border-bottom: 1px solid var(--border); margin-bottom: 6px; }
        .drv-place {
          border: none; background: none; font: inherit; font-size: 12.5px; color: var(--text-2);
          padding: 5px 8px; cursor: pointer; border-bottom: 2px solid transparent; margin-bottom: -1px;
        }
        .drv-place--on { color: var(--accent-2); border-bottom-color: var(--accent); font-weight: 600; }
        .drv-trail { display: flex; flex-wrap: wrap; align-items: center; gap: 2px; font-size: 12px; color: var(--text-2); margin-bottom: 6px; }
        .drv-trail button { border: none; background: none; padding: 0 2px; font: inherit; color: var(--teal-strong); cursor: pointer; }
        .drv-trail span { font-weight: 600; color: var(--text); }
        .drv-link { display: flex; gap: 6px; margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border); }
      `}</style>
    </div>
  );
}
