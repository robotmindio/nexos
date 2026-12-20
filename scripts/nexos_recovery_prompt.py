"""Interactive input for the same recovery connection used by Plasma."""

import getpass
import sys


def ask(label):
    print(f"{label} ", end="", file=sys.stderr, flush=True)
    response = sys.stdin.readline()
    if not response:
        raise EOFError
    return response.strip()


def connection():
    repository = ask("Backup folder or S3 address (s3:https://host/bucket/path)")
    options = {"repository": repository, "password": getpass.getpass("Backup password ")}
    if repository.startswith("s3:"):
        options["accessKey"] = ask("S3 access key ID")
        options["secretKey"] = getpass.getpass("S3 secret access key ")
        token = getpass.getpass("S3 session token (Enter to skip) ")
        if token:
            options["sessionToken"] = token
    return options


def configuration():
    options = connection()
    print("Enter an optional home-relative file or folder per line. Finish with Enter.", file=sys.stderr)
    include = []
    while path := ask("Include"):
        include.append(path)
    options["include"] = include
    repository = ask("Private GitHub repository owner/name (Enter to skip)")
    if repository:
        options["githubRepository"] = repository
        options["githubToken"] = getpass.getpass("GitHub access token ")
    return options
