// Repository and source selection before adopting a new editing session.
import { entryErrorText, generateTreestampId, hintFor, validTreestampId } from "./logic.js";
import { SourceBrowser } from "./source-browser.js";
import { RegionPicker } from "./region-picker.js";

const element = (id) => document.getElementById(id);

// Keep repository context consistent for links, typed names, and restored sessions.
export function renderRepository(container, label) {
  container.title = label;
  const match = /^(?:https?:\/\/github\.com\/)?([^/\s]+)\/([^/\s]+)\/?$/.exec(label);
  if (!match) { container.textContent = label; return; }
  const parts = [match[1], "/", match[2]];
  const classes = ["repository-owner", "repository-separator", "repository-name"];
  container.replaceChildren(...parts.map((text, index) => {
    const span = document.createElement("span");
    span.className = classes[index];
    span.textContent = text;
    return span;
  }));
}

export class EntryFlow {
  constructor({ onCreate, onOpen, onExample, onCancel }) {
    this.onCreate = onCreate;
    this.onOpen = onOpen;
    this.onExample = onExample;
    this.onCancel = onCancel;
    this.url = "";
    this.canReturn = false;
    this.busy = false;
    this.loading = false;
    this.picker = new RegionPicker({
      onOpen: async source => {
        const accepted = await this.onOpen(source);
        if (accepted) this.hide(true);
        return accepted;
      },
      onBack: () => {
        if (this.returnPanel === "browse") { this.showPanel("browse"); this.browser.focus(); }
        else this.welcome(this.url, this.canReturn);
      },
    });
    this.browser = new SourceBrowser(element("source-browser"), {
      onSelect: () => { this.clearError(); this.renderSelection(); },
      onError: (message, code, status) => this.showError(message, hintFor(code, status)),
      onBusy: (busy) => { this.loading = busy; this.renderSelection(); },
    });
    this.bindEvents();
  }

  bindEvents() {
    element("entry-url").addEventListener("input", () => {
      this.renderWelcome();
      this.clearError();
    });
    element("entry-form").addEventListener("submit", (event) => {
      event.preventDefault();
      this.openRoot();
    });
    element("entry-browse").addEventListener("click", () => {
      const repo = element("entry-url").value.trim();
      if (!this.busy && repo) this.browse(repo, { canReturn: this.canReturn });
    });
    element("entry-change-repo").addEventListener("click", () => this.welcome(this.url, this.canReturn));
    element("explore-example").addEventListener("click", () => this.onExample());
    element("entry-return-welcome").addEventListener("click", () => this.onCancel());
    element("source-create").addEventListener("click", () => this.submit("dir"));
    element("source-load").addEventListener("click", () => this.submit("file"));
    element("source-id").addEventListener("input", () => this.clearError());
  }

  showPanel(panel) {
    this.panel = panel;
    element("entry").hidden = false;
    element("workspace").hidden = true;
    element("entry-welcome").hidden = panel !== "welcome";
    element("reload-settings").hidden = panel !== "browse";
    element("region-picker").hidden = panel !== "regions";
    document.body.classList.add("choosing-source");
    element("entry-return-welcome").hidden = !this.canReturn;
  }

  welcome(repo = "", canReturn = false) {
    this.browser.cancel();
    this.canReturn = canReturn;
    this.url = repo;
    this.pendingCreation = null;
    element("entry-url").value = repo;
    this.renderWelcome();
    this.clearError();
    this.showPanel("welcome");
    element("entry-url").focus({ preventScroll: true });
  }

  async browse(repo, { canReturn = false } = {}) {
    this.url = repo;
    this.canReturn = canReturn;
    this.clearError();
    renderRepository(element("load-target"), repo);
    this.browser.reset();
    this.pendingCreation = null;
    element("source-id").value = "";
    element("source-no-id").checked = false;
    element("source-id-options").open = false;
    this.browser.setMode("entry");
    this.browser.select(".");
    this.showPanel("browse");
    this.renderSelection();
    this.browser.focus();
    const loaded = await this.browser.load(repo);
    if (loaded) this.renderSelection();
    return loaded;
  }

  clearError() {
    for (const id of ["entry-error", "reload-error", "region-picker-error"]) element(id).hidden = true;
    element("entry-url").removeAttribute("aria-invalid");
  }

  // The landing line replaces the field's label, so it is kept short; the picker has room for the hint.
  // Only an unusable address marks the field invalid; other failures leave it as typed.
  showError(message, hint = "", code = "") {
    element("entry-error").textContent = entryErrorText(code, message);
    element("reload-error").textContent = [message, hint].filter(Boolean).join(" ");
    for (const id of ["entry-error", "reload-error"]) element(id).hidden = false;
    if (this.panel === "regions") {
      element("region-picker-error").textContent = [message, hint].filter(Boolean).join(" ");
      element("region-picker-error").hidden = false;
    }
    if (code === "invalid_link") element("entry-url").setAttribute("aria-invalid", "true");
  }

  setBusy(busy) {
    this.busy = busy;
    this.browser.setDisabled(busy);
    if (this.panel === "regions") this.picker.setBusy(busy);
    for (const id of ["entry-url", "entry-change-repo", "entry-return-welcome", "explore-example", "source-id"]) element(id).disabled = busy;
    this.renderWelcome();
    this.renderSelection();
  }

  renderWelcome() {
    const disabled = this.busy || !element("entry-url").value.trim();
    for (const id of ["entry-create", "entry-browse"]) element(id).disabled = disabled;
    element("entry-progress").textContent = this.busy ? this.opening || "Opening…" : "";
  }

  // The field's own action creates a fresh tree at the repository root.
  openRoot() {
    const repo = element("entry-url").value.trim();
    if (this.busy || !repo) return;
    this.url = repo;
    return this.openSource("dir", ".");
  }

  renderSelection() {
    const selected = this.browser.selectedEntry();
    const unavailable = this.busy || this.loading;
    element("source-create").disabled = unavailable || selected?.kind !== "dir";
    element("source-load").disabled = unavailable || selected?.kind !== "file";
    element("source-no-id").disabled = unavailable || selected?.kind !== "dir";
    element("source-progress").textContent = this.busy ? "Opening…" : "";
  }

  submit(kind) {
    const selected = this.browser.selectedEntry();
    if (this.busy || this.loading || selected?.kind !== kind) return;
    return this.openSource(kind, selected.path, element("source-id").value);
  }

  async openSource(kind, path, id = "") {
    this.clearError();
    if (id && !validTreestampId(id)) {
      this.showError("Invalid treestamp ID.", "Use letters, digits, dots, underscores, or hyphens.");
      element("source-id").focus();
      return false;
    }
    const choice = kind === "dir" ? this.creationChoice(path, id) : { id };
    if (choice === null) return false;
    this.opening = kind === "dir" ? "Creating treestamp…" : "Loading treestamp…";
    this.setBusy(true);
    let accepted = false;
    try {
      accepted = kind === "dir"
        ? await this.onCreate({ url: this.url, root: path, ...choice })
        : await this.onOpen({ url: this.url, document: path, ...(id ? { id } : {}) });
      if (accepted) { this.pendingCreation = null; this.hide(true); }
    } catch (_) {
      this.showError("Could not open this selection.", "Try again. Your current treestamp is unchanged.");
    } finally {
      this.finishOpening(accepted);
    }
  }

  finishOpening(accepted) {
    this.setBusy(false);
    if (!accepted) {
      if (this.panel === "welcome") element("entry-url").focus({ preventScroll: true });
      else if (this.panel === "browse") this.restoreSelectionFocus();
    }
  }

  creationChoice(path, id) {
    const anonymous = this.panel === "browse" && element("source-no-id").checked;
    if (anonymous && id) { this.showError("Choose either an ID or anonymous creation."); return null; }
    if (anonymous) return { no_id: true };
    if (id) return { id };
    const key = `${this.url}\n${path}`;
    if (this.pendingCreation?.key !== key) this.pendingCreation = { key, id: generateTreestampId() };
    return { id: this.pendingCreation.id };
  }

  selectRegions(source, candidates) {
    this.returnPanel = this.panel === "browse" ? "browse" : "welcome";
    this.url = `${source.owner}/${source.repo}`;
    this.canReturn = !element("workspace").hidden || this.canReturn;
    this.showPanel("regions");
    this.picker.show(source, candidates);
  }

  restoreSelectionFocus() {
    const active = document.activeElement;
    if (active === document.body || active === element("source-create") || active === element("source-load")) this.browser.focus({ reveal: true });
  }

  hide(focusEditor = false) {
    this.browser.cancel();
    element("entry").hidden = true;
    element("workspace").hidden = false;
    document.body.classList.remove("choosing-source");
    if (focusEditor) {
      const row = element("rows").firstElementChild;
      row?.focus({ preventScroll: true });
      row?.scrollIntoView({ block: "nearest" });
    }
  }
}
