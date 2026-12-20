import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid

from .protocol import WorkspaceError, request, socket_directory
from .store import CHUNK, GRANT_SECONDS


NIX_STORE = Path("/nix/store")
SYSTEM_TREES = ("/usr/bin", "/usr/lib", "/usr/lib64", "/lib", "/lib64", "/bin")


def command(name):
    executable = shutil.which(name)
    if executable is None:
        raise WorkspaceError(f"The required application is unavailable: {name}.")
    return executable


def launch(arguments):
    process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        status = process.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        return
    if status:
        raise WorkspaceError(f"{Path(arguments[0]).name} could not open the requested item (exit {status}).")


def open_document(item):
    path = Path(item["path"])
    info = path.lstat()
    suffix = path.suffix.casefold()
    if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o111
            or suffix in {".desktop", ".appimage", ".exe", ".sh", ".run", ".bin"}):
        raise WorkspaceError("Only ordinary, non-executable documents can be opened from Workspaces.")
    anchor = item.get("anchor") or {}
    okular = shutil.which("okular")
    if anchor.get("kind") == "pdf-page" and suffix == ".pdf" and okular:
        launch([okular, "--page", str(anchor["page"]), str(path)])
    else:
        launch([command("xdg-open"), str(path)])
    return item


def nix_closure(paths):
    roots = {NIX_STORE / path.relative_to(NIX_STORE).parts[0] for path in paths if path.is_relative_to(NIX_STORE)}
    if not roots:
        return []
    result = subprocess.run([command("nix-store"), "--query", "--requisites", *sorted(roots)],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
    closure = {Path(entry) for entry in result.stdout.splitlines()}
    if result.returncode or not roots <= closure or any(path.parent != NIX_STORE or not path.exists() for path in closure):
        raise WorkspaceError("The agent's Nix dependencies could not be resolved for isolation.")
    return sorted(closure)


def sandbox_arguments(executable):
    mounts = [argument for path in SYSTEM_TREES if os.path.isdir(path) for argument in ("--ro-bind", path, path)]
    program = Path(executable).resolve(strict=True)
    module = Path(__file__).resolve().parent
    roots = [program, module, Path(sys.executable).resolve()]
    binaries = ["/usr/bin", "/bin", str(Path(sys.executable).resolve().parent)]
    installed_cli = shutil.which("nexos-workspaces")
    if installed_cli:
        package_bin = Path(installed_cli).resolve().parent
        if package_bin.is_relative_to(NIX_STORE):
            binaries.insert(0, str(package_bin))
            roots.append(package_bin)
    for dependency in nix_closure(roots):
        mounts.extend(("--ro-bind", str(dependency), str(dependency)))
    if not (program.is_relative_to(NIX_STORE) or any(program.is_relative_to(root) for root in SYSTEM_TREES)):
        mounts.extend(("--ro-bind", str(program), "/run/user-agent"))
        program = Path("/run/user-agent")
    path = ":".join(binaries)
    agent_socket = str(socket_directory() / "agent.sock")
    prefix = [command("bwrap"), "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", *mounts,
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--dir", "/work", "--chdir", "/work",
            "--ro-bind", str(module), "/run/nexos-runtime/workspace_runtime",
            "--ro-bind", agent_socket, "/run/nexos-agent.sock",
            "--setenv", "PYTHONPATH", "/run/nexos-runtime", "--setenv", "PYTHONNOUSERSITE", "1",
            "--setenv", "NEXOS_AGENT_SOCKET", "/run/nexos-agent.sock",
            "--setenv", "HOME", "/work", "--setenv", "PATH", path, "--setenv", "LANG", "C.UTF-8"]
    return prefix, program


def run_agent(task, arguments):
    if arguments[:1] == ["--"]:
        arguments = arguments[1:]
    if not arguments:
        raise WorkspaceError("Specify the local agent executable after the task ID.")
    executable = command(arguments[0])
    prefix, program = sandbox_arguments(executable)
    issued = request("tasks.start", {"task": task})
    grant = issued["grant"]
    try:
        with tempfile.TemporaryFile() as secret:
            secret.write(grant.encode("ascii"))
            secret.seek(0)
            fd = secret.fileno()
            result = subprocess.run([*prefix, "--perms", "0400", "--ro-bind-data", str(fd), "/run/nexos-agent-grant",
                                     "--", str(program), *arguments[1:]], pass_fds=(fd,),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=GRANT_SECONDS, check=False)
            if result.returncode:
                print(f"nexos-workspaces: isolated agent exited with status {result.returncode}.", file=sys.stderr)
            return result.returncode
    finally:
        try:
            request("tasks.sessionEnded", {"task": task, "grant": grant})
        except WorkspaceError as error:
            print(f"nexos-workspaces: {error}", file=sys.stderr)


def agent_action(args):
    if args.agent_command == "context":
        return request("agent.context", agent=True)
    if args.agent_command == "read":
        offset = 0
        while True:
            result = request("agent.read", {"identifier": args.identifier, "offset": offset}, agent=True)
            data = base64.b64decode(result["data"], validate=True)
            sys.stdout.buffer.write(data)
            offset += len(data)
            if offset >= result["size"]:
                break
            if not data:
                raise WorkspaceError("The input ended before the declared size.")
        return None
    if args.agent_command == "submit":
        data = sys.stdin.buffer.read(CHUNK + 1)
        if len(data) > CHUNK:
            raise WorkspaceError("The result exceeds the submission size limit.")
        return request("agent.submit", {"name": args.name, "data": base64.b64encode(data).decode(),
                                        "key": args.key or uuid.uuid4().hex}, agent=True)
    return request("agent.finish", agent=True)


def pages(method, params=None):
    offset = 0
    while True:
        page = request(method, {**(params or {}), "offset": offset})
        following = page.pop("next_offset")
        yield page
        if following is None:
            return
        if type(following) is not int or following <= offset:
            raise WorkspaceError("The workspace service returned an invalid page.")
        offset = following


def listing():
    listing_pages = pages("workspaces.list")
    result = next(listing_pages)
    groups = {group["id"]: group for group in result["groups"]}
    for page in listing_pages:
        for group in page["groups"]:
            if group["id"] in groups:
                old = groups[group["id"]]["items"]
                seen = {item["id"] for item in old}
                old.extend(item for item in group["items"] if item["id"] not in seen)
            else:
                groups[group["id"]] = group
    result["groups"] = list(groups.values())
    return result


def task_history(task):
    task_pages = pages("tasks.get", {"task": task})
    result = next(task_pages)
    for page in task_pages:
        if (page["generation"], page["status"], page["review_revision"]) != (
                result["generation"], result["status"], result["review_revision"]):
            raise WorkspaceError("The task changed while its history was loading. Open the current review again.")
        result["results"].extend(page["results"])
    return result


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Return to local desktop work and manage scoped agent tasks.")
    verbs = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "pause", "resume", "clear", "backups"):
        verbs.add_parser(name)
    for name in ("open", "forget"):
        verbs.add_parser(name).add_argument("identifier")
    delegate = verbs.add_parser("delegate")
    delegate.add_argument("workspace")
    delegate.add_argument("--objective", required=True)
    delegate.add_argument("--input", dest="inputs", action="append", required=True)
    for name in ("task", "pause-task", "revoke-task", "forget-task"):
        verbs.add_parser(name).add_argument("task")
    accept = verbs.add_parser("accept-task")
    accept.add_argument("task")
    accept.add_argument("--review", dest="expected_review", required=True)
    resume = verbs.add_parser("resume-task")
    resume.add_argument("task")
    resume.add_argument("--objective")
    output = verbs.add_parser("open-result")
    output.add_argument("task")
    output.add_argument("result")
    run = verbs.add_parser("run-agent")
    run.add_argument("task")
    run.add_argument("arguments", nargs=argparse.REMAINDER)
    agent = verbs.add_parser("agent").add_subparsers(dest="agent_command", required=True)
    agent.add_parser("context")
    agent.add_parser("read").add_argument("identifier")
    result = agent.add_parser("submit")
    result.add_argument("name")
    result.add_argument("--key")
    agent.add_parser("finish")
    return parser.parse_args(argv)


def main(argv):
    args = parse_args(argv)
    if args.command == "run-agent":
        return run_agent(args.task, args.arguments)
    if args.command == "agent":
        result = agent_action(args)
    elif args.command == "open":
        result = open_document(request("resources.inspect", {"identifier": args.identifier}))
    elif args.command == "open-result":
        result = open_document(request("results.materialize", {"task": args.task, "result": args.result}))
    elif args.command == "list":
        result = listing()
    elif args.command == "task":
        result = task_history(args.task)
    elif args.command == "backups":
        if not request("backups.status")["available"]:
            raise WorkspaceError("Backups is available in the installed NexOS desktop.")
        launch([command("kcmshell6"), "kcm_nexos"])
        result = {"launch_requested": "NexOS Settings"}
    elif args.command == "delegate":
        result = request("tasks.create", {"workspace": args.workspace, "objective": args.objective,
                                          "identifiers": args.inputs})
    else:
        methods = {"pause": "continuity.pause", "resume": "continuity.resume",
                   "forget": "continuity.forget", "clear": "continuity.clear",
                   "pause-task": "tasks.pause", "resume-task": "tasks.resume", "revoke-task": "tasks.revoke",
                   "accept-task": "tasks.accept", "forget-task": "tasks.forget"}
        params = {key: value for key, value in vars(args).items() if key != "command"}
        result = request(methods[args.command], params)
    if result is not None:
        json.dump(result, sys.stdout)
        print()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (WorkspaceError, OSError, subprocess.TimeoutExpired) as error:
        print(f"nexos-workspaces: {error}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
