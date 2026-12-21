"""Isolated browser test fixture; never connects to a physical Deck."""

import sys
from pathlib import Path
from unittest.mock import patch

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge.ui_server import Gateway, create_app  # noqa: E402


class FakeDeck:
    def __init__(self, profile):
        self.profile = profile

    def launch(self, appid):
        return {"state": "running", "appid": appid}

    def close(self):
        pass


async def fake_models(provider):
    return {
        "models": [
            {
                "id": "test-model",
                "label": "Test model",
                "efforts": ["low", "high"],
                "default": True,
            }
        ],
        "efforts": [],
        "custom": False,
    }


class FakeAgent:
    def __init__(self, provider, env, text):
        self.text = text
        self.model = ""
        self.effort = ""
        self.thread = env["REMOTEDECK_TOOL_URL"].rsplit("/", 1)[1]

    async def run(self, prompt):
        session = gateway.sessions[self.thread]
        await self.text("Reviewing the requested operation.")
        if self.model:
            await self.text(f"Model {self.model}, effort {self.effort}.")
        await session.perform(
            "present",
            {
                "title": "Performance summary",
                "rows": [{"label": "FPS", "value": "40"}],
            },
        )
        result = await session.perform("launch", {"appid": "123"})
        await self.text(
            "Operation declined."
            if "error" in result["result"]
            else "Operation completed."
        )

    async def close(self):
        pass


gateway = Gateway("http://127.0.0.1:8763", ":memory:", "browser-test-token")
if __name__ == "__main__":
    with (
        patch("bridge.ui_server.RemoteDeck", FakeDeck),
        patch("bridge.ui_server.create_agent", FakeAgent),
        patch("bridge.ui_server.available_agents", return_value={"codex": True}),
        patch("bridge.ui_server.model_options", fake_models),
        patch("bridge.ui_server.profiles.profile", return_value=(None, {})),
    ):
        uvicorn.run(create_app(gateway), host="127.0.0.1", port=8763, access_log=False)
