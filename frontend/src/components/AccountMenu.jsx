import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronUp, Globe, KeyRound, LogOut, Palette, Settings, UserRound } from "lucide-react";
import { api } from "../api";
import { displayName, initialsOf } from "../account";
import { LANGUAGES, useI18n } from "../i18n";

// The round picture of the account: its photo, else its initials
export function UserAvatar({ account, size = 28 }) {
  const [broken, setBroken] = useState(false);
  useEffect(() => setBroken(false), [account?.photo, account?.photoVersion]);
  const style = { "--avatar-size": `${size}px` };
  if (account?.photo && !broken) {
    return <img className="user-avatar" style={style} src={api.photoUrl(account.photoVersion)} alt=""
                onError={() => setBroken(true)} />;
  }
  return <span className="user-avatar user-avatar--initials" style={style} aria-hidden="true">{initialsOf(account)}</span>;
}

// A menu that opens above its button and closes on a click elsewhere or Escape
function useMenu() {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const outside = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    const escape = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", outside); document.removeEventListener("keydown", escape); };
  }, [open]);
  return { open, setOpen, ref };
}

// Bottom of the sidebar: the account (photo or initials, name) opens its menu
export function ProfileMenu({ account, onOpenPart, onOpenSettings, onSignOut }) {
  const { t } = useI18n();
  const { open, setOpen, ref } = useMenu();
  const go = (fn) => () => { setOpen(false); fn(); };
  return (
    <div className="pm" ref={ref}>
      <button className="pm-trigger" onClick={() => setOpen(v => !v)} aria-haspopup="menu" aria-expanded={open}
              title={account.email}>
        <UserAvatar account={account} />
        <span className="pm-who">
          <span className="pm-name">{displayName(account)}</span>
          <span className="pm-email" dir="ltr">{account.email}</span>
        </span>
        <ChevronUp size={14} className="pm-chevron" aria-hidden="true" />
      </button>
      {open && (
        <div className="pm-menu" role="menu">
          <button role="menuitem" className="pm-item" onClick={go(() => onOpenPart("profile"))}><UserRound size={14} />{t("Profile")}</button>
          <button role="menuitem" className="pm-item" onClick={go(() => onOpenPart("security"))}><KeyRound size={14} />{t("Security")}</button>
          <button role="menuitem" className="pm-item" onClick={go(() => onOpenPart("appearance"))}><Palette size={14} />{t("Appearance")}</button>
          <button role="menuitem" className="pm-item" onClick={go(onOpenSettings)}><Settings size={14} />{t("Settings")}</button>
          <div className="pm-divider" />
          <button role="menuitem" className="pm-item pm-item--quiet" onClick={go(onSignOut)}>
            <LogOut size={14} className="flip-rtl" />{t("Sign out")}
          </button>
        </div>
      )}
    </div>
  );
}

// A globe: the language of the interface
export function LanguageMenu() {
  const { t, lang, setLang } = useI18n();
  const { open, setOpen, ref } = useMenu();
  return (
    <div className="pm pm--icon" ref={ref}>
      <button className="pm-icon" onClick={() => setOpen(v => !v)} aria-haspopup="menu" aria-expanded={open}
              title={t("Language of the interface")} aria-label={t("Language of the interface")}>
        <Globe size={16} />
      </button>
      {open && (
        <div className="pm-menu pm-menu--end" role="menu">
          {LANGUAGES.map(l => (
            <button key={l.code} role="menuitemradio" aria-checked={lang === l.code} lang={l.code}
                    className={`pm-item${lang === l.code ? " pm-item--on" : ""}`}
                    onClick={() => { setLang(l.code); setOpen(false); }}>
              <span className="pm-item-text">{l.name}</span>
              {lang === l.code && <Check size={14} />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
