"""Contract tests for the optional local AG-UI gateway."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge.ui_server import Gateway, create_app


@unittest.skipUnless(
    importlib.util.find_spec("ag_ui") and importlib.util.find_spec("fastapi"),
    "Install optional UI dependencies",
)
class GatewayTests(unittest.TestCase):
    def test_interrupt_and_single_execution(self):
        from fastapi.testclient import TestClient

        class Deck:
            def __init__(self, profile):
                self.calls = []

            def launch(self, appid):
                self.calls.append(appid)
                return {"state": "running"}

            def close(self):
                pass

        class Agent:
            def __init__(self, provider, env, text):
                self.text = text

            async def run(self, prompt):
                await self.text("Reviewing operation")
                await gateway.sessions["thread"].perform("launch", {"appid": "123"})

            async def close(self):
                pass

        def run(run_id, resume=None):
            body = {
                "threadId": "thread",
                "runId": run_id,
                "messages": [{"id": "user", "role": "user", "content": "Launch"}],
                "state": {},
                "tools": [],
                "context": [],
                "forwardedProps": {"profile": "test", "agent": "codex"},
            }
            if resume:
                body["resume"] = resume
            response = browser.post("/ag-ui", json=body, headers=headers)
            return response, [
                json.loads(line[6:])
                for line in response.text.splitlines()
                if line.startswith("data: ")
            ]

        with tempfile.TemporaryDirectory() as directory:
            gateway = Gateway(
                "http://testserver", Path(directory) / "history.db", "test-token"
            )
            headers = {"Authorization": "Bearer test-token"}
            with (
                patch("bridge.ui_server.RemoteDeck", Deck),
                patch("bridge.ui_server.create_agent", Agent),
                patch("bridge.ui_server.profiles.profile", return_value=(None, {})),
            ):
                with TestClient(create_app(gateway)) as browser:
                    self.assertEqual(browser.get("/api/config").status_code, 401)
                    response, events = run("first")
                    self.assertEqual(response.status_code, 200, response.text)
                    outcome = events[-1]["outcome"]
                    self.assertEqual(outcome["type"], "interrupt")
                    self.assertEqual(gateway.sessions["thread"].client.calls, [])
                    resume = [
                        {
                            "interruptId": outcome["interrupts"][0]["id"],
                            "status": "resolved",
                            "payload": {"approved": True},
                        }
                    ]
                    response, events = run("second", resume)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(events[-1]["outcome"]["type"], "success")
                    self.assertEqual(gateway.sessions["thread"].client.calls, ["123"])
                    response, _ = run("duplicate", resume)
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(gateway.sessions["thread"].client.calls, ["123"])


if __name__ == "__main__":
    unittest.main()
