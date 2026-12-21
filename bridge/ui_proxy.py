"""Stdio MCP proxy for a single authorized browser agent session."""

import json
import os
import urllib.request
from .ui_tools import TOOLS


def request(name, args):
    body = json.dumps({"name": name, "args": args}).encode()
    req = urllib.request.Request(
        os.environ["REMOTEDECK_TOOL_URL"],
        data=body,
        headers={
            "Authorization": "Bearer " + os.environ["REMOTEDECK_TOOL_TOKEN"],
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=900) as response:
        return json.load(response)


async def run():
    import asyncio
    from mcp import types
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server

    async def list_tools(ctx, params):
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=t["name"],
                    description=t["description"],
                    inputSchema=t["parameters"],
                    annotations=types.ToolAnnotations(
                        readOnlyHint=not t["write"], destructiveHint=t["write"]
                    ),
                )
                for t in TOOLS.values()
            ]
        )

    async def call_tool(ctx, params):
        try:
            value = await asyncio.to_thread(
                request, params.name, params.arguments or {}
            )
            image = value.pop("image", None)
            content = [types.TextContent(type="text", text=json.dumps(value))]
            if image:
                content.append(
                    types.ImageContent(type="image", data=image, mimeType="image/png")
                )
            return types.CallToolResult(content=content, isError="error" in value)
        except Exception:
            return types.CallToolResult(
                content=[
                    types.TextContent(type="text", text="RemoteDeck request failed")
                ],
                isError=True,
            )

    server = Server(
        "RemoteDeck",
        on_list_tools=list_tools,
        on_call_tool=call_tool,
        get_tool_input_schema=lambda name: TOOLS.get(name, {}).get("parameters"),
    )
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    import asyncio

    asyncio.run(run())
