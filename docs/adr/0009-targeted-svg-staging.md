# Stage a new SVG and reconcile its path within the export flow

Status: accepted. Supersedes the SVG staging and reopen decision in [ADR 0008](0008-untracked-documents-and-fixed-index-sessions.md); its document visibility and loading decisions remain in effect.

## Context and Problem Statement

Saving a new SVG creates a path absent from the captured Git index. Requiring the user to leave the editor, stage that file, and reopen the artifact makes a normal documentation workflow unnecessarily awkward. A general refresh command would introduce unrelated index changes while the user is editing, so the solution should handle only the artifact created by this export.

## Considered Options

- Keep export separate from Git and require external staging followed by reopening.
- Add a general index reload and reconciliation command.
- Offer explicit staging of a newly created SVG, with an optional draft update limited to that path.

## Decision Outcome

Chosen option: offer explicit staging of a newly created SVG, with an optional draft update limited to that path, because this completes the export workflow in the editor while preserving control over both staging and the rendered tree.

The flow chooses a theme, then Copy SVG or Save SVG, then the save destination. A successful new, untracked save offers staging and explains that staging does not create a commit. Replacing an existing SVG leaves its staging state unchanged. If adding the new path would change the rendering, including collapsed-directory counts, the user chooses whether to update the draft and regenerate the saved SVG before staging, or stage it as saved. Existing edits and visibility rules are preserved; unrelated index changes are never loaded.

Updating is tentative until guarded SVG replacement succeeds. Failure preserves the original draft and first saved SVG without staging. Staging failure retains the saved SVG and any completed draft update. External changes stop replacement or staging, and failures offer retry or continuation without staging. Optional image insertion follows these decisions and only targets an existing document; it never stages that document. Skipping later steps does not undo completed work. The editor remains open throughout.

### Consequences

- Users can save, stage, and reflect a new SVG in the tree without restarting the session.
- The captured tree gains one explicit exception to its otherwise fixed lifecycle, without becoming a general refresh feature.
- Saving, regeneration, staging, and insertion can succeed independently, so each completed outcome and failure must remain clear.
