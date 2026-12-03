import { createContext } from "react";

// Opens a cited source in the built-in PDF viewer (provided by App)
export const ViewerContext = createContext(null);

// Formats the backend serves as PDF (Google documents are exported to PDF)
export const VIEWABLE_FORMATS = new Set(["pdf", "gdoc", "gslides"]);
