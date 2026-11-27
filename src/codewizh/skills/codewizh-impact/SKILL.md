---
name: codewizh-impact
description: Trace a planned change from a function to affected HTTP APIs and tests, with local file and line evidence.
---

When a developer asks what a change could affect, identify the symbol and the repository they mean. Use the installed CodeWizh MCP server for this project.

1. Inspect the available tools. Call `codewizh_explore` with the symbol or task and `detail: brief` when its input schema supports it. On an older engine, use its normal explore or query tool.
2. If several symbols match, narrow by file and declaration line. Trace the incoming impact and the linked tests with `codewizh_query` when the brief does not establish the path. Use `codewizh_evidence` to expand only the relevant IDs. Repeat the original query if an ID is stale.
3. Give the affected endpoint, handler and test when evidence exists. Cite repository-relative files and lines, the relationship, and any dynamic or unresolved step. Distinguish a selected test from a test observed on this commit.

If MCP is unavailable, check `codewizh --version` and `codewizh doctor`, then use the local `codewizh explore`, `impact` and `tests` commands. Report a pending client approval or a missing index as the next action.
