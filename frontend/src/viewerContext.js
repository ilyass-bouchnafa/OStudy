import { createContext } from "react";

// Opens a cited source in the built-in viewer (provided by App)
export const ViewerContext = createContext(null);

// Formats the backend serves as PDF (Google documents are exported to PDF)
export const PDF_FORMATS = new Set(["pdf", "gdoc", "gslides"]);

// Every indexed format opens in the viewer: PDF ones as pages, the others as text
export const VIEWABLE_FORMATS = new Set([...PDF_FORMATS, "docx", "pptx", "txt", "md"]);
