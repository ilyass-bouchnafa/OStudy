import { createContext, useContext } from "react";

// The account signed in (GET /auth/me): { email, name, password, google, computer_owner, email_verified, photo }
// plus photoVersion, set here when the photo changes so the browser shows the new one
export const AccountContext = createContext(null);
export const useAccount = () => useContext(AccountContext);

// Replaces the account shown everywhere (after a change of name, photo, password…)
export const SetAccountContext = createContext(() => {});
export const useSetAccount = () => useContext(SetAccountContext);

// The folders of this computer are read by its owner's account only (the first one made)
export const canAddComputerFolders = (account) => !account || account.computer_owner;

// "Inès Haddad" → "IH"; without a name, the first letter of the address
export function initialsOf(account) {
  const words = (account?.name || "").trim().split(/\s+/).filter(Boolean);
  if (words.length) return (words[0][0] + (words.length > 1 ? words[words.length - 1][0] : "")).toUpperCase();
  return (account?.email || "?")[0].toUpperCase();
}

export const displayName = (account) => account?.name || account?.email?.split("@")[0] || "";
