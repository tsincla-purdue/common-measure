"use strict";

const fs = require("node:fs");
const katex = require("../node_modules/katex");
const options = require("./static/pilot/math-options.js");
const expressions = JSON.parse(fs.readFileSync(0, "utf8"));

for (const [index, [expression, displayMode]] of expressions.entries()) {
  try {
    katex.renderToString(expression, {...options, displayMode, throwOnError: true});
  } catch (error) {
    if (!(error instanceof katex.ParseError)) throw error;
    process.stdout.write(JSON.stringify({index, reason: error.message.slice(0, 240)}));
    return;
  }
}
process.stdout.write("null");
