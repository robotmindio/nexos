import json
import os
from pathlib import Path
import socket
import struct
import time
import uuid


VERSION = "0.1.0"
MAX_FRAME = 1024 * 1024


class WorkspaceError(Exception):
    pass


def socket_directory():
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime or not Path(runtime).is_absolute():
        raise WorkspaceError("The desktop session has no XDG_RUNTIME_DIR.")
    return Path(runtime) / "nexos-workspaces"


def read_exact(connection, size, deadline):
    result = bytearray()
    while len(result) < size:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WorkspaceError("The message was not received before the deadline.")
        connection.settimeout(remaining)
        part = connection.recv(size - len(result))
        if not part:
            raise WorkspaceError("The connection closed before the message was complete.")
        result.extend(part)
    return result


def unique_object(entries):
    result = dict(entries)
    if len(result) != len(entries):
        raise WorkspaceError("The message contains duplicate fields.")
    return result


def invalid_number(value):
    raise WorkspaceError("Invalid number in the message.")


def receive(connection):
    deadline = time.monotonic() + (connection.gettimeout() or 15)
    size, = struct.unpack("!I", read_exact(connection, 4, deadline))
    if not 0 < size <= MAX_FRAME:
        raise WorkspaceError("The message exceeds the protocol size limit.")
    try:
        result = json.loads(read_exact(connection, size, deadline).decode("utf-8"), object_pairs_hook=unique_object,
                            parse_constant=invalid_number)
    except (ValueError, RecursionError) as error:
        raise WorkspaceError("The message is not valid JSON.") from error
    if not isinstance(result, dict):
        raise WorkspaceError("The message must be an object.")
    return result


def send(connection, message):
    payload = json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()
    if len(payload) > MAX_FRAME:
        raise WorkspaceError("The message exceeds the protocol size limit.")
    connection.sendall(struct.pack("!I", len(payload)) + payload)


def request(method, params=None, *, agent=False):
    if agent:
        endpoint = Path(os.environ.get("NEXOS_AGENT_SOCKET", "/run/nexos-agent.sock"))
        grant_path = Path(os.environ.get("NEXOS_AGENT_GRANT_FILE", "/run/nexos-agent-grant"))
        try:
            with grant_path.open(encoding="ascii") as source:
                grant = source.read(128).strip()
        except (OSError, ValueError) as error:
            raise WorkspaceError("This process has no delegated workspace grant.") from error
        params = {**(params or {}), "grant": grant}
    else:
        endpoint = socket_directory() / "control.sock"
    request_id = uuid.uuid4().hex
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(15)
        try:
            connection.connect(str(endpoint))
            send(connection, {"protocol_version": VERSION, "request_id": request_id,
                              "method": method, "params": params or {}})
            response = receive(connection)
        except OSError as error:
            raise WorkspaceError(f"The workspace service is unavailable: {error.strerror or error}.") from error
    if response.get("request_id") != request_id or response.get("protocol_version") != VERSION:
        raise WorkspaceError("The workspace service returned an incompatible response.")
    if "error" in response:
        raise WorkspaceError(response["error"]["message"])
    return response["result"]
