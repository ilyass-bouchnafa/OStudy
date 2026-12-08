// Saves a file the browser made (a CSV for Anki, a Markdown or Word export)
export function downloadBlob(name, blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export const downloadText = (name, text, type = "text/plain") =>
  downloadBlob(name, new Blob([text], { type: `${type};charset=utf-8` }));

// "Revision sheet · Oracle/PLSQL" -> "Revision sheet Oracle PLSQL"
export const fileNameOf = (title) =>
  (title || "").replace(/[^\p{L}\p{N}_-]+/gu, " ").trim().slice(0, 80).trim() || "DriveRAG";
