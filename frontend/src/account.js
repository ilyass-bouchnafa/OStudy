import { createContext, useContext } from "react";

// The account signed in (GET /auth/me): { email, name, password, google, computer_owner }
export const AccountContext = createContext(null);
export const useAccount = () => useContext(AccountContext);

// The folders of this computer are read by its owner's account only (the first one made)
export const canAddComputerFolders = (account) => !account || account.computer_owner;
