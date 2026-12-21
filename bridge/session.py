"""Versioned zipapp deployment and lazy SSH session."""

import hashlib
import io
import os
import queue
import shlex
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path, PurePosixPath
from .protocol import receive, send


class RemoteError(ValueError):
    pass


def runtime_bytes():
    out = io.BytesIO()
    root = Path(__file__).resolve().parent
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in (
            "worker",
            "protocol",
            "display",
            "runtime",
            "benchmark_runtime",
            "metrics",
        ):
            archive.writestr(
                zipfile.ZipInfo(f"bridge/{name}.py"), (root / f"{name}.py").read_bytes()
            )
        archive.writestr(
            zipfile.ZipInfo("bridge/__init__.py"), (root / "__init__.py").read_bytes()
        )
        archive.writestr(
            zipfile.ZipInfo("__main__.py"),
            "from bridge.runtime import serve\nserve()\n",
        )
    return out.getvalue()


class Session:
    def __init__(self, dev):
        self.dev = dev
        self.process = None
        self.responses = queue.Queue()
        self.sequence = 0
        self.exit_code = None

    def _start(self):
        data = runtime_bytes()
        digest = hashlib.sha256(data).hexdigest()
        remote = f"/home/deck/.local/share/remotedeck/runtime/{digest}.pyz"
        try:
            self._connect(remote, digest)
            return
        except RemoteError:
            if self.exit_code != 44:
                raise
        self.dev.run(["mkdir", "-p", "-m", "700", str(PurePosixPath(remote).parent)])
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "runtime.pyz"
            file.write_bytes(data)
            stage = remote + "." + os.urandom(8).hex() + ".part"
            self.dev.transfer(file, stage)
            install = "import hashlib,os,pathlib,sys; p=pathlib.Path(sys.argv[1]); sys.exit(45) if hashlib.sha256(p.read_bytes()).hexdigest()!=sys.argv[3] else None; os.chmod(p,0o600); os.replace(p,sys.argv[2])"
            self.dev.run(["python3", "-c", install, stage, remote, digest])
        self._connect(remote, digest)

    def _connect(self, remote, digest):
        code = "import hashlib,os,pathlib,sys; p=pathlib.Path(sys.argv[1]); sys.exit(44) if not p.is_file() or p.is_symlink() or hashlib.sha256(p.read_bytes()).hexdigest()!=sys.argv[2] else os.execv(sys.executable,[sys.executable,str(p)])"
        command = 'export XDG_RUNTIME_DIR="/run/user/$(id -u)" && exec ' + shlex.join(
            ["python3", "-c", code, remote, digest]
        )
        self.process = subprocess.Popen(
            ["ssh", *self.dev.options(), "-T", self.dev.host, command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        responses = self.responses = queue.Queue()
        process = self.process

        def reader():
            try:
                while True:
                    responses.put(receive(process.stdout))
            except (EOFError, ValueError, OSError) as error:
                responses.put(error)

        threading.Thread(target=reader, daemon=True).start()
        meta, _ = self._request("hello", {})
        if meta.get("protocol") != 1:
            self.close()
            raise RemoteError("Incompatible runtime protocol")

    def _request(self, method, params, timeout=45):
        self.sequence += 1
        try:
            send(
                self.process.stdin,
                {"id": self.sequence, "method": method, "params": params},
            )
            value = self.responses.get(timeout=timeout)
            if isinstance(value, Exception):
                raise value
            header, body = value
            if header.get("id") != self.sequence:
                raise ValueError("Mismatched response")
        except (OSError, EOFError, ValueError, queue.Empty) as error:
            self.close()
            raise RemoteError(
                "Connection interrupted; operation outcome may be unknown"
            ) from error
        if not header["ok"]:
            raise RemoteError(header["error"]["message"])
        return header["result"], body

    def call(self, method, params):
        if self.process is None or self.process.poll() is not None:
            self.close()
            self._start()
        timeout = max(45, int(params.get("seconds", params.get("timeout", 0))) + 15)
        return self._request(method, params, timeout)

    def close(self):
        if self.process:
            try:
                self.process.stdin.close()
            except OSError:
                pass
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=5)
            self.exit_code = self.process.returncode
            self.process.stdout.close()
            self.process = None
