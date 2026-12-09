import React from "react";
import { t } from "../i18n";

const BRAND = `${process.env.PUBLIC_URL || ""}/brand`;

// The logo, one block (its icon is the "O" of OStudy: never write OStudy next to
// it). On hover or keyboard focus it gives way to the wide logo, أستاذي over
// OStudy. White versions on a dark page.
export function BrandLink({ start = false, onClick, className = "", style }) {
  const go = (e) => {
    e.preventDefault();
    onClick?.();
  };
  return (
    <a className={`os-brand${start ? " os-brand--start" : ""} ${className}`} href="/" onClick={go} style={style}
       aria-label={t("OStudy: new conversation")}>
      <img className="os-brand-compact only-light" src={`${BRAND}/ostudy-logo.svg`} alt="OStudy" />
      <img className="os-brand-compact only-dark" src={`${BRAND}/ostudy-logo-blanc.svg`} alt="OStudy" />
      <img className="os-brand-large only-light" src={`${BRAND}/ostudy-logo-large.svg`} alt="" aria-hidden="true" />
      <img className="os-brand-large only-dark" src={`${BRAND}/ostudy-logo-large-blanc.svg`} alt="" aria-hidden="true" />
    </a>
  );
}

// The tutor: the logo's icon alone, in a square
export function TutorAvatar({ className = "" }) {
  return (
    <span className={`os-avatar ${className}`} aria-hidden="true">
      <img className="only-light" src={`${BRAND}/ostudy-icone.svg`} alt="" />
      <img className="only-dark" src={`${BRAND}/ostudy-icone-blanc.svg`} alt="" />
    </span>
  );
}

// The wide logo, أستاذي over OStudy, light version: on the dark panel of the sign-in page
export function BrandWide({ className = "", style }) {
  return <img className={className} style={style} src={`${BRAND}/ostudy-logo-large-blanc.svg`} alt="OStudy" />;
}
