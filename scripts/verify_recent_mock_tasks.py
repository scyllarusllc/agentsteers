#!/usr/bin/env python3
"""Offline, mock-only verification for actor-scoped recent-task listing.

Run: PYTHONPATH=src python scripts/verify_recent_mock_tasks.py
Does not launch services, contact a network, or execute Codex.
"""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentsteers.actor_jobs import ActorScopedMockJobs, Principal
from agentsteers.persistent_mock_jobs import PersistentMockJobs
from agentsteers import mock_http_mcp

REPO = "example/allowed"
OTHER_REPO = "example/other"


def principal(subject, repositories=(REPO,), *, cancel=True):
    return Principal(subject=subject, repositories=frozenset(repositories),
                     can_submit=True, can_cancel=cancel)


def assert_store_isolation(test, store):
    alice = principal("alice", (REPO, OTHER_REPO))
    alice_limited = principal("alice")
    bob = principal("bob")
    task_ids = []
    for index in range(25):
        response = store.submit(alice, REPO, f"private instruction {index}")
        test.assertTrue(response["ok"])
        task_ids.append(response["task_id"])
    extra = store.submit(alice, OTHER_REPO, "private other repo")
    test.assertTrue(extra["ok"])
    bob_task = store.submit(bob, REPO, "private Bob instruction")
    test.assertTrue(bob_task["ok"])

    alice_recent = store.recent(alice)
    test.assertEqual(alice_recent["mode"], "mock_only")
    test.assertEqual(len(alice_recent["tasks"]), 20)
    test.assertNotIn(bob_task["task_id"],
                     {item["task_id"] for item in alice_recent["tasks"]})
    for item in alice_recent["tasks"]:
        test.assertEqual(set(item), {"task_id", "repository", "status", "created_at"})
        test.assertIn(item["repository"], (REPO, OTHER_REPO))
    test.assertNotIn("private instruction", json.dumps(alice_recent))

    restricted = store.recent(alice_limited)["tasks"]
    test.assertEqual(len(restricted), 20)
    test.assertTrue(all(item["repository"] == REPO for item in restricted))
    test.assertEqual(store.recent(principal("alice", ()))["tasks"], [])

    bob_recent = store.recent(bob)["tasks"]
    test.assertEqual([item["task_id"] for item in bob_recent], [bob_task["task_id"]])
    test.assertNotIn(task_ids[0], {item["task_id"] for item in bob_recent})

    changed = store.cancel(alice, task_ids[-1])
    test.assertTrue(changed["ok"])
    updated = {item["task_id"]: item for item in store.recent(alice)["tasks"]}
    test.assertEqual(updated[task_ids[-1]]["status"], "cancelled")


class RecentTaskStoreTests(unittest.TestCase):
    def test_memory_store_isolation_and_boundaries(self):
        assert_store_isolation(self, ActorScopedMockJobs())

    def test_persistent_store_isolation_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "jobs.sqlite3")
            store = PersistentMockJobs(path)
            assert_store_isolation(self, store)
            # Persistence keeps the same actor's metadata, not job execution.
            reopened = PersistentMockJobs(path)
            self.assertEqual(len(reopened.recent(principal("bob"))["tasks"]), 1)
            self.assertEqual(len(reopened.recent(principal("alice"))["tasks"]), 20)


class MockMcpToolTests(unittest.TestCase):
    def _request(self, method, params=None, *, token=None):
        payload = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            payload["params"] = params
        raw = json.dumps(payload).encode("utf-8")
        environ = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/mcp",
            "CONTENT_LENGTH": str(len(raw)),
            "wsgi.input": io.BytesIO(raw),
            "wsgi.url_scheme": "https",
            "HTTP_HOST": "mock.example.test",
            "HTTP_ORIGIN": "https://mock.example.test",
            "HTTP_AUTHORIZATION": "Bearer " + (token or "x" * 40),
            "HTTP_ACCEPT": "application/json, text/event-stream",
        }
        response = {}

        def start_response(status, headers):
            response["status"] = status
            response["headers"] = headers

        response["body"] = b"".join(mock_http_mcp.application(environ, start_response))
        return response

    def test_disabled_endpoint_stays_unavailable(self):
        with patch.dict(os.environ, {"AGENTSTEERS_MCP_MOCK_ENABLED": "0"}, clear=True):
            response = self._request("tools/list")
        self.assertTrue(response["status"].startswith("404"))

    def test_recent_tool_is_read_only_and_requires_authentication(self):
        env = {
            "AGENTSTEERS_MCP_MOCK_ENABLED": "1",
            "AGENTSTEERS_MCP_MOCK_HOST": "mock.example.test",
            "AGENTSTEERS_MCP_MOCK_TOKEN": "x" * 40,
            "AGENTSTEERS_MCP_MOCK_REPOS": REPO,
        }
        with patch.dict(os.environ, env, clear=True), patch.object(
            mock_http_mcp, "JOBS", ActorScopedMockJobs()
        ):
            denied = self._request("tools/list", token="wrong-token")
            self.assertTrue(denied["status"].startswith("401"))

            listed = self._request("tools/list")
            self.assertTrue(listed["status"].startswith("200"))
            names = [tool["name"] for tool in json.loads(
                listed["body"])["result"]["tools"]]
            self.assertIn("get_recent_tasks", names)

            submitted = self._request("tools/call", {
                "name": "submit_task",
                "arguments": {"repository": REPO, "instruction": "secret test text"},
            })
            created = json.loads(
                json.loads(submitted["body"])["result"]["content"][0]["text"])
            self.assertTrue(created["ok"])

            recent = self._request("tools/call", {
                "name": "get_recent_tasks", "arguments": {},
            })
            result = json.loads(
                json.loads(recent["body"])["result"]["content"][0]["text"])
            self.assertEqual(result["tasks"][0]["task_id"], created["task_id"])
            self.assertNotIn("secret test text", recent["body"].decode())

            malformed = self._request("tools/call", {
                "name": "get_recent_tasks", "arguments": {"task_id": "unexpected"},
            })
            error = json.loads(malformed["body"])["error"]
            self.assertEqual(error["code"], -32602)



if __name__ == "__main__":
    unittest.main(verbosity=2)
