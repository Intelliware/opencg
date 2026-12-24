## What and why

<!-- One or two sentences. Link the issue if there is one. -->

## OpenSpec change

<!-- The change this implements, for example openspec/changes/<name>/ and the task numbers, or "none: no requirement or scenario changes" for a tiny fix. -->

## Checklist

- [ ] The OpenSpec change exists, passes `openspec validate <name> --strict`, and was agreed before implementation (or this is a tiny fix that changes no requirement)
- [ ] The change's `tasks.md` is updated, including anything discovered during implementation
- [ ] Unit tests added or updated; `make ci-static` passes
- [ ] `make smoke` passes against a live stack
- [ ] `make e2e` passes, and new admin UI behaviour has an e2e test
- [ ] New shared admin UI components have a `*.stories.tsx` neighbour
- [ ] Admin UI changes: A pull request that changes what an admin UI page shows or does updates `docs/ADMIN_UI.md` and reruns `make screenshots`; for a change with nothing visible, add the commit trailer `UI-guide: unchanged (<reason>)`.
- [ ] Docs updated (README, `docs/`, `.env.example`) where behaviour or configuration changed, and `make check-docs` passes
- [ ] No secrets, `.env` files or real credentials in the diff
- [ ] If the change is complete, it is archived (`openspec archive <name>`) here or in a follow-up
