import React from "react";
import ReactDOM from "react-dom/client";
import "./styles/tokens.css";
import "./styles/ostudy-components.css";
import "./styles/app-tokens.css";
import "./styles/states.css";
import "./styles/onboarding.css";
import "./styles/settings.css";
import "./styles/account.css";
import "./styles/usage.css";
import "./styles/learner.css";
import "./styles/signin.css";
import "./index.css";
import AccountGate from "./components/AccountGate";
import { I18nProvider } from "./i18n";

const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(<React.StrictMode><I18nProvider><AccountGate /></I18nProvider></React.StrictMode>);
