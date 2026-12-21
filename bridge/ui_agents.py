"""Native agent adapters. Provider credentials stay in their own runtimes."""

import asyncio
from contextlib import suppress
import json
import os
import shutil
import sys

from .profiles import ROOT

GUIDANCE = (
    "You manage the owner's Steam Deck using the RemoteDeck MCP tools. "
    "Use these tools for Deck operations; do not use shell or SSH directly. "
    "Check status and game build, observe before input, preview before applying mods. "
    "Never request passwords or administrator access. Explain real results. Use the present tool for structured visual summaries."
)


class RpcAgent:
    def __init__(self, provider, env, text):
        self.provider, self.env, self.text = provider, env, text
        self.process = None
        self.session = None
        self.counter = 0
        self.pending = {}
        self.completed = asyncio.Queue()
        self.model = ""
        self.effort = ""
        self.config_options = []

    async def start(self, discovery=False):
        command = shutil.which(self.provider)
        if not command:
            raise ValueError(f"Install and sign in to {self.provider} first.")
        if self.provider == "codex":
            args = [
                command,
                "app-server",
                "-c",
                'sandbox_mode="read-only"',
                "-c",
                'approval_policy="never"',
                "-c",
                "mcp_servers.remotedeck.command=" + json.dumps(sys.executable),
                "-c",
                'mcp_servers.remotedeck.args=["-m","bridge.ui_proxy"]',
                "-c",
                "mcp_servers.remotedeck.cwd=" + json.dumps(str(ROOT)),
                "-c",
                "mcp_servers.remotedeck.env_vars=" + json.dumps(list(self.env)),
                "-c",
                "mcp_servers.remotedeck.required=true",
                "-c",
                'mcp_servers.remotedeck.default_tools_approval_mode="approve"',
            ]
        else:
            args = [
                command,
                "--acp",
                "--approval-mode",
                "default",
                "--allowed-mcp-server-names",
                "remotedeck",
                "--allowed-tools",
                "mcp__remotedeck__*",
                "--exclude-tools",
                "run_shell_command",
                "write_file",
                "edit",
                "notebook_edit",
            ]
        if self.provider == "qwen" and self.model:
            args.extend(["--model", self.model])
        self.process = await asyncio.create_subprocess_exec(
            *args,
            cwd=ROOT,
            env={**os.environ, **self.env},
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=8 * 1024 * 1024,
        )
        self.reader = asyncio.create_task(self.read())
        if self.provider == "codex":
            await self.rpc(
                "initialize", {"clientInfo": {"name": "remotedeck", "version": "0.3.0"}}
            )
            await self.send({"method": "initialized"})
            if discovery:
                return
            result = await self.rpc(
                "thread/start",
                {
                    "cwd": str(ROOT),
                    "sandbox": "read-only",
                    "approvalPolicy": "never",
                    "baseInstructions": GUIDANCE,
                    **({"model": self.model} if self.model else {}),
                },
            )
            self.session = result["thread"]["id"]
        else:
            await self.rpc(
                "initialize", {"protocolVersion": 1, "clientCapabilities": {}}
            )
            result = await self.rpc(
                "session/new",
                {
                    "cwd": str(ROOT),
                    "mcpServers": [
                        {
                            "name": "remotedeck",
                            "command": sys.executable,
                            "args": ["-m", "bridge.ui_proxy"],
                            "env": [
                                {"name": k, "value": v} for k, v in self.env.items()
                            ],
                        }
                    ],
                },
            )
            self.session = result["sessionId"]
            self.config_options = result.get("configOptions", [])
            if self.effort:
                option = next(
                    (
                        item
                        for item in self.config_options
                        if item.get("category") == "thought_level"
                    ),
                    None,
                )
                if option is None:
                    raise ValueError(
                        "Qwen does not expose a reasoning level for this session"
                    )
                await self.rpc(
                    "session/set_config_option",
                    {
                        "sessionId": self.session,
                        "configId": option["id"],
                        "value": self.effort,
                    },
                )

    async def send(self, value):
        if self.provider == "qwen":
            value["jsonrpc"] = "2.0"
        self.process.stdin.write((json.dumps(value) + "\n").encode())
        await self.process.stdin.drain()

    async def rpc(self, method, params):
        self.counter += 1
        ident = self.counter
        future = asyncio.get_running_loop().create_future()
        self.pending[ident] = future
        try:
            await self.send({"id": ident, "method": method, "params": params})
            return await asyncio.wait_for(future, 900)
        finally:
            self.pending.pop(ident, None)
            if future.done() and not future.cancelled():
                future.exception()

    async def read(self):
        try:
            while line := await self.process.stdout.readline():
                value = json.loads(line)
                method = value.get("method")
                params = value.get("params", {})
                if method and "id" in value:
                    # Native shell/file permissions are deliberately denied. Deck changes go via MCP.
                    if method == "session/request_permission":
                        answer = {"outcome": {"outcome": "cancelled"}}
                    elif method.endswith("requestApproval"):
                        answer = {"decision": "decline"}
                    else:
                        await self.send(
                            {
                                "id": value["id"],
                                "error": {
                                    "code": -32601,
                                    "message": "Unsupported request",
                                },
                            }
                        )
                        continue
                    await self.send({"id": value["id"], "result": answer})
                elif method == "item/agentMessage/delta":
                    await self.text(params["delta"])
                elif method == "turn/completed":
                    await self.completed.put(params["turn"]["status"])
                elif method == "session/update":
                    update = params["update"]
                    if update.get("sessionUpdate") == "agent_message_chunk":
                        await self.text(update["content"].get("text", ""))
                elif value.get("id") in self.pending:
                    future = self.pending.pop(value["id"])
                    if not future.done():
                        if "error" in value:
                            future.set_exception(
                                ValueError(
                                    "Native agent rejected request: "
                                    + str(value["error"].get("message", "unknown"))
                                )
                            )
                        else:
                            future.set_result(value.get("result", {}))
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ValueError("Native agent disconnected"))
            await self.completed.put("failed")

    async def run(self, prompt):
        if self.session is None:
            await self.start()
        if self.provider == "codex":
            await self.rpc(
                "turn/start",
                {
                    "threadId": self.session,
                    "input": [{"type": "text", "text": prompt}],
                    **({"effort": self.effort} if self.effort else {}),
                },
            )
            if await self.completed.get() != "completed":
                raise ValueError("Codex turn did not complete")
        else:
            await self.rpc(
                "session/prompt",
                {
                    "sessionId": self.session,
                    "prompt": [{"type": "text", "text": GUIDANCE + "\n\n" + prompt}],
                },
            )

    async def close(self):
        if self.process and self.process.returncode is None:
            self.process.terminate()
            try:
                await asyncio.wait_for(self.process.wait(), 5)
            except TimeoutError:
                self.process.kill()
                await self.process.wait()
        if self.process:
            self.process.stdin.close()
            with suppress(BrokenPipeError, ConnectionResetError):
                await self.process.stdin.wait_closed()
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)


class ClaudeAgent:
    def __init__(self, env, text):
        self.env, self.text = env, text
        self.client = None
        self.model = ""
        self.effort = ""

    async def run(self, prompt):
        from claude_agent_sdk import (
            ClaudeAgentOptions,
            ClaudeSDKClient,
            AssistantMessage,
            TextBlock,
            ResultMessage,
        )

        if self.client is None:

            async def deny(tool_name, inputs, context):
                from claude_agent_sdk import PermissionResultDeny

                return PermissionResultDeny(message="Use the RemoteDeck MCP tools.")

            options = ClaudeAgentOptions(
                cli_path=shutil.which("claude"),
                cwd=str(ROOT),
                system_prompt=GUIDANCE,
                tools=[],
                allowed_tools=["mcp__remotedeck__*"],
                can_use_tool=deny,
                mcp_servers={
                    "remotedeck": {
                        "command": sys.executable,
                        "args": ["-m", "bridge.ui_proxy"],
                        "env": self.env,
                    }
                },
                strict_mcp_config=True,
                model=self.model or None,
                effort=self.effort or None,
            )
            self.client = ClaudeSDKClient(options)
            await self.client.connect()
        await self.client.query(prompt)
        async for message in self.client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        await self.text(block.text)
            elif isinstance(message, ResultMessage) and message.is_error:
                raise ValueError(
                    f"Claude turn failed ({message.subtype}, API status {message.api_error_status or 'unknown'}). Check agent authentication."
                )

    async def close(self):
        if self.client:
            await self.client.disconnect()


def external_adapters():
    """Discover only owner-enabled Python package entry points."""
    from importlib.metadata import entry_points

    enabled = {
        name.strip()
        for name in os.environ.get("REMOTEDECK_AGENT_ADAPTERS", "").split(",")
        if name.strip()
    }
    return {
        entry.name: entry
        for entry in entry_points(group="remotedeck.agents")
        if entry.name in enabled and entry.name not in ("codex", "claude", "qwen")
    }


def available_agents():
    return {
        **{name: bool(shutil.which(name)) for name in ("codex", "claude", "qwen")},
        **{name: True for name in external_adapters()},
    }


def create_agent(provider, env, text):
    if provider == "claude":
        return ClaudeAgent(env, text)
    if provider in ("codex", "qwen"):
        return RpcAgent(provider, env, text)
    adapter = external_adapters().get(provider)
    if adapter is None:
        raise ValueError("Unknown or disabled agent adapter")
    return adapter.load()(env, text)


async def model_options(provider):
    """Discover available native models without making a model request."""
    if provider == "claude":
        return {
            "models": [
                {
                    "id": name,
                    "label": name.capitalize(),
                    "efforts": ["low", "medium", "high", "xhigh", "max"],
                }
                for name in ("sonnet", "opus", "haiku")
            ],
            "custom": True,
            "efforts": ["low", "medium", "high", "xhigh", "max"],
        }
    if provider not in ("codex", "qwen") or not shutil.which(provider):
        return {"models": [], "custom": True, "efforts": []}

    async def discard(text):
        pass

    adapter = RpcAgent(provider, {}, discard)
    try:
        await asyncio.wait_for(adapter.start(discovery=True), 25)
        if provider == "codex":
            result = await asyncio.wait_for(adapter.rpc("model/list", {}), 10)
            return {
                "models": [
                    {
                        "id": model.get("model") or model["id"],
                        "label": model.get("displayName") or model["id"],
                        "default": model.get("isDefault", False),
                        "efforts": [
                            option["reasoningEffort"]
                            for option in model.get("supportedReasoningEfforts", [])
                        ],
                    }
                    for model in result.get("data", [])
                    if not model.get("hidden")
                ],
                "custom": False,
                "efforts": [],
            }
        options = adapter.config_options
        models = next(
            (
                item.get("options", [])
                for item in options
                if item.get("category") == "model"
            ),
            [],
        )
        efforts = next(
            (
                item.get("options", [])
                for item in options
                if item.get("category") == "thought_level"
            ),
            [],
        )
        return {
            "models": [
                {"id": item["value"], "label": item.get("name", item["value"])}
                for item in models
                if "value" in item
            ],
            "custom": True,
            "efforts": [item["value"] for item in efforts if "value" in item],
        }
    except Exception:
        return {"models": [], "custom": True, "efforts": [], "unavailable": True}
    finally:
        await adapter.close()
