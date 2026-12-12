// Choose an already captured region; preview content is never inserted as markup.
import { displayPath } from "./logic.js";

const element = id => document.getElementById(id);

export class RegionPicker {
  constructor({ onOpen, onBack }) {
    this.onOpen = onOpen;
    this.onBack = onBack;
    element("region-picker-back").addEventListener("click", () => {
      if (element("region-picker").dataset.step === "preview" && matchMedia("(max-width: 47.999rem)").matches) {
        element("region-picker").dataset.step = "list";
        this.selectedButton()?.focus();
      } else this.onBack();
    });
    element("region-preview-action").addEventListener("click", () => {
      element("region-picker").dataset.step = "preview";
      (element("region-open").disabled ? element("region-preview-heading") : element("region-open")).focus();
    });
    element("region-open").addEventListener("click", async () => {
      const candidate = this.candidates.find(item => item.index === this.selected);
      if (!candidate || candidate.error || this.busy) return;
      this.setBusy(true);
      try { await this.onOpen({ ...this.source, region: candidate.index }); }
      finally { this.setBusy(false); }
    });
  }

  show(source, candidates) {
    this.source = source;
    this.candidates = candidates;
    this.selected = null;
    element("region-picker").dataset.step = "list";
    element("region-picker-document").textContent = `${source.owner}/${source.repo} · ${displayPath(source.document)}`;
    const idCounts = new Map();
    for (const candidate of candidates) {
      if (candidate.identity_known && candidate.id !== null) idCounts.set(candidate.id, (idCounts.get(candidate.id) || 0) + 1);
    }
    element("region-candidates").replaceChildren(...candidates.map(candidate => {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.region = candidate.index;
      button.setAttribute("aria-pressed", "false");
      const title = document.createElement("strong");
      title.textContent = candidate.identity_known ? candidate.id ?? "Unnamed treestamp" : "Unreadable ID";
      title.title = title.textContent;
      const context = document.createElement("span");
      context.textContent = `Region ${candidate.index} · ${candidate.root === null ? "Root unavailable" : displayPath(candidate.root)} · Lines ${candidate.start_line}–${candidate.end_line}`;
      button.append(title, context);
      if (candidate.id !== null && candidate.identity_known && idCounts.get(candidate.id) > 1) {
        const warning = document.createElement("span");
        warning.textContent = "Duplicate ID — choose the intended region";
        button.append(warning);
      }
      if (candidate.error) {
        const error = document.createElement("span");
        error.className = "region-candidate-error";
        error.textContent = candidate.error;
        button.append(error);
      }
      button.addEventListener("click", () => this.select(candidate));
      return button;
    }));
    element("region-preview-heading").textContent = "Stored tree";
    element("region-preview").textContent = "Select a treestamp to inspect its stored tree.";
    this.setBusy(false);
    element("region-candidates").firstElementChild?.focus({ preventScroll: true });
  }

  selectedButton() {
    return element("region-candidates").querySelector(`[data-region="${this.selected}"]`);
  }

  select(candidate) {
    this.selected = candidate.index;
    for (const button of element("region-candidates").children) button.setAttribute("aria-pressed", String(Number(button.dataset.region) === this.selected));
    element("region-preview").textContent = candidate.preview || candidate.error || (candidate.preview_truncated ? "Stored preview unavailable: the catalog preview limit was reached." : "No stored tree is available.");
    element("region-preview-heading").textContent = `Stored tree · Region ${candidate.index}`;
    this.setBusy(false);
  }

  setBusy(busy) {
    this.busy = busy;
    const candidate = this.candidates?.find(item => item.index === this.selected);
    element("region-open").disabled = busy || !candidate || Boolean(candidate.error);
    element("region-preview-action").disabled = busy || !candidate;
    element("region-picker-back").disabled = busy;
    for (const button of element("region-candidates").children) button.disabled = busy;
  }
}
