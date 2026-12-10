"use strict";

const mathOptions = Object.freeze({
  output: "htmlAndMathml",
  trust: false,
  strict: "error",
  maxExpand: 250,
  maxSize: 12,
});

if (typeof module === "object") {
  module.exports = mathOptions;
} else {
  window.commonMeasureMathOptions = mathOptions;
}
