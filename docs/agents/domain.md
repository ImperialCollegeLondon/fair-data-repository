# Domain Docs

How the engineering skills should consume this repo's domain documentation when
exploring the codebase. This is a single-context repository.

## Before exploring, read these

- **`docs/knowledge_base/index.md`**: start here and selectively load only the sections
    relevant to your task.

## Use the repo's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a
hypothesis, a test name), use the terminology established in `docs/knowledge_base/` and
`.github/copilot-instructions.md`. Avoid inventing synonyms for concepts the project
already names consistently.

## Flag conflicts with documented decisions

If your output contradicts a documented architectural or project decision in
`docs/knowledge_base/`, surface it explicitly rather than silently overriding it.
