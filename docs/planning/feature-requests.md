# Four feature requests

Local implementation and decision note for issues [#54](https://github.com/reponomics/treestamp/issues/54), [#71](https://github.com/reponomics/treestamp/issues/71), [#70](https://github.com/reponomics/treestamp/issues/70), and [#83](https://github.com/reponomics/treestamp/issues/83).

## Order

Implement annotation alignment, the additional text style, SVG icons, then multiple treestamps per document. There are no hard dependencies. Two independent reviewers proposed different orders: one preferred region identity first to establish selection invariants; the other preferred presentation features first to contain integration risk. Presentation first lets alignment and icons share width semantics, then tests region isolation against all completed settings. Alignment comes before the new style while its irregular example is clarified.

## #54: aligned annotations

Plan: add a strictly validated `align_annotations` boolean to presentation settings, defaulting to false in documents and older session states. Persist true in the existing TOML config rather than guessing from whitespace. Align annotation delimiters after the widest visible row head, including indentation, names, symlink targets, and collapsed counts. Use character display width for non-ASCII names; preserve the existing two-space delimiter. Parse generated padding without consuming escaped filename whitespace or annotation content, and validate round trips for reserved names and targets.

Expose the setting in both editors using existing controls. Rendering, dirty detection, reset, maintenance, Markdown exports, and embedded SVG payloads must retain it. SVG annotations should share a column when enabled. Keep unannotated rows free of trailing padding. Test semantic round trips and changed behavior at the codec, document, session, editor, CLI maintenance, hosted-state, and SVG boundaries. Run affected checks, review the UI with the prescribed screenshot sweep, clean artifacts, then commit.

Scope: this setting governs generated text and SVG, including output previews. Interactive editing rows retain their existing layout. Text measures combining marks as zero columns and East Asian wide/fullwidth characters as two; ambiguous-width characters use one column, so terminal font/locale choices may vary. SVG retains its separate conservative sizing policy.

Review: both reviewers approved. Their constraints are to remove only ASCII-space padding beside an actual delimiter, consume registered names before suffix parsing, preserve legacy parsing when alignment is disabled, keep terminal width separate from conservative SVG sizing, and exclude the attribution footer from the shared annotation column.

Implementation complete. Independent source and maintainability reviews approved; SVG alignment was extracted into a focused helper. Staged-file generated tests exposed an empty-symlink-target ambiguity after the initial suites passed; the reviewed correction passed 496 focused cases, the extended document properties, and all serialized staged-file hooks with 95% coverage gates. Final coverage: core Python 98.06%, hosted Python 99.56%. JavaScript: 36 tests, 100% logic coverage. Browser: 304 tests passed. Formatting, lint, strict types, documentation links, and managed README checks passed.

Decision: reuse exact-path registrations for names ending in ` ->` only when alignment is enabled. Padding otherwise makes such a literal filename indistinguishable from an empty-target symlink. After consuming registered names, annotation parsing preserves the empty target's structural arrow separator. A new empty-target escape syntax was rejected because existing registration machinery resolves the collision without changing target notation or disabled output bytes. The independent reviewer approved this refinement.

Visual review inspected all four contact sheets and changed settings at full size. Focused aligned-output views were inspected at all four sizes after fixing the capture helper; phone annotations below the fold and stale-note placement states were not visually reviewed. No introduced visual defect was found. The screenshot gallery and focused images were removed with the prescribed cleanup.

## #71: additional text style

Plan: add `ascii-plus` as a distinct text style, retaining existing ASCII bytes. Use `+-- ` for both final and nonfinal children, four-column indentation, and `|   ` continuation units where a parent has following siblings. Keep the standard root row, fencing, counts, escaping, registrations, and notes. The irregular sample indentation is treated as a paste artifact; clarification was requested and this canonical interpretation is the working assumption.

Share connector definitions between parsing and rendering so the new style cannot drift. Detect it from the first child connector; root-only text remains observationally Unicode, while SVG's explicit text preference retains the chosen style. Extend both editors' style controls, browser state validation, generated round-trip strategies, and equivalence tests. Test nested final/nonfinal branches, reserved filenames, aligned annotations, document/SVG exchange, and maintenance. Existing CLI operations preserve the selected document style without adding unrelated creation flags.

Review: both reviewers approved. Include continuation geometry for both sibling positions, mixed-style rejection, and names beginning with connector characters. Correct the existing web label that calls legacy ASCII `+--` while adding the distinct choice. Implementation begins after #54's checks and commit.

## #70: SVG icons

Plan pending. Initial design decision: icons are SVG appearance, separate from textual tree settings. Prefer static local vector geometry and a default-off option; preserve old artifacts when the metadata field is absent.

## #83: multiple treestamps

Plan pending. Preserve whole-file conflict checks and bytes outside the selected region. Region selection must fail clearly on ambiguity, missing IDs, duplicate IDs, and malformed marker structure.
