"""The launcher's choice of match server host, and the Edgegap work behind it.

Four ways to name the match server (the Online tile; launcher.json keeps which):

* fly      an address typed under Match Server (a server on Fly.io, or anywhere): ``name.fly.dev``, port 2360
           when none is given;
* edgegap  the address of a match server running on Edgegap, ``<id>.pr.edgegap.net:31504``: Edgegap picks the
           port, so it is always given;
* lobby    a lobby (edgegap-kit's lobby.py) holds the Edgegap account: Host asks it to start a server near you,
           Join asks it where the running one is (and the host's room code). Players need only its address
           and the passphrase their friends chose;
* account  the player's own Edgegap account: Host starts a server on it (near this machine's public address),
           waits until it is ready and plays there; the launcher offers to stop it when it closes.

The lobby passphrase and the Edgegap API token are kept in the player's own config folder (edgegap.json,
readable only by them), never in the game folder, launcher.json, a log, the game's environment or an error
message. Nothing here ships with an address, a lobby or a token.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal

import edgegap

GAME = "goldeneye"                 # the game's name at a lobby
PROVIDERS = [("fly", "Fly.io", "A match server's address: on Fly.io, or anywhere"),
             ("edgegap", "Edgegap", "A running Edgegap server: its address and :port"),
             ("lobby", "Edgegap Lobby", "Your group's lobby starts the server. No account needed"),
             ("account", "Your Edgegap", "Hosting starts a server on your own Edgegap account")]
SHORT = {"fly": "Fly.io", "edgegap": "Edgegap", "lobby": "Lobby", "account": "My Edgegap"}
DEFAULT_APP, DEFAULT_VERSION = "goldeneye-uplink", "v1"      # as tools/netplay/edgegap.json registers them


def secrets_file() -> Path:
    """edgegap.json in the player's config folder (~/Library/Preferences, %LOCALAPPDATA%, ~/.config), beside the
    remembered game folder; GE007_LAUNCHER_SECRETS names another file (tests)."""
    override = os.environ.get("GE007_LAUNCHER_SECRETS", "").strip()
    if override:
        return Path(override)
    from PySide6.QtCore import QStandardPaths
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericConfigLocation) or str(Path.home())
    return Path(base) / "GoldenEye Launcher" / "edgegap.json"


def read_secrets() -> dict:
    try:
        got = json.loads(secrets_file().read_text(encoding="utf-8"))
        return {k: v for k, v in got.items() if k in ("passphrase", "token") and isinstance(v, str)} if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def write_secrets(secrets: dict) -> None:
    """Written whole, readable by this user only (0600 where the system has modes)."""
    path = secrets_file()
    keep = {k: v for k, v in secrets.items() if k in ("passphrase", "token") and v}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(keep, f)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def masked(secret: str) -> str:
    """How a passphrase or token shows on screen: its length in dots, and only a token's last four characters."""
    s = secret or ""
    if not s:
        return ""
    return "•" * min(len(s), 12) + (s[-4:] if len(s) >= 24 else "")


class Starter(QObject):
    """Gets a match server's address for Play, on a background thread.

    progress(sentence) while it works; ready(info) with info = {"host", "port", "address", "code", "location",
    "request_id", "how"}; failed(sentence). One job at a time; cancel() makes the waiting stop (a server already
    asked for keeps starting: the caller decides whether to stop it)."""
    progress = Signal(str)
    ready = Signal(dict)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancel = threading.Event()
        self.request_id = ""             # a deployment this job started on the player's own account

    def cancel(self):
        self._cancel.set()

    def _run(self, work):
        def go():
            try:
                info = work()
            except edgegap.EdgegapError as e:
                if not self._cancel.is_set():
                    self.failed.emit(str(e))
                return
            except Exception as e:                       # a bug: say so rather than hang on "starting"
                if not self._cancel.is_set():
                    self.failed.emit(f"Something went wrong: {type(e).__name__}.")
                return
            if not self._cancel.is_set():
                self.ready.emit(info)
        threading.Thread(target=go, name="edgegap-start", daemon=True).start()

    def lobby_host(self, url: str, passphrase: str, code: str = ""):
        """Ask the lobby for a server (it starts one near this player, or hands back the one running)."""
        def work():
            lobby = edgegap.Lobby(url, passphrase)
            self.progress.emit("Asking the lobby for a server")
            s = lobby.start(GAME, code=code)
            if s.get("status") != "ready":
                self.progress.emit("The lobby is starting a server near you")
            s = lobby.wait(GAME, timeout=600, every=2.0, cancelled=self._cancel.is_set)
            return self._from_lobby(s)
        self._run(work)

    def lobby_join(self, url: str, passphrase: str):
        """Ask the lobby where its running server is (waiting while it starts)."""
        def work():
            lobby = edgegap.Lobby(url, passphrase)
            self.progress.emit("Asking the lobby where the server is")
            s = lobby.session(GAME)
            if s is None:
                raise edgegap.EdgegapError("No server is running at the lobby yet. The host opens a room first.")
            if s.get("status") != "ready":
                self.progress.emit("The host's server is still starting")
                s = lobby.wait(GAME, timeout=600, every=2.0, cancelled=self._cancel.is_set)
            return self._from_lobby(s)
        self._run(work)

    @staticmethod
    def _from_lobby(s: dict) -> dict:
        host, port = edgegap.split_address(s["address"])
        return {"host": host, "port": port, "address": s["address"], "code": s.get("code") or "",
                "location": s.get("location") or "", "request_id": s.get("request_id") or "", "how": "lobby"}

    def account_host(self, token: str, app: str, version: str):
        """Start a server on the player's own Edgegap account, near this machine, and wait until it is ready."""
        def work():
            self.progress.emit("Finding your public address")
            ip = edgegap.public_ip()
            self.progress.emit("Asking Edgegap for a server near you")
            rid = edgegap.deploy(token, app, version, [ip], tags=["goldeneye", "launcher"])
            self.request_id = rid
            self.progress.emit("Edgegap is starting your server")
            st = edgegap.wait_ready(token, rid, timeout=600, every=3.0, cancelled=self._cancel.is_set)
            ep = edgegap.endpoint(st, "gameport")
            return {"host": ep["host"], "port": ep["port"], "address": ep["address"], "code": "",
                    "location": ep["location"], "request_id": rid, "how": "account"}
        self._run(work)


def stop_in_background(token: str, request_id: str, done=None):
    """Stop a deployment on the player's account without holding up the window; done(ok, sentence) after."""
    def go():
        try:
            text = edgegap.stop(token, request_id)
            ok = True
        except edgegap.EdgegapError as e:
            ok, text = False, str(e)
        if done:
            done(ok, text)
    threading.Thread(target=go, name="edgegap-stop", daemon=True).start()


def set_lobby_code(url: str, passphrase: str, code: str):
    """Hand the room's code to the lobby, so friends can join with nothing typed (best effort, in the background)."""
    def go():
        try:
            edgegap.Lobby(url, passphrase, timeout=10).set_code(GAME, code)
        except edgegap.EdgegapError:
            pass
    threading.Thread(target=go, name="edgegap-code", daemon=True).start()
