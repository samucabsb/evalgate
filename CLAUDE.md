@AGENTS.md

## Claude Code Specific
- **Parallel sessions editing code:** use an isolated `git worktree` per task/branch so agents never overwrite each other's files.
- **Recent APIs/frameworks:** check locally installed or official documentation before calling newly released library APIs.
- **Scoped rules:** when a subdirectory gains its own conventions (e.g., `apps/web/` in a later phase), place a short `CLAUDE.md` inside that folder.
