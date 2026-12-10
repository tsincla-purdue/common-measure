"use strict";

for (const element of document.querySelectorAll("[data-math]")) {
  if (!window.katex) break;
  window.katex.render(element.textContent, element, {
    displayMode: element.dataset.math === "display",
    ...window.commonMeasureMathOptions,
    throwOnError: false,
  });
  if (element.classList.contains("display-math") && element.scrollWidth > element.clientWidth) {
    element.tabIndex = 0;
    element.setAttribute("role", "region");
    element.setAttribute("aria-label", "Scrollable equation");
  }
}

function focusPassage() {
  const anchor = window.location.hash.slice(1);
  const passage = document.getElementById(anchor);
  if (passage?.matches(".passage, main")) passage.focus({preventScroll: true});
}
window.addEventListener("hashchange", focusPassage);
focusPassage();

for (const link of document.querySelectorAll("[data-copy]")) {
  if (!navigator.clipboard) break;
  link.addEventListener("click", async event => {
    event.preventDefault();
    try {
      await navigator.clipboard.writeText(link.href);
      const label = link.textContent;
      link.textContent = "Link copied";
      setTimeout(() => { link.textContent = label; }, 1500);
    } catch {
      window.location.hash = link.hash;
    }
  });
}

const folderToggle = document.querySelector("[data-folder-toggle]");
const fileInput = document.querySelector("[data-files]");
const relativePaths = document.querySelector("[data-paths]");
if (folderToggle && fileInput && relativePaths && "webkitdirectory" in fileInput) {
  folderToggle.hidden = false;
  folderToggle.addEventListener("click", () => {
    const folderMode = !fileInput.webkitdirectory;
    fileInput.value = "";
    relativePaths.value = "";
    fileInput.webkitdirectory = folderMode;
    folderToggle.textContent = folderMode ? "Switch to individual files" : "Switch to folder selection";
    fileInput.focus();
  });
  fileInput.addEventListener("change", () => {
    relativePaths.value = Array.from(fileInput.files, file =>
      file.webkitRelativePath || file.name).join("\n");
  });
}



const contextPanel = document.querySelector("#passage-context");
if (contextPanel?.showModal) {
  const desktop = window.matchMedia("(min-width: 53rem)");
  const content = contextPanel.querySelector("[data-context-content]");
  let origin;
  let pending;
  async function openContext(url) {
    pending?.abort();
    const request = new AbortController();
    pending = request;
    try {
      const response = await fetch(url, {signal: request.signal});
      if (!response.ok) throw new Error("Passage context unavailable");
      const documentSource = new DOMParser().parseFromString(await response.text(), "text/html");
      const main = documentSource.querySelector("main");
      const heading = main.querySelector("h1");
      heading.id = "context-title";
      heading.tabIndex = -1;
      content.replaceChildren(...main.childNodes);
      if (!contextPanel.open) contextPanel.showModal();
      contextPanel.scrollTop = 0;
      heading.focus();
    } catch (error) {
      if (error.name !== "AbortError") window.location.assign(url);
    }
  }
  document.addEventListener("click", event => {
    const link = event.target.closest("[data-context], [data-context-next]");
    if (!link || !desktop.matches || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (link.matches("[data-context]")) origin = link.closest(".passage");
    openContext(link.href);
  });
  contextPanel.querySelector("[data-context-close]").addEventListener("click", () => contextPanel.close());
  contextPanel.addEventListener("close", () => {
    pending?.abort();
    if (origin) {
      history.replaceState(null, "", "#" + origin.id);
      origin.focus({preventScroll: true});
    }
  });
  desktop.addEventListener("change", event => {
    if (!event.matches && contextPanel.open) contextPanel.close();
  });
}

const depositKind = document.querySelector("[data-deposit-kind]");
const formalizationSection = document.querySelector('[data-deposit-section="formalization"]');
depositKind?.addEventListener("change", () => {
  if (depositKind.value === "lean") formalizationSection.open = true;
});


const passageSummary = document.querySelector("[data-passage-summary]");
const passageSelection = document.querySelector(".deposit-passage select");
passageSelection?.addEventListener("change", () => {
  passageSummary.textContent = [...passageSelection.selectedOptions].map(option => option.text).join(", ")
    || "Choose a passage";
});
