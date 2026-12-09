import React from "react";
import ReactDOM from "react-dom/client";
import "./styles/tokens.css";
import "./styles/ostudy-components.css";
import "./styles/app-tokens.css";
import "./styles/states.css";
import "./styles/onboarding.css";
import "./styles/settings.css";
import "./index.css";
import App from "./App";
import { I18nProvider } from "./i18n";

const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(<React.StrictMode><I18nProvider><App /></I18nProvider></React.StrictMode>);
