import fcntl
import os
import selectors
import signal
import socket
import sqlite3
import struct
import sys

from .protocol import VERSION, WorkspaceError, receive, send, socket_directory
from .store import Store, xdg_directory


def owner_methods(store):
    return {
        "workspaces.list": store.list,
        "backups.status": lambda: {"available": os.environ.get("NEXOS_WORKSPACES_BACKUPS") == "1"},
        "resources.inspect": store.open_item,
        "continuity.forget": store.forget,
        "continuity.clear": store.clear,
        "continuity.pause": lambda: store.set_paused(True),
        "continuity.resume": lambda: store.set_paused(False),
        "tasks.create": store.create_task,
        "tasks.get": store.task,
        "tasks.start": store.issue,
        "tasks.pause": store.stop,
        "tasks.revoke": lambda task: store.stop(task, revoke=True),
        "tasks.resume": store.resume,
        "tasks.accept": store.accept,
        "tasks.forget": store.forget_task,
        "tasks.sessionEnded": store.end_session,
        "results.materialize": store.result,
    }


def agent_methods(store):
    return {"agent.context": store.agent_context, "agent.read": store.agent_read,
            "agent.submit": store.agent_submit, "agent.finish": store.agent_finish}


def handle(connection, store, agent):
    response = {"protocol_version": VERSION, "request_id": None}
    connection.settimeout(2)
    try:
        _, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != os.getuid():
            raise WorkspaceError("This socket is private to the desktop account.")
        message = receive(connection)
        if set(message) != {"protocol_version", "request_id", "method", "params"}:
            raise WorkspaceError("Malformed request envelope.")
        request_id = message["request_id"]
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 96:
            raise WorkspaceError("Invalid request identity.")
        response["request_id"] = request_id
        if message["protocol_version"] != VERSION:
            raise WorkspaceError("Unsupported workspace protocol version.")
        method, params = message["method"], message["params"]
        if not isinstance(method, str) or not isinstance(params, dict):
            raise WorkspaceError("Invalid request parameters.")
        if method == "session.hello" and not agent and not params:
            response["result"] = {"workspace_api": VERSION, "mode": "local"}
        else:
            methods = agent_methods(store) if agent else owner_methods(store)
            if method not in methods:
                raise WorkspaceError("Operation is unavailable on this connection.")
            if agent:
                row = store.agent_task(params.pop("grant", None))
                response["result"] = methods[method](row, **params)
            else:
                response["result"] = methods[method](**params)
    except WorkspaceError as error:
        response["error"] = {"code": "workspace_error", "message": str(error)}
    except (TypeError, ValueError, OverflowError, UnicodeError):
        response["error"] = {"code": "invalid_arguments", "message": "Invalid arguments for this operation."}
    except (OSError, sqlite3.Error):
        response["error"] = {"code": "unavailable", "message": "The operation could not be completed on local storage."}
    try:
        send(connection, response)
    except WorkspaceError as error:
        try:
            send(connection, {"protocol_version": VERSION, "request_id": response["request_id"],
                              "error": {"code": "response_limit", "message": str(error)}})
        except OSError:
            pass
    except OSError:
        pass


def run():
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise WorkspaceError("Start workspace continuity as the ordinary desktop account.")
    os.umask(0o077)
    directory = socket_directory()
    directory.mkdir(mode=0o700, exist_ok=True)
    with open(directory / "lock", "a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise WorkspaceError("The workspace service is already running.") from error
        store = Store(xdg_directory("XDG_STATE_HOME", ".local/state") / "nexos" / "workspaces")
        running = True

        def stop(_signal, _frame):
            nonlocal running
            running = False

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        owned = []
        try:
            with selectors.DefaultSelector() as selector:
                for name in ("control", "agent"):
                    endpoint = directory / f"{name}.sock"
                    endpoint.unlink(missing_ok=True)
                    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    owned.append((endpoint, listener))
                    listener.bind(str(endpoint))
                    listener.listen(12)
                    selector.register(listener, selectors.EVENT_READ, name == "agent")
                while running:
                    for event, _ in selector.select(timeout=1):
                        connection, _ = event.fileobj.accept()
                        with connection:
                            handle(connection, store, event.data)
                    try:
                        store.refresh()
                    except (sqlite3.Error, OSError):
                        store.source_status = "unavailable"
        finally:
            for endpoint, listener in owned:
                listener.close()
                endpoint.unlink(missing_ok=True)
            store.db.close()


if __name__ == "__main__":
    try:
        run()
    except (WorkspaceError, OSError, sqlite3.Error) as error:
        print(f"nexosd: {error}", file=sys.stderr)
        sys.exit(1)
