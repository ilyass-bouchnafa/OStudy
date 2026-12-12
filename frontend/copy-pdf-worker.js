// The worker of PDF.js, copied as published: the bundler rewrites its classes with `require`
// helpers that do not exist inside a worker, and no PDF would open. Run before start and build.
const fs = require("fs");
const path = require("path");

const from = require.resolve("pdfjs-dist/build/pdf.worker.min.js");
fs.copyFileSync(from, path.join(__dirname, "public", "pdf.worker.min.js"));
