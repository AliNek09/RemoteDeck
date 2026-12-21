"""Public synchronous API shared by agent adapters."""

from types import SimpleNamespace
import os
from threading import RLock
from . import profiles, lifecycle, features, visual
from .connect import Device, KEY, discover


class RemoteDeck:
    def __init__(self, profile=None, ip=None):
        profile = profile or os.environ.get("DECK_BRIDGE_PROFILE", "default")
        self.profile = profile
        ip = ip or os.environ.get("DECK_BRIDGE_IP")
        state, self.settings = profiles.profile(profile)
        self.device = Device(
            discover(ip, state, self.settings),
            key=KEY if self.settings.get("legacy") else state / "identity",
            state=state,
            port=self.settings.get("port", 2022),
        )
        self.lock = RLock()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.device.close()

    def status(self):
        with self.lock:
            return self.device.rpc("status")

    def games(self):
        with self.lock:
            return self.device.rpc("games")

    def diagnose(self, target):
        with self.lock:
            return self.device.rpc("diagnostics", target=target)

    def observe(self, ocr=False):
        with self.lock:
            return visual.observe(self.device, ocr)

    def launch(self, appid, timeout=30):
        with self.lock:
            return lifecycle.launch(self.device, appid, timeout)

    def stop(self, appid, timeout=30):
        with self.lock:
            return lifecycle.stop(self.device, appid, True, timeout)

    def input(self, cmd, appid, snapshot, **kwargs):
        with self.lock:
            return visual.act(
                self.device,
                SimpleNamespace(
                    cmd=cmd,
                    appid=appid,
                    snapshot=snapshot,
                    observe=True,
                    hold_ms=0,
                    **kwargs,
                ),
            )

    def saves(self, action, identifier, apply=False):
        with self.lock:
            return features.saves(
                self.device,
                self.settings,
                SimpleNamespace(
                    action=action, identifier=identifier, apply=apply, to=None
                ),
            )

    def benchmark(self, action, identifier):
        with self.lock:
            return features.benchmark(
                self.device, SimpleNamespace(action=action, identifier=identifier)
            )

    def mods(
        self,
        appid,
        path,
        source,
        version,
        build,
        apply=False,
        review=False,
        approved=None,
    ):
        from .ops import mod_plan

        with self.lock:
            return mod_plan(
                self.device,
                SimpleNamespace(
                    appid=appid,
                    local=path,
                    source=source,
                    version=version,
                    build=build,
                    apply=apply,
                    review=review,
                    approved=approved,
                ),
            )
