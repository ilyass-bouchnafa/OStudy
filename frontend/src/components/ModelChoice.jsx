import React, { useEffect, useState } from "react";
import { Cpu, Loader2, Route } from "lucide-react";
import { api } from "../api";
import { useT } from "../i18n";
import { readyModels } from "./SettingsParts";

// The model of a conversation, chosen in the "+" menu: Automatic (the order of
// the settings) or one model at one provider, tried first for every answer of
// this conversation. Kept in this browser, per conversation.

const KEY = "ostudy-conversation-models";
const MAX_KEPT = 200;

const readAll = () => {
  try {
    const all = JSON.parse(window.localStorage.getItem(KEY));
    return all && typeof all === "object" ? all : {};
  } catch {
    return {};
  }
};

// { ref: "provider:model", name, provider } or null (Automatic)
export const chosenModel = (threadId) => readAll()[threadId] || null;

export function chooseModel(threadId, choice) {
  const all = readAll();
  delete all[threadId];
  if (choice) all[threadId] = choice;
  const ids = Object.keys(all);
  ids.slice(0, Math.max(0, ids.length - MAX_KEPT)).forEach(id => delete all[id]);
  try {
    window.localStorage.setItem(KEY, JSON.stringify(all));
  } catch {
    // private browsing: the choice lasts until the page is closed
  }
}

export function ModelMenuItems({ current, onChoose }) {
  const t = useT();
  const [options, setOptions] = useState(null);
  const [labels, setLabels] = useState({});

  useEffect(() => {
    let alive = true;
    api.getSettings()
      .then(settings => {
        if (!alive) return;
        setLabels(Object.fromEntries(settings.providers.map(p => [p.name, p.label])));
        setOptions(readyModels(settings));
      })
      .catch(() => alive && setOptions([]));
    return () => { alive = false; };
  }, []);

  return (
    <>
      <div className="menu-section-label">{t("Model")}<small className="menu-section-hint">{t("For this conversation")}</small></div>
      <button className={`menu-item ${!current ? "menu-item--active" : ""}`} onClick={() => onChoose(null)}>
        <Route size={14} />
        <span className="menu-text">{t("Automatic")}<small>{t("Your order of models, from the settings")}</small></span>
        {!current && <span className="menu-check">✓</span>}
      </button>
      {!options && <div className="menu-item menu-item--quiet"><Loader2 size={14} className="st-spin" />{t("Loading…")}</div>}
      {options?.map(m => (
        <button key={m.ref} className={`menu-item ${current?.ref === m.ref ? "menu-item--active" : ""}`}
                onClick={() => onChoose({ ref: m.ref, name: m.name, provider: labels[m.provider] || m.provider })}>
          <Cpu size={14} />
          <span className="menu-text">{m.name}<small>{labels[m.provider] || m.provider}</small></span>
          {current?.ref === m.ref && <span className="menu-check">✓</span>}
        </button>
      ))}
    </>
  );
}
