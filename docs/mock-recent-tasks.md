# Actor-scoped recent mock tasks

The **opt-in mock-only MCP endpoint** now exposes `get_recent_tasks` in `tools/list`.
Call it via JSON-RPC `tools/call` with no arguments.

The result is `{"ok":true,"mode":"mock_only","tasks":[...]}`. Each item contains
`task_id`, `repository`, `status`, and `created_at` (UTC ISO-8601).
It returns at most **20 newest** tasks. No task instruction, task result,
secret, or other actor's records are returned.

Both the in-memory store and the optional private SQLite store apply the
verified actor's subject plus server-controlled repository allowlist before
listing. The in-memory store is not durable. This feature **does not** execute
tasks, provide real OAuth per-user identity, or expose a production service.
The shared bearer-token mock endpoint still represents one mock actor; it
must not be treated as a multi-user authorization solution.

Example `tools/call` params:

```json
{"name":"get_recent_tasks","arguments":{}}
```

Run the isolated checks from the repository root:

```sh
PYTHONPATH=src python scripts/verify_recent_mock_tasks.py
```

This uses only Python's standard library. It does **not** start any public
service or connect to GitHub. The checklist below must still be reviewed
before considering a release.

Verification checklist for an authorized local mock test environment:
- Without `AGENTSTEERS_MCP_MOCK_ENABLED=1`, the endpoint remains unavailable.
- Authenticated `tools/list` contains `get_recent_tasks`.
- Two distinct verified principals only see their own task IDs.
- A principal restricted to one repository cannot list another repository.
- Results contain no raw instructions and are limited to 20 entries.
- In both storage modes, queued and cancelled tasks appear accurately.
- Empty allowed repository sets return an empty result.
- A restarted in-memory store loses jobs; persistent SQLite retains them.

No remote deployment or live Codex invocation is part of this change.
