# docs/ — the contracts' one source: design intent and conventions

> This file (AGENTS.md / CLAUDE.md) must not exceed 100 lines.

- conduct-state.md — where the state-and-advancing design comes from: who writes it down, how
  claiming and the status divide, the two ways in, the stopping criteria, the record directory's name
  and bytes and the move out of its old spelling, the settings chain and the
  plugin mechanism and its maintenance channel (read before changing conduct's behaviour or writing
  sw-conduct)
- conduct-dsh-dispatch.md — dispatch and authentication: measured calibration, the self-signed
  cookie, failure modes and troubleshooting (read when a dispatch fails)
- conduct-node-tags.md — explicit subgraph coloring: how a line owns work (`nodes`), the
  exclusivity gate, `unassigned`, the line's kind (read before opening a second line or
  moving work between lines)
- vocabulary.md — the word list's one source: node / cycle / the note each on its own axis,
  derived tags never land on disk, and a Chinese-English table at the end (read before touching
  state words, aligning UI wording, or translating a skill)
- tool-modules.md — the shape of tools/' modules: the one loader that loads by path, who decides
  how many copies of a file one process holds, where shared pieces go (read before touching
  cross-file references or adding a shared piece)
- upstream-alignment.md — which layer the sibling TypeScript checkout shares with this one (the
  record shape, the word face, the text an agent reads — and the host layer that is each side's
  own), and how to check an alignment on the spot (read before changing a record's cells, a
  command's face, or a criterion a skill states)

A plugin's own design — what its metric measures, the debt it watches, the skill that settles it —
lives with that plugin, in `plugins/<name>/docs/`; what is listed above is the core's contract only.
