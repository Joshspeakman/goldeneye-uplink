"""The launcher's network side: match server addresses, invites, the lobby connection and the server check.

Nothing here changes what goes over the wire: the lobby is ge7server's (``GE7L`` then JSON lines), and the
check is the game's own first message (``HELLO``, the protocol number, a token no room has), which a match
server of the same protocol answers with "no such token" and one of another protocol with "wrong version".
"""
from __future__ import annotations

import json
import os
import re
import socket
import struct
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QAbstractSocket, QTcpSocket

import ge7server

PORT = 2360
# No match server is built in: players add their own (or a friend's) in the launcher. A development or test build
# can name one: GE007_DEFAULT_SERVER, or the launcher's data/default-server.txt (set_default), kept out of the repository.
DEFAULT_SERVER = None
CONNECT_TIMEOUT_MS = 8000

_HOST = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")


def parse_server(text: str) -> tuple[str, int]:
    """A match server from what a person typed or pasted: ``host``, ``host:port``, ``[v6]:port``, or a URL
    such as ``https://myserver.fly.dev/``. Port 2360 when none is given. Empty means this build's test server (only development builds have one).
    Raises ValueError with a sentence for the player."""
    s = (text or "").strip().strip("<>\"' ")
    if not s:
        if DEFAULT_SERVER is None:
            raise ValueError("Type a match server's address: your own, or the one your friends use.")
        return DEFAULT_SERVER
    s = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", s)        # https://, tcp://, ...
    s = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if "@" in s:                                               # user@host from a pasted URL
        s = s.rsplit("@", 1)[1]
    port = PORT
    if s.startswith("["):                                      # [IPv6]:port
        host, _, rest = s[1:].partition("]")
        if rest.startswith(":"):
            port = _port(rest[1:])
    elif s.count(":") == 1:
        host, _, p = s.partition(":")
        port = _port(p)
    else:
        host = s                                               # a bare IPv6 address, or a name
    host = host.strip().rstrip(".")
    if not host:
        raise ValueError("Type the server's address, for example myserver.fly.dev.")
    if ":" in host:
        try:
            socket.inet_pton(socket.AF_INET6, host)
        except OSError:
            raise ValueError(f"“{text.strip()}” isn't an address.") from None
    elif not _HOST.match(host):
        raise ValueError(f"“{text.strip()}” isn't an address. Type a name such as myserver.fly.dev, "
                         "or an address such as 203.0.113.7.")
    return host.lower(), port


def _port(p: str) -> int:
    if not p.strip().isdigit() or not 1 <= int(p) <= 65535:
        raise ValueError(f"“{p}” isn't a port number (1 to 65535).")
    return int(p)


def show_server(addr: tuple[str, int]) -> str:
    """How a server is written for people: the port only when it isn't 2360."""
    host, port = addr
    h = f"[{host}]" if ":" in host else host
    return h if port == PORT else f"{h}:{port}"


def save_server(addr: tuple[str, int]) -> str:
    """How launcher.json keeps it (``relay``): always host:port, which every launcher version reads."""
    host, port = addr
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def is_default(addr) -> bool:
    return addr is not None and DEFAULT_SERVER is not None and tuple(addr) == DEFAULT_SERVER


def set_default(text: str) -> bool:
    """A development or test build's own match server (from GE007_DEFAULT_SERVER or data/default-server.txt)."""
    global DEFAULT_SERVER
    try:
        DEFAULT_SERVER = parse_server(text) if (text or "").strip() else None
    except ValueError:
        DEFAULT_SERVER = None
    return DEFAULT_SERVER is not None


def invite(code: str, server: tuple[str, int]) -> str:
    """What a host hands out: the room code, and the server (unless it is this build's test server)."""
    shown = ge7server.show_code(code)
    return shown if is_default(server) else f"{shown} @ {show_server(server)}"


def looks_like_address(text: str) -> bool:
    t = text.strip()
    return "." in t or ":" in t or t.lower() == "localhost" or t.startswith("[")


def parse_join(text: str, my_server: tuple[str, int]):
    """What the Join field holds, as (kind, code, server): ("room", code, server) for a room code, with the
    server named after an @ or else the player's own server setting; ("lan", "", address) for a host's
    address on the local network. Raises ValueError with a sentence for the player."""
    t = (text or "").strip()
    if not t:
        raise ValueError("Type the host's room code, or their address on your network.")
    if "@" in t:
        left, _, right = t.partition("@")
        code = ge7server.clean_code(left)
        if len(code) != ge7server.CODE_LEN:
            raise ValueError("Before the @ goes the room code: six letters and digits, like K7Q-M4X.")
        if not right.strip():
            raise ValueError("After the @ goes the server's name, for example K7Q-M4X @ myserver.fly.dev.")
        return "room", code, parse_server(right)
    if looks_like_address(t):
        return "lan", "", parse_server(t)
    code = ge7server.clean_code(t)
    if len(code) == ge7server.CODE_LEN and len(re.sub(r"[\s-]", "", t)) == ge7server.CODE_LEN:
        if my_server is None:
            raise ValueError("Which match server is the room on? Pick it under Match Server, or paste the host's "
                             "whole invite (K7Q-M4X @ their server).")
        return "room", code, my_server
    raise ValueError("A room code has six letters and digits, like K7Q-M4X (never O, 0, I or 1). "
                     "A host on your network has an address such as 192.168.1.20.")


def socket_problem(err, addr, detail: str = "") -> str:
    """A socket error as a sentence about the server it was for. (macOS reports a refused connection as
    "connected", then a network error whose text says refused: `detail` is that text.)"""
    where = show_server(addr)
    E = QAbstractSocket.SocketError
    d = detail.lower()
    if "refused" in d:
        err = E.ConnectionRefusedError
    elif "timed out" in d:
        err = E.SocketTimeoutError
    elif "unreachable" in d:
        return f"{where} can't be reached from this network."
    if err == E.HostNotFoundError:
        return f"No server answers to the name {addr[0]}. Check the spelling."
    if err == E.ConnectionRefusedError:
        return f"{where} is there, but no match server is listening on port {addr[1]}."
    if err in (E.SocketTimeoutError, E.NetworkError):
        return f"{where} didn't answer. It may be stopped, or a firewall is in the way."
    if err == E.RemoteHostClosedError:
        return f"{where} closed the connection."
    return f"Couldn't reach {where}."


def connect_ipv4_first(sock: QTcpSocket, addr: tuple[str, int], tried: list):
    """IPv4 first (the match servers and every local network have it; and macOS reports a refused IPv6 attempt
    as connected, so Qt never falls back by itself); any address when the name has no IPv4 one."""
    any_ip = bool(tried)
    tried.append(1)
    proto = QAbstractSocket.NetworkLayerProtocol
    host = addr[0]
    if ":" in host:
        any_ip = True                        # an IPv6 address as typed
    sock.connectToHost(host, addr[1], QTcpSocket.OpenModeFlag.ReadWrite,
                       proto.AnyIPProtocol if any_ip else proto.IPv4Protocol)


def retry_without_ipv4(sock: QTcpSocket, err, tried: list) -> bool:
    return err == QAbstractSocket.SocketError.HostNotFoundError and len(tried) == 1


class ServerProbe(QObject):
    """Asks a match server whether it is there and speaks this protocol, and times the round trip.

    finished(ok, sentence, round_trip_ms or -1)."""
    finished = Signal(bool, str, float)

    def __init__(self, addr: tuple[str, int], parent=None):
        super().__init__(parent)
        self.addr = addr
        self.sock = QTcpSocket(self)
        self.sock.setSocketOption(QAbstractSocket.SocketOption.LowDelayOption, 1)
        self.sock.connected.connect(self._connected)
        self.sock.readyRead.connect(self._read)
        self.sock.errorOccurred.connect(self._error)
        self.sock.disconnected.connect(self._closed)
        self.timer = QTimer(self, singleShot=True, interval=CONNECT_TIMEOUT_MS)
        self.timer.timeout.connect(lambda: self._done(False, f"{show_server(self.addr)} didn't answer in time."))
        self.done = False
        self.sent = 0.0
        self.tried = []

    def start(self):
        self.timer.start()
        connect_ipv4_first(self.sock, self.addr, self.tried)

    def _connected(self):
        # one turn of the event loop first: macOS reports a refused connection as connected, then the refusal
        QTimer.singleShot(30, self._send_hello)

    def _send_hello(self):
        if self.done or self.sock.state() != QAbstractSocket.SocketState.ConnectedState:
            return
        # the game's first message: type, magic, protocol, a token no room has
        hello = bytes([ge7server.HELLO]) + ge7server.MAGIC + struct.pack("<H", ge7server.PROTO) + b"\0" * 16
        self.sent = time.perf_counter()
        self.sock.write(hello)
        self.sock.flush()

    def _read(self):
        data = bytes(self.sock.readAll())
        ms = (time.perf_counter() - self.sent) * 1000.0
        if len(data) >= 2 and data[0] == ge7server.REFUSE:
            if data[1] == 2:
                self._done(True, f"{show_server(self.addr)} is ready: {ms:.0f} ms there and back.", ms)
            else:
                self._done(False, f"{show_server(self.addr)} runs a different version of network play. "
                                  "Both have to be the same release.", ms)
        else:
            self._done(False, f"{show_server(self.addr)} answered, but it isn't a GoldenEye match server.")

    def _closed(self):
        err = self.sock.error()
        if err not in (QAbstractSocket.SocketError.RemoteHostClosedError, QAbstractSocket.SocketError.UnknownSocketError):
            return self._done(False, socket_problem(err, self.addr, self.sock.errorString()))
        if self.sent:
            self._done(False, f"{show_server(self.addr)} answered, but it isn't a GoldenEye match server.")

    def _error(self, err):
        if retry_without_ipv4(self.sock, err, self.tried):
            self.sock.abort()
            return connect_ipv4_first(self.sock, self.addr, self.tried)
        if err == QAbstractSocket.SocketError.RemoteHostClosedError and self.sent:
            return self._closed()
        self._done(False, socket_problem(err, self.addr, self.sock.errorString()))

    def _done(self, ok, text, ms=-1.0):
        if self.done:
            return
        self.done = True
        self.timer.stop()
        try:
            self.sock.errorOccurred.disconnect()
            self.sock.disconnected.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.sock.abort()
        self.finished.emit(ok, text, ms)
        self.deleteLater()


class LobbyLink(QObject):
    """The launcher's connection to a match server's lobby: one JSON object per line each way. Every ping is
    answered at once (the lobby drops a launcher that stops answering, also while its game runs)."""
    message = Signal(dict)
    lost = Signal(str)

    def __init__(self, addr: tuple[str, int], parent=None):
        super().__init__(parent)
        self.addr = addr
        self.sock = QTcpSocket(self)
        self.sock.setSocketOption(QAbstractSocket.SocketOption.LowDelayOption, 1)
        self.sock.setSocketOption(QAbstractSocket.SocketOption.KeepAliveOption, 1)
        self.sock.connected.connect(self._connected)
        self.sock.readyRead.connect(self._read)
        self.sock.disconnected.connect(self._disconnected)
        self.sock.errorOccurred.connect(self._error)
        self.timer = QTimer(self, singleShot=True, interval=CONNECT_TIMEOUT_MS)
        self.timer.timeout.connect(lambda: self._lost(f"{show_server(self.addr)} didn't answer in time."))
        self.buf = b""
        self.first = None
        self.open = False
        self.heard = False
        self.closed = False
        self.tried = []

    def connect_to(self, first: dict):
        self.first = first
        self.timer.start()
        connect_ipv4_first(self.sock, self.addr, self.tried)

    def _connected(self):
        QTimer.singleShot(30, self._hello)       # see ServerProbe._connected

    def _hello(self):
        if self.closed or self.sock.state() != QAbstractSocket.SocketState.ConnectedState:
            return
        self.open = True
        self.timer.stop()
        self.sock.write(ge7server.LOBBY_HELLO)
        self.send(self.first)

    def _drain(self) -> bool:
        """Read what the server sent before it closed (a refusal says why); True when that settled it."""
        if self.sock.bytesAvailable():
            self._read()
        return self.closed

    def _error(self, err):
        if not self.open and retry_without_ipv4(self.sock, err, self.tried):
            self.sock.abort()
            return connect_ipv4_first(self.sock, self.addr, self.tried)
        if self._drain():
            return
        if not self.open or not self.heard:
            self._lost(socket_problem(err, self.addr, self.sock.errorString()))

    def _disconnected(self):
        if self._drain():
            return
        if self.heard:
            self._lost("The connection to the server was lost.")
        else:
            self._lost(socket_problem(self.sock.error(), self.addr, self.sock.errorString()))

    def _lost(self, why):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.lost.emit(why)

    def send(self, msg: dict):
        if self.sock.state() == QAbstractSocket.SocketState.ConnectedState:
            self.sock.write((json.dumps(msg, separators=(",", ":")) + "\n").encode())
            self.sock.flush()

    def _read(self):
        self.buf += bytes(self.sock.readAll())
        self.heard = True
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if msg.get("t") == "ping":
                self.send({"t": "pong", "id": msg.get("id")})
            else:
                self.message.emit(msg)

    def close(self):
        self.closed = True
        self.timer.stop()
        try:
            self.sock.disconnected.disconnect()
            self.sock.errorOccurred.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.send({"t": "leave"})
        self.sock.flush()
        self.sock.disconnectFromHost()
        self.deleteLater()


def lan_addresses() -> list[str]:
    found = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))            # no packet is sent; this only picks the outgoing interface
        found.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in found and not ip.startswith("127."):
                found.append(ip)
    except OSError:
        pass
    return found


set_default(os.environ.get("GE007_DEFAULT_SERVER", ""))      # a development or test build's own server
