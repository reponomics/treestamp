# Permit untracked project documents while keeping the staged tree explicit

Status: accepted; the SVG staging and reopen decision is superseded by [ADR 0009](0009-targeted-svg-staging.md). Supersedes the manual-image-link-only terminal workflow in [ADR 0004](0004-structured-svg-artifacts.md); its artifact format and other decisions remain in effect.

## Context and Problem Statement

Treestamp maintains project documentation within a Git repository and describes the staged file structure. New Markdown documents and exported SVGs may not yet be tracked, so requiring staging before loading or writing interrupts their creation and can prevent immediately reopening an artifact the editor just saved. Conversely, a filesystem picker exposes ignored environments and build output, and users can mistake unstaged filesystem changes for part of the captured tree.

## Considered Options

- Require every document destination and loaded artifact to be tracked before editing.
- Browse all filesystem entries and leave the staged-tree distinction implicit.
- Support untracked project documents, filter ignored entries from browsing, and explain the staged-tree boundary with notices.

## Decision Outcome

Chosen option: support untracked project documents with filtered browsing and explicit notices, because it preserves the create–edit–reopen workflow without changing what the tree represents or taking control of staging.

Document pickers show tracked files and non-ignored untracked files, with their containing directories. Git-ignored files and directories are omitted, but tracked files remain available even when their paths match ignore patterns. Loading and writing untracked documents remain supported within the repository. Filtering controls discovery, not permission: explicit CLI paths can still identify ignored documents. Terminal document selection uses a picker rooted at the target repository, without a path input, independently of the launch directory. A tracked file deleted from the working filesystem remains part of the staged tree but cannot be selected as an existing document. Missing documents are not silently recreated. Existing repository, submodule, and symlink boundaries remain in force.

For untracked documents inside the selected tree root, the terminal editor explains that saving does not add the document path to the captured tree. It omits this notice for destinations outside that subtree. It also explains when untracked files or unstaged structural changes are absent from the staged tree. Ordinary tracked-file content edits alone do not trigger a structural warning. Notices are informational, do not require confirmation, and do not stage or refresh anything.

SVG creation follows the same lifecycle. The terminal flow selects Adaptive, Light, or Dark, then an existing repository directory and a filename. Save publishes the SVG before asking whether to add an image to an existing Markdown document. The optional insertion flow offers editable alt text and live Picture, Markdown, and HTML image previews; Picture is the default, reflecting the desired GitHub embedding behavior. References are relative to the selected document, and insertion requires an explicit source line. A missing document is never created. Copy uses the selected theme without changing editor state.

A fresh tree adopts a saved SVG as its write target and retains the chosen theme. Exporting from a loaded document preserves its original write target, appearance, and dirty baseline. This depends on session context and successful saving, not on whether a reference is inserted. Cancelling or failing optional insertion retains the saved SVG and reports the completed save. Retrying checks both captured files and writes only the document. This revises the earlier combined Save SVG & insert link workflow: the save is now completed before document selection, and its outcome is independent of the subsequent optional step.

The new SVG is not added to the captured tree or its counts. The session stays open; no automatic staging, forced exit, Reload, or Reopen action is introduced. Users decide what to stage, then exit and load the artifact again to reconcile against the new index.

### Consequences

- Newly created documentation can be written and immediately loaded, including before staging, while ignored build and dependency directories no longer clutter browsing.
- Users retain control of Git staging and receive an explanation when the working filesystem differs structurally from the staged tree.
- A saved artifact can omit its own untracked path. Staging it may make the tree stale; updating or reopening remains an explicit user step.
- Saving an SVG and inserting its reference are two guarded writes, not one atomic transaction. Partial success must remain visible and recoverable.
