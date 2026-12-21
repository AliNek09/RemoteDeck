"""Local AG-UI controller. Only the controller owns the SSH identity."""

import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import re
import threading
import socket
import sqlite3
import time
import uuid
import webbrowser
from pathlib import Path
from contextlib import asynccontextmanager

from . import profiles, bootstrap
from .client import RemoteDeck
from .connect import Device, discover
from .ui_agents import available_agents, create_agent, model_options
from .ui_tools import TOOLS, call, preview


def ident():
    return uuid.uuid4().hex


def event(kind, **fields):
    return {"type": kind, **fields}


class Session:
    def __init__(self, gateway, thread, profile, provider):
        self.gateway, self.thread, self.profile, self.provider = (
            gateway,
            thread,
            profile,
            provider,
        )
        self.token = secrets.token_urlsafe(32)
        self.queue = asyncio.Queue()
        self.task = None
        self.agent = None
        self.client = None
        self.pending = None
        self.message = None
        self.lock = asyncio.Lock()
        self.cancelled = False
        self.model = ""
        self.effort = ""

    async def emit(self, kind, **fields):
        await self.queue.put(event(kind, **fields))

    async def end_text(self):
        if self.message:
            await self.emit("TEXT_MESSAGE_END", messageId=self.message)
            self.message = None

    async def text(self, delta):
        if not delta:
            return
        if not self.message:
            self.message = ident()
            await self.emit(
                "TEXT_MESSAGE_START", messageId=self.message, role="assistant"
            )
        await self.emit("TEXT_MESSAGE_CONTENT", messageId=self.message, delta=delta)

    async def run(self, prompt):
        try:
            if self.agent is None:
                import os

                env = {
                    "REMOTEDECK_TOOL_URL": self.gateway.url
                    + "/internal/"
                    + self.thread,
                    "REMOTEDECK_TOOL_TOKEN": self.token,
                    "PYTHONPATH": str(profiles.ROOT)
                    + os.pathsep
                    + os.environ.get("PYTHONPATH", ""),
                }
                self.agent = create_agent(self.provider, env, self.text)
                if hasattr(self.agent, "model"):
                    self.agent.model = self.model
                if hasattr(self.agent, "effort"):
                    self.agent.effort = self.effort
            await self.agent.run(prompt)
            await self.end_text()
            await self.emit("_done")
        except asyncio.CancelledError:
            await self.end_text()
            await self.emit("_cancelled")
            raise
        except (Exception, SystemExit) as exc:
            await self.end_text()
            await self.emit("_error", message=str(exc))

    async def perform(self, name, args):
        import jsonschema

        if name not in TOOLS:
            raise ValueError("Unknown operation")
        jsonschema.validate(args, TOOLS[name]["parameters"])
        async with self.lock:
            if self.cancelled or not self.task or self.task.done():
                raise ValueError("No active agent run")
            await self.end_text()
            tool_id = ident()
            await self.emit("TOOL_CALL_START", toolCallId=tool_id, toolCallName=name)
            await self.emit(
                "TOOL_CALL_ARGS", toolCallId=tool_id, delta=json.dumps(args)
            )
            await self.emit("TOOL_CALL_END", toolCallId=tool_id)
            if name == "present":
                value = {"title": args["title"], "rows": args["rows"]}
                await self.emit(
                    "TOOL_CALL_RESULT",
                    toolCallId=tool_id,
                    messageId=ident(),
                    content=json.dumps(value),
                )
                await self.emit(
                    "ACTIVITY_SNAPSHOT",
                    messageId=ident(),
                    activityType="remotedeck.presentation",
                    content=value,
                )
                return {"result": value}
            async with self.gateway.device_lock:
                if self.client is None:
                    try:
                        self.client = await asyncio.to_thread(RemoteDeck, self.profile)
                    except (Exception, SystemExit) as exc:
                        value = {"error": str(exc)}
                        await self.emit(
                            "TOOL_CALL_RESULT",
                            toolCallId=tool_id,
                            messageId=ident(),
                            content=json.dumps(value),
                        )
                        return value
                approved = True
                if TOOLS[name]["write"]:
                    try:
                        before = await asyncio.to_thread(
                            preview, self.client, name, args
                        )
                    except (Exception, SystemExit) as exc:
                        value = {"error": str(exc)}
                        await self.emit(
                            "TOOL_CALL_RESULT",
                            toolCallId=tool_id,
                            messageId=ident(),
                            content=json.dumps(value),
                        )
                        return value
                    future = asyncio.get_running_loop().create_future()
                    self.pending = {
                        "id": ident(),
                        "toolCallId": tool_id,
                        "name": name,
                        "args": args,
                        "preview": before,
                        "future": future,
                        "expiry": time.monotonic() + 300,
                    }
                    await self.emit("_interrupt")
                    try:
                        approved = await asyncio.wait_for(future, 300)
                    except TimeoutError:
                        approved = False
                    finally:
                        self.pending = None
                try:
                    if (
                        approved
                        and TOOLS[name]["write"]
                        and before
                        != await asyncio.to_thread(preview, self.client, name, args)
                    ):
                        approved = False
                    if approved and not self.cancelled:
                        value = await asyncio.to_thread(
                            call,
                            self.client,
                            name,
                            args,
                            before if TOOLS[name]["write"] else None,
                        )
                    else:
                        value = {"error": "Operation declined or preview changed."}
                except (Exception, SystemExit) as exc:
                    value = {"error": str(exc)}
            result = {"result": value}
            parts = []
            if isinstance(value, dict) and "screen" in value:
                image = Path(value["screen"]).read_bytes()
                result["image"] = base64.b64encode(image).decode()
                value = dict(value)
                value.pop("screen", None)
                result["result"] = value
                parts.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "data",
                            "value": result["image"],
                            "mimeType": "image/png",
                        },
                    }
                )
            parts.insert(0, {"type": "text", "text": json.dumps(value)})
            await self.emit(
                "TOOL_CALL_RESULT", toolCallId=tool_id, messageId=ident(), content=parts
            )
            return result

    async def stop(self):
        self.cancelled = True
        if self.pending and not self.pending["future"].done():
            self.pending["future"].set_result(False)
        if self.agent:
            await self.agent.close()
            self.agent = None
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def close(self):
        await self.stop()
        if self.client:
            async with self.gateway.device_lock:
                await asyncio.to_thread(self.client.close)


class Gateway:
    def __init__(self, url, path, token):
        self.url, self.token = url, token
        self.sessions = {}
        self.model_cache = {}
        self.default_profile = "default"
        self.device_lock = asyncio.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS events(thread TEXT, seq INTEGER PRIMARY KEY, payload TEXT)"
        )
        self.db.execute("CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY)")
        self.db.commit()

    def store(self, thread, value):
        # Images remain in the bounded observation cache. Persist metadata and text only.
        clean = dict(value)
        if isinstance(clean.get("content"), list):
            clean["content"] = [p for p in clean["content"] if p.get("type") == "text"]
        self.db.execute(
            "INSERT INTO events(thread,payload) VALUES (?,?)",
            (thread, json.dumps(clean)),
        )
        self.db.commit()

    def claim(self, run):
        try:
            self.db.execute("INSERT INTO runs VALUES (?)", (run,))
            self.db.commit()
            return True
        except sqlite3.IntegrityError:
            return False


def create_app(gateway):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import StreamingResponse, HTMLResponse, Response
    from fastapi.staticfiles import StaticFiles
    from ag_ui.core import RunAgentInput, PROTOCOL_VERSION
    from ag_ui.core import events as protocol_events
    from ag_ui.encoder import EventEncoder

    encoder = EventEncoder()

    # FastAPI resolves postponed annotations from globals.
    globals()["Request"] = Request

    @asynccontextmanager
    async def lifespan(app):
        yield
        for session in gateway.sessions.values():
            await session.close()
        gateway.db.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def authorize(request, token=None):
        if not hmac.compare_digest(
            request.headers.get("authorization", ""),
            "Bearer " + (token or gateway.token),
        ):
            raise HTTPException(401, "Invalid token")
        origin = request.headers.get("origin")
        if origin and origin != gateway.url:
            raise HTTPException(403, "Origin not permitted")

    @app.middleware("http")
    async def headers(request, next_call):
        if request.headers.get("host") != gateway.url.removeprefix("http://"):
            return Response(status_code=403)
        response = await next_call(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    @app.get("/api/config")
    async def config(request: Request):
        authorize(request)
        root = profiles.base() / "profiles"
        names = sorted(
            {
                p.parent.name
                for p in root.glob("*/profile.toml")
                if not p.parent.is_symlink()
            }
        )
        if (profiles.LEGACY / "known_hosts").exists() and "default" not in names:
            names.insert(0, "default")
        return {
            "profiles": names,
            "defaultProfile": gateway.default_profile,
            "agents": available_agents(),
        }

    @app.get("/api/models/{provider}")
    async def models(provider: str, request: Request):
        authorize(request)
        if provider not in available_agents():
            raise HTTPException(400, "Unknown agent")
        cached = gateway.model_cache.get(provider)
        if cached and time.monotonic() - cached[0] < 120:
            return cached[1]
        result = await model_options(provider)
        gateway.model_cache[provider] = (time.monotonic(), result)
        return result

    @app.post("/api/setup")
    async def setup(request: Request):
        authorize(request)
        data = await request.json()
        name, ip, lan, pc = (data[key] for key in ("name", "ip", "lan", "pc"))
        pc = profiles.address(pc, profiles.network(lan))
        await asyncio.to_thread(profiles.initialize, name, ip, lan, 2022)
        state, settings = profiles.profile(name)
        body = bootstrap.render(
            (state / "identity.pub").read_text(), pc, settings["lan"], 2022
        )
        return {"installer": body.decode(), "sha256": hashlib.sha256(body).hexdigest()}

    @app.post("/api/pair")
    async def pair(request: Request):
        authorize(request)
        data = await request.json()
        state, settings = profiles.profile(data["profile"])
        device = Device(
            discover(None, state, settings),
            key=state / "identity",
            state=state,
            port=settings["port"],
        )
        try:
            return await asyncio.to_thread(device.pair, data["fingerprint"])
        finally:
            device.close()

    @app.post("/internal/{thread}")
    async def internal(thread: str, request: Request):
        session = gateway.sessions.get(thread)
        if not session:
            raise HTTPException(404)
        authorize(request, session.token)
        data = await request.json()
        try:
            return await session.perform(data["name"], data["args"])
        except (Exception, SystemExit) as exc:
            return {"error": str(exc)}

    @app.get("/api/threads")
    async def threads(request: Request):
        authorize(request)
        return [
            {"id": row[0], "title": row[1]}
            for row in gateway.db.execute(
                "SELECT thread, MIN(seq) FROM events GROUP BY thread ORDER BY MAX(seq) DESC LIMIT 50"
            )
        ]

    @app.get("/api/history/{thread}")
    async def history(thread: str, request: Request):
        authorize(request)
        return [
            json.loads(row[0])
            for row in gateway.db.execute(
                "SELECT payload FROM events WHERE thread=? ORDER BY seq", (thread,)
            )
        ]

    @app.post("/api/cancel/{thread}")
    async def cancel(thread: str, request: Request):
        authorize(request)
        if thread in gateway.sessions:
            await gateway.sessions[thread].stop()
        return {"cancelled": True}

    @app.post("/ag-ui")
    async def ag_ui(request: Request):
        authorize(request)
        raw = await request.json()
        try:
            data = RunAgentInput.model_validate(raw)
        except Exception as exc:
            raise HTTPException(400, "Invalid RunAgentInput") from exc
        thread, run = data.thread_id, data.run_id
        if not all(
            re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value) for value in (thread, run)
        ):
            raise HTTPException(400, "Invalid run or thread identifier")
        settings = raw.get("forwardedProps") or {}
        session = gateway.sessions.get(thread)
        resume = raw.get("resume") or []
        if session is None:
            if resume:
                raise HTTPException(409, "Interrupted agent is no longer running")
            profile, provider = (
                settings.get("profile", gateway.default_profile),
                settings.get("agent", "codex"),
            )
            if provider not in available_agents():
                raise HTTPException(400, "Unknown agent")
            profiles.profile(profile)
            session = gateway.sessions[thread] = Session(
                gateway, thread, profile, provider
            )
            session.model = settings.get("model") or ""
            session.effort = settings.get("effort") or ""
            if not all(
                isinstance(value, str)
                and (
                    not value
                    or bool(
                        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}", value)
                    )
                )
                for value in (session.model, session.effort)
            ):
                gateway.sessions.pop(thread)
                raise HTTPException(400, "Invalid model or reasoning setting")
        if getattr(session, "streaming", False):
            raise HTTPException(409, "Run already streaming")
        if resume:
            pending = session.pending
            if (
                not pending
                or pending["future"].done()
                or len(resume) != 1
                or resume[0]["interruptId"] != pending["id"]
                or time.monotonic() > pending["expiry"]
            ):
                raise HTTPException(409, "Invalid or expired approval")
        elif session.task and not session.task.done():
            raise HTTPException(409, "Agent busy or awaiting approval")
        if not gateway.claim(run):
            raise HTTPException(409, "Run ID already used")
        session.streaming = True

        async def stream():
            def encoded(value):
                gateway.store(thread, value)
                class_name = (
                    "".join(part.title() for part in value["type"].split("_")) + "Event"
                )
                model = getattr(protocol_events, class_name)
                return encoder.encode(model.model_validate(value))

            try:
                yield encoded(
                    event(
                        "RUN_STARTED",
                        threadId=thread,
                        runId=run,
                        protocolVersion=PROTOCOL_VERSION,
                    )
                )
                if not resume:
                    yield encoded(
                        event(
                            "STATE_SNAPSHOT",
                            snapshot={
                                "profile": session.profile,
                                "agent": session.provider,
                                "model": session.model,
                                "effort": session.effort,
                            },
                        )
                    )
                if resume:
                    session.pending["future"].set_result(
                        resume[0].get("status") == "resolved"
                        and isinstance(resume[0].get("payload"), dict)
                        and resume[0]["payload"].get("approved") is True
                    )
                else:
                    session.cancelled = False
                    session.queue = asyncio.Queue()
                    messages = [m for m in raw["messages"] if m["role"] == "user"]
                    prompt = messages[-1]["content"] if messages else ""
                    if not isinstance(prompt, str):
                        prompt = "\n".join(
                            p.get("text", "") for p in prompt if p.get("type") == "text"
                        )
                    gateway.store(
                        thread, event("MESSAGES_SNAPSHOT", messages=messages[-1:])
                    )
                    if session.agent is None and len(messages) > 1:
                        prompt = (
                            "Earlier user requests for context:\n"
                            + "\n".join(str(m["content"]) for m in messages[:-1])
                            + "\nCurrent request:\n"
                            + prompt
                        )
                    if settings.get("language") == "ru":
                        prompt = "Respond to the user in Russian. " + prompt
                    elif settings.get("language") == "en":
                        prompt = "Respond to the user in English. " + prompt
                    session.task = asyncio.create_task(session.run(prompt))
                while True:
                    try:
                        value = await asyncio.wait_for(session.queue.get(), 10)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    kind = value["type"]
                    if kind == "_interrupt":
                        p = session.pending
                        yield encoded(
                            event(
                                "STATE_SNAPSHOT",
                                snapshot={
                                    "profile": session.profile,
                                    "agent": session.provider,
                                    "model": session.model,
                                    "effort": session.effort,
                                    "approval": {
                                        k: v
                                        for k, v in p.items()
                                        if k not in ("future", "expiry")
                                    },
                                },
                            )
                        )
                        yield encoded(
                            event(
                                "RUN_FINISHED",
                                threadId=thread,
                                runId=run,
                                outcome={
                                    "type": "interrupt",
                                    "interrupts": [
                                        {
                                            "id": p["id"],
                                            "reason": "tool_call",
                                            "toolCallId": p["toolCallId"],
                                            "message": "Approve " + p["name"],
                                            "responseSchema": {
                                                "type": "object",
                                                "properties": {
                                                    "approved": {"type": "boolean"}
                                                },
                                                "required": ["approved"],
                                            },
                                            "metadata": {
                                                "ag-ui:tool-execution": "server"
                                            },
                                        }
                                    ],
                                },
                            )
                        )
                        break
                    if kind == "_error":
                        yield encoded(event("RUN_ERROR", message=value["message"]))
                        break
                    if kind in ("_done", "_cancelled"):
                        yield encoded(
                            event(
                                "RUN_FINISHED",
                                threadId=thread,
                                runId=run,
                                outcome={
                                    "type": "cancelled"
                                    if kind == "_cancelled"
                                    else "success"
                                },
                            )
                        )
                        break
                    yield encoded(value)
            finally:
                session.streaming = False

        return StreamingResponse(stream(), media_type="text/event-stream")

    web = profiles.ROOT / "web" / "dist"
    if (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    @app.get("/")
    async def index():
        return HTMLResponse(
            (web / "index.html").read_text(encoding="utf-8")
            if (web / "index.html").is_file()
            else "Build the RemoteDeck web frontend first."
        )

    return app


def serve(args):
    try:
        import uvicorn
        import ag_ui  # noqa: F401
    except ImportError as error:
        raise ValueError(
            "Install optional UI dependencies: python -m pip install -r requirements-ui.txt"
        ) from error
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", args.port))
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        token = secrets.token_urlsafe(32)
        root = profiles.base() / "ui"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        gateway = Gateway(url, root / "history.sqlite3", token)
        gateway.default_profile = args.profile
        link = url + "/#token=" + token
        print("Open RemoteDeck:", link, flush=True)
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(gateway), host="127.0.0.1", port=port, access_log=False
            )
        )
        if not args.no_browser:

            def open_browser():
                for _ in range(100):
                    if server.started:
                        webbrowser.open(link)
                        return
                    time.sleep(0.1)

            threading.Thread(target=open_browser, daemon=True).start()
        server.run(sockets=[sock])
