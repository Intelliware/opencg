# Documentation style guide

This page says how openCG's documentation should read, so that someone new can understand and use openCG quickly. It applies to people and to coding agents alike: Claude Code, Cursor, GitHub Copilot and any other tool that reads `AGENTS.md`. Read it before you edit any Markdown outside `openspec/`, and run `make check-docs` before you commit.

## Who each document is for

Each fact lives in one place, and everything else links to it.

| Document | Reader | Holds |
|---|---|---|
| `README.md` | Someone deciding whether to use openCG, and trying it for the first time | What it is and why, a Quickstart, how it works, how to connect AI tools, and links to everything else |
| `docs/*.md` | Operators, integrators and admin UI users | Reference and how-to material: architecture, API, MCP, operations, the admin UI, the demo, and extension guides (connectors, model providers) |
| `CONTRIBUTING.md` | Contributors | Setup, the OpenSpec workflow, tests, pull requests |
| `openspec/` | Contributors and reviewers | Proposals, designs and the specifications |
| `CHANGELOG.md`, `ROADMAP.md` | Everyone | What shipped and what is next. Project history belongs here, not in the README |
| `AGENTS.md` and its mirrors | Coding agents | Rules and conventions for working in this repository |

## The README outline

The README answers a newcomer's questions in the order they ask them. Its H2 sections are exactly these, in this order:

1. *(before the first H2)* The logo, title and badges. Then one plain paragraph: what openCG is, who it is for and the problem it solves. Then "It lets you:" with bold-verb bullets, and "openCG helps most when" with one line on when you don't need it.
2. `## Quickstart`: prerequisites, then numbered steps with one action each, ending in a real question and what the answer looks like.
3. `## How it works`: the stages as a table, a diagram, the components with their ports, and how sign-in works.
4. `## Use it from your AI tools`: the MCP tools by job, and the config for each main client.
5. `## Try the demo`
6. `## See it in action`: four to six screenshots of the main pages with alt text, one line each, linking to `docs/ADMIN_UI.md`.
7. `## Admin UI`
8. `## Status and roadmap`
9. `## Documentation`: a table linking every file in `docs/`.
10. `## Contributing`
11. `## License`

Reference material, such as endpoint lists, table schemas, business rules and test tiers, goes in `docs/` or `CONTRIBUTING.md`, and the README links to it.

## Writing rules

1. **Lead with the reader's outcome.** A document's first paragraph says what it is for and who should read it.
2. **Explain before you reference.** A concept, a table of ideas or a diagram comes before a list of routes, columns or flags.
3. **Use plain words.** Keep internal change names, archive dates and stage jargon out of the README and `docs/`; they belong in `openspec/` and `CHANGELOG.md`. Define a term the first time you use it.
4. **Keep paragraphs short.** Aim for at most five sentences and about 120 words, with one idea per paragraph. Use active voice and address the reader as "you". Break a long list of facts into bullets or a table.
5. **Make steps numbered and checkable.** Prerequisites come first, and each step has one action. Say what success looks like: the expected output, the page to open, the line to look for.
6. **Make commands copy-pasteable.** Every command runs from the repository root as written. Write placeholders as `<repo-url>`, and say what to put there.
7. **Tag every code block** with its language: `bash`, `json`, `yaml`, `text`, `mermaid` and so on.
8. **Give every image alt text.** Prefer Mermaid diagrams to images, so diagrams can be diffed and reviewed.
9. **Link, don't duplicate.** If a fact is already written down, link to it rather than restating it, so it can't drift.
10. **Keep the project's spelling:** Canadian English, as in catalogue, organisation, behaviour and licence (the noun).

## What `make check-docs` enforces

`scripts/check-docs.py` checks `README.md`, `CONTRIBUTING.md` and every file in `docs/`. It runs in `make ci-static` and in CI's `static` job, and prints one line per problem with the file, the line and the fix.

| Rule | Applies to |
|---|---|
| The H2 sections match the outline above, in order | README |
| At most 2,500 words of prose (code blocks, tables and HTML don't count) | README |
| The opening paragraph is at most 120 words | README |
| No table has more than 12 rows | README |
| No links into `openspec/changes/archive/` | README |
| Every file in `docs/` is linked from the Documentation section | README |
| No paragraph is over 150 words | All |
| Every fenced code block names its language | All |
| Every image has alt text | All |
| Every relative link points at a file that exists, and every `#anchor` at a heading in it | All |
| The file opens with an H1 and then a paragraph | `docs/*.md` |
| No PNG is over 600 KB | `docs/images/` |

The check catches clear breaches; reviewers judge the rest by eye. If a rule turns out to be wrong, change it in `scripts/check-docs.py` and on this page in the same pull request. There are no per-file exemptions.
