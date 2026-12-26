#!/usr/bin/env python3
"""Actualiza y publica en stable los paquetes de los equipos con NexOS.

Uso (sin argumentos):
  ./actualizar_nexos.sh

El launcher proporciona Git y Python desde el Nixpkgs fijado.
También se puede ejecutar con python3 actualizar_nexos.py si ya están disponibles.

Localiza robotmindio/nexos por su remoto origin o clona explícitamente stable
en ~/nexos. Si esa carpeta está ocupada, utiliza su carpeta privada de datos.
Una ejecución interrumpida se reanuda si stable no cambió. Si stable avanzó,
se conserva la candidata anterior y se prepara una nueva desde stable.

Requiere Git con acceso de escritura al repositorio, Python 3.10+ y Nix con
acceso a red. Los paquetes provienen de nixos-unstable. Un workflow de GitHub
Actions valida la candidata, prepara Cachix y verifica un cliente limpio antes
de publicar el commit comprobado en stable. No compila localmente los paquetes. Cada equipo
inscrito aplica los paquetes con su actualizador habitual y conserva su
stateVersion. Conserva la candidata al fallar,
en una carpeta <nombre-del-repo>-updates junto al repositorio original.
Las candidatas de otras ramas se conservan y se comienza otra desde stable.
"""

import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


NIX = ["nix", "--extra-experimental-features", "nix-command flakes"]
REPOSITORY_URL = "https://github.com/robotmindio/nexos.git"
TARGET_BRANCH = "stable"
NIXPKGS_CHANNEL = "nixos-unstable"
AMO = "https://addons.mozilla.org/api/v5/addons/addon/ublock-origin/"
DOTFILES = "https://github.com/robotmindio/nes-dotfiles.git"
PCI_ID = re.compile(r"[0-9a-f]{4}(?::[0-9a-f]{4}:[0-9a-f]{4})?")


class UpdateError(Exception):
    pass


class GraphicsBlocked(UpdateError):
    pass


def run(args, cwd, *, capture=False):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(args, cwd=cwd, env=env, check=True, text=True,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else None


def git_probe(root, *args):
    result = subprocess.run(["git", "-C", str(root), *args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return result.stdout.strip() if result.returncode == 0 else None


def is_nexos_url(url):
    if re.fullmatch(r"git@github\.com:robotmindio/nexos(?:\.git)?/?", url, re.IGNORECASE):
        return True
    parsed = urlsplit(url)
    return (parsed.scheme in ("https", "ssh", "git")
            and parsed.hostname is not None and parsed.hostname.lower() == "github.com"
            and parsed.path.strip("/").removesuffix(".git").lower() == "robotmindio/nexos")


def known_repository(path):
    if not path.is_dir():
        return None
    top = git_probe(path, "rev-parse", "--show-toplevel")
    if not top:
        return None
    origin = git_probe(Path(top), "remote", "get-url", "origin")
    return Path(top).resolve() if origin and is_nexos_url(origin) else None


def private_directory(variable, fallback):
    value = os.environ.get(variable)
    base = Path(value).expanduser() if value else fallback
    if not base.is_absolute():
        base = fallback
    result = base / "nexos-updater"
    result.mkdir(parents=True, exist_ok=True, mode=0o700)
    return result


def locate_repository(data_dir):
    home = Path.home()
    locations = [Path.cwd(), Path(__file__).resolve().parent, home / "nexos", home / "nexus"]
    for parent in ("src", "dev", "code", "projects", "Projects", "workspace", "repos", "Documents", "Documentos"):
        locations.extend((home / parent / "nexos", home / parent / "nexus"))
    locations.append(data_dir / "checkout")
    for location in locations:
        result = known_repository(location)
        if result is not None:
            return result

    destination = home / "nexos"
    if destination.exists() or destination.is_symlink():
        destination = data_dir / "checkout"
    if destination.exists() or destination.is_symlink():
        destination = Path(tempfile.mkdtemp(prefix="checkout-", dir=data_dir))
    print(f"Clonando robotmindio/nexos, rama {TARGET_BRANCH}, en {destination}...", flush=True)
    run(["git", "clone", "--branch", TARGET_BRANCH, "--single-branch", REPOSITORY_URL, str(destination)], home)
    result = known_repository(destination)
    if result != destination.resolve():
        raise UpdateError("El clon no coincide con robotmindio/nexos.")
    return result


def save_state(path, state):
    fd, temporary = tempfile.mkstemp(prefix=".state-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(state, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def archive_state(path):
    fd, archived = tempfile.mkstemp(prefix="previous-state-", suffix=".json", dir=path.parent)
    os.close(fd)
    os.replace(path, archived)
    return archived


def load_pending_state(path):
    if not path.exists():
        return None
    if path.stat().st_size > 65536:
        raise UpdateError(f"Estado de actualización inválido: {path}")
    state = json.loads(path.read_text())
    if not isinstance(state, dict):
        raise UpdateError(f"Estado de actualización inválido: {path}")
    if state.get("target_branch") != TARGET_BRANCH:
        archived = archive_state(path)
        print(f"Estado anterior conservado en {archived}; comenzando desde {TARGET_BRANCH}.", flush=True)
        return None
    if state.get("phase") == "published":
        return None
    if state.get("phase") not in ("preparing", "checking", "publishing"):
        raise UpdateError(f"Fase de actualización desconocida: {path}")
    repo, root = Path(state["repo"]).resolve(), Path(state["worktree"]).resolve()
    branch, base = state["branch"], state["base"]
    if (not isinstance(branch, str) or not branch.startswith("update/packages-")
            or not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{40}", base)
            or known_repository(repo) != repo or known_repository(root) != root
            or git_probe(root, "branch", "--show-current") != branch):
        raise UpdateError(f"La candidata guardada cambió o no está disponible. Revisa {path}")
    common_repo = git_probe(repo, "rev-parse", "--git-common-dir")
    common_root = git_probe(root, "rev-parse", "--git-common-dir")
    if (not common_repo or not common_root
            or (repo / common_repo).resolve() != (root / common_root).resolve()
            or git_probe(root, "merge-base", "--is-ancestor", base, "HEAD") is None):
        raise UpdateError("La candidata ya no pertenece al repositorio y base guardados.")
    return state


def read_url(url, limit):
    request = Request(url, headers={"User-Agent": "NexOS-package-update/1"})
    with urlopen(request, timeout=60) as response:
        if not response.geturl().startswith("https://"):
            raise UpdateError("La descarga redirigió a un destino sin HTTPS.")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("La descarga supera el tamaño esperado.")
    return data


def replace_once(text, pattern, replacement, description):
    result, count = re.subn(pattern, lambda _: replacement, text, flags=re.MULTILINE)
    if count != 1:
        raise UpdateError(f"Formato inesperado en {description}: {count} coincidencias.")
    return result


def replace_block(path, name, constructor, transform):
    text = path.read_text()
    pattern = rf"\b{re.escape(name)}\s*=\s*{re.escape(constructor)}\s*\{{[^{{}}]*\}};"
    matches = list(re.finditer(pattern, text))
    if len(matches) != 1:
        raise UpdateError(f"Revisar el formato de {name} en {path.name}.")
    match = matches[0]
    changed = transform(match.group())
    path.write_text(text[:match.start()] + changed + text[match.end():])


def update_channel(root, channel):
    if channel == "keep":
        return
    path = root / "flake.nix"
    path.write_text(replace_once(
        path.read_text(),
        r'inputs\.nixpkgs\.url\s*=\s*"github:NixOS/nixpkgs/nixos-[^"\n]+"\s*;',
        f'inputs.nixpkgs.url = "github:NixOS/nixpkgs/{channel}";',
        "flake.nix (input nixpkgs)",
    ))


def update_ublock(root):
    version = json.loads(read_url(AMO, 8 * 1024 * 1024))["current_version"]
    file = version["file"]
    url, expected = file["url"], file["hash"]
    if file.get("status") != "public":
        raise UpdateError("AMO no devuelve una publicación pública de uBlock.")
    if not re.fullmatch(r"https://addons\.mozilla\.org/firefox/downloads/file/\d+/[A-Za-z0-9._-]+\.xpi", url):
        raise UpdateError("URL de uBlock inesperada; revisar la respuesta de AMO.")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", expected):
        raise UpdateError("AMO no proporciona un SHA-256 válido.")
    digest = hashlib.sha256(read_url(url, 32 * 1024 * 1024)).digest()
    if digest.hex() != expected.removeprefix("sha256:"):
        raise UpdateError("El archivo uBlock no coincide con el hash publicado por AMO.")
    sri = "sha256-" + base64.b64encode(digest).decode()

    def edit(block):
        block = replace_once(block, r'url\s*=\s*"[^"\n]+"\s*;', f'url = "{url}";', "URL de uBlock")
        return replace_once(block, r'hash\s*=\s*"[^"\n]+"\s*;', f'hash = "{sri}";', "hash de uBlock")

    replace_block(root / "profiles/firefox.nix", "ublockOrigin", "pkgs.fetchurl", edit)
    print(f"uBlock Origin: {version['version']}", flush=True)


def update_dotfiles(root):
    profile = root / "profiles/server-nes.nix"
    if not re.search(r"\bdotfiles\b|nes-dotfiles", profile.read_text()):
        print("nes-dotfiles no está configurado en esta rama.", flush=True)
        return
    response = run(["git", "ls-remote", DOTFILES, "HEAD"], root, capture=True)
    fields = response.split()
    if len(fields) != 2 or fields[1] != "HEAD" or not re.fullmatch(r"[0-9a-f]{40}", fields[0]):
        raise UpdateError("No se pudo resolver HEAD de nes-dotfiles.")
    revision = fields[0]

    def edit(block):
        if not re.search(r'owner\s*=\s*"robotmindio"', block) or not re.search(r'repo\s*=\s*"nes-dotfiles"', block):
            raise UpdateError("La fuente de dotfiles cambió; requiere revisión.")
        current = re.findall(r'rev\s*=\s*"([0-9a-f]{40})"\s*;', block)
        if len(current) != 1:
            raise UpdateError("Pin de nes-dotfiles no reconocido.")
        if current[0] == revision:
            return block
        url = f"https://github.com/robotmindio/nes-dotfiles/archive/{revision}.tar.gz"
        result = json.loads(run(NIX + ["store", "prefetch-file", "--json", "--unpack", url], root, capture=True))
        sri = result["hash"]
        if not re.fullmatch(r"sha256-[A-Za-z0-9+/]{43}=", sri):
            raise UpdateError("Nix no devolvió un hash SRI SHA-256 para nes-dotfiles.")
        block = replace_once(block, r'rev\s*=\s*"[0-9a-f]{40}"\s*;', f'rev = "{revision}";', "revisión de dotfiles")
        return replace_once(block, r'hash\s*=\s*"[^"\n]+"\s*;', f'hash = "{sri}";', "hash de dotfiles")

    replace_block(profile, "dotfiles", "pkgs.fetchFromGitHub", edit)
    print(f"nes-dotfiles: {revision}", flush=True)


def changed_paths(root):
    output = run(["git", "diff", "--name-only", "HEAD"], root, capture=True)
    return set(output.splitlines())


def update_manifest(root):
    path = root / "MANIFEST.sha256"
    if not path.is_file():
        raise UpdateError("No existe MANIFEST.sha256 en la candidata.")
    changed = changed_paths(root)
    lines = []
    for line in path.read_text().splitlines(keepends=True):
        match = re.fullmatch(r"[0-9a-f]{64}( [ *])(.+?)(\n?)", line)
        if match and match[2] in changed and match[2] != "MANIFEST.sha256":
            target = root / match[2]
            if not target.is_file() or not target.resolve().is_relative_to(root.resolve()):
                raise UpdateError(f"Entrada de manifiesto inválida: {match[2]}")
            line = hashlib.sha256(target.read_bytes()).hexdigest() + match[1] + match[2] + match[3]
        lines.append(line)
    path.write_text("".join(lines))


def check_nvidia(root):
    catalog_path = root / "scripts/nexos-nvidia-gpus.json"
    if not catalog_path.exists():
        consumers = ("scripts/nexos-graphics.py", "scripts/prepare-nexos-graphics.sh",
                     "profiles/graphics-package.nix", "scripts/tests/test_nvidia_graphics.py",
                     "scripts/tests/test_graphics_integration.py")
        if any((root / name).exists() for name in consumers):
            raise UpdateError("La integración NVIDIA existe pero falta su catálogo; revisar antes de publicar.")
        print("Esta rama no incluye la integración del catálogo NVIDIA.", flush=True)
        return
    selected = json.loads(run(NIX + [
        "eval", "--json", "--no-update-lock-file",
        ".#nixosConfigurations.nexos-desktop.config.boot.kernelPackages.nvidiaPackages",
        "--apply", "p: { modern = p.stable.version; legacy = p.legacy_580.version; }",
    ], root, capture=True))
    catalog = json.loads(catalog_path.read_text())
    if catalog.get("schema_version") != 1:
        raise UpdateError("Formato de catálogo NVIDIA desconocido.")
    mismatches = [f"{key}: Nixpkgs={selected[key]}, catálogo={catalog[key]['version']}"
                  for key in ("modern", "legacy") if selected[key] != catalog[key]["version"]]
    if mismatches:
        raise GraphicsBlocked(
            "Candidata preparada; bloqueada por el catálogo NVIDIA.\n  "
            + "\n  ".join(mismatches)
            + "\nRegenera scripts/nexos-nvidia-gpus.json desde las fuentes NVIDIA de esas versiones"
            + " y revisa sus tests. Cambiar solo los números de versión no es suficiente."
        )
    sets = []
    for key in ("modern", "legacy"):
        ids = catalog[key]["pci_ids"]
        if not isinstance(ids, list) or not ids or any(not isinstance(x, str) or not PCI_ID.fullmatch(x) for x in ids):
            raise UpdateError(f"IDs PCI inválidos en catálogo {key}.")
        sets.append(set(ids))
    for left, right in ((sets[0], sets[1]), (sets[1], sets[0])):
        if any(item in right or item.split(":")[0] in right for item in left):
            raise UpdateError("El catálogo NVIDIA permite coincidencias entre las dos ramas.")
    print(f"Catálogo NVIDIA alineado: {selected}", flush=True)


def prepare_candidate(root):
    update_manifest(root)
    if changed_paths(root):
        print("Cambios de la candidata que se guardarán en el commit:", flush=True)
        run(["git", "diff", "--stat", "HEAD"], root)
        run(["git", "add", "--update"], root)
        commit = ["git"]
        if not git_probe(root, "var", "GIT_AUTHOR_IDENT"):
            commit.extend(["-c", "user.name=NexOS updater", "-c", "user.email=nexos-updater@localhost"])
        run(commit + ["commit", "-m", "Update NexOS package sources"], root)
    if run(["git", "status", "--porcelain"], root, capture=True):
        raise UpdateError("La candidata no está limpia; revisa archivos nuevos antes de comprobarla.")
    return run(["git", "rev-parse", "HEAD"], root, capture=True)


def validate_candidate(root):
    print("Validando el catálogo NVIDIA...", flush=True)
    check_nvidia(root)
    verified_commit = prepare_candidate(root)
    print("Evaluando la candidata...", flush=True)
    run(NIX + ["flake", "check", "--no-build", "--no-update-lock-file"], root)

    print("Ejecutando la suite existente con dependencias del mismo Nixpkgs...", flush=True)
    expression = """let
      f = builtins.getFlake (toString ./.);
      p = import f.inputs.nixpkgs { system = builtins.currentSystem; };
    in p.buildEnv {
      name = "nexos-update-test-tools";
      paths = [ p.git p.jq p.restic p.bubblewrap
        (p.python3.withPackages (q: [ q.jsonschema q.referencing ])) ];
    }"""
    run(NIX + ["shell", "--impure", "--no-update-lock-file", "--expr", expression, "--command",
               "python3", "-m", "unittest", "discover", "-s", "scripts/tests", "-v"], root)
    if run(["git", "status", "--porcelain"], root, capture=True):
        raise UpdateError("Las comprobaciones modificaron el checkout; revisar antes de publicar.")
    if run(["git", "rev-parse", "HEAD"], root, capture=True) != verified_commit:
        raise UpdateError("El commit cambió durante las comprobaciones; hay que comprobarlo de nuevo.")
    print("\nCandidata validada para publicar en stable.", flush=True)
    return verified_commit


CACHE_TARGETS = ("cache-kwin-desktop", "cache-kwin-desktop-nes")


def publish_binary_cache(root):
    """Prewarm the downstream compositor, leaving official packages upstream."""
    config_path = root / "release-cache.json"
    cache = json.loads(config_path.read_text()) if config_path.is_file() else None
    if cache is None:
        print("Caché opcional de KWin no configurada; los clientes podrán compilarlo.", flush=True)
        return False
    if not isinstance(cache, dict) or set(cache) != {"name", "publicKey"}:
        raise UpdateError("release-cache.json debe contener name y publicKey.")
    name, key = cache["name"], cache["publicKey"]
    if (not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name)
            or not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+:[A-Za-z0-9+/]{43}=", key)):
        raise UpdateError("Nombre o clave pública de Cachix inválidos.")
    url = f"https://{name}.cachix.org"
    # Resolve exact paths before doing any build, even on an authenticated
    # publisher. Both editions currently share a derivation.
    targets = {}
    for target in CACHE_TARGETS:
        path = run(NIX + ["eval", "--raw", "--no-update-lock-file",
                          f".#{target}.outPath"], root, capture=True)
        if not path or not re.fullmatch(r"/nix/store/[a-z0-9]{32}-[^/\s]+", path):
            raise UpdateError(f"Salida inválida de {target}.")
        targets.setdefault(path, target)
    verify = NIX + ["store", "verify", "--store", url, "--no-contents",
                    "--sigs-needed", "1", "--option", "extra-trusted-public-keys",
                    key, "--refresh"]
    missing = {}
    for path, target in targets.items():
        try:
            run(verify + [path], root)
        except subprocess.CalledProcessError:
            missing[path] = target
    if not missing:
        print("KWin ya está publicado y firmado; no se necesita compilar.", flush=True)
        return True
    if not os.environ.get("CACHIX_AUTH_TOKEN"):
        raise UpdateError("KWin todavía no está publicado en Cachix. "
                          "Ejecuta el workflow de caché en un builder autorizado antes de promover stable.")
    with tempfile.TemporaryDirectory(prefix="nexos-kwin-cache-") as work:
        outputs = []
        for expected, target in missing.items():
            print(f"Preparando {target}...", flush=True)
            path = run(NIX + ["build", "--no-update-lock-file", "--out-link",
                              str(Path(work) / target), "--print-out-paths",
                              "--option", "extra-substituters", url,
                              "--option", "extra-trusted-public-keys", key, f".#{target}"],
                       root, capture=True)
            if path != expected:
                raise UpdateError(f"La salida de {target} no coincide con {expected}.")
            outputs.append(path)
        outputs.sort()
        # Cachix's default upstream is cache.nixos.org. Its CLI uploads only
        # paths missing from both stores; one build is shared across editions.
        expression = """let
          f = builtins.getFlake (toString ./.);
          p = import f.inputs.nixpkgs { system = builtins.currentSystem; };
        in p.cachix"""
        run(NIX + ["shell", "--impure", "--no-update-lock-file", "--expr", expression,
                   "--command", "cachix", "push", name, *outputs], root)
        # The Cachix endpoint serves the downstream roots. Upstream NARs
        # remain at cache.nixos.org; a separate cold runner checks the closure.
        run(verify + sorted(targets), root)
    print("KWin preparado y firmas verificadas en la caché de lectura.", flush=True)
    return True


GITHUB_REPO = "robotmindio/nexos"
STAGING_BRANCH = "release-candidate"
TRUSTED_MAINTAINERS = {"nez", "robotmindbot"}
RELEASE_WORKFLOW = ".github/workflows/release-cache.yml"
RELEASE_JOBS = {"validate", "publish", "cold-client"}


def github_api(root, endpoint, *, fields=None):
    # Actions evidence for this public repo is accessible without a second
    # credential. Poll below the unauthenticated API hourly rate limit.
    url = f"https://api.github.com/{endpoint}"
    if fields:
        url += "?" + urlencode(fields)
    return json.loads(read_url(url, 8 * 1024 * 1024))


def exact_run(root, base, head):
    payload = github_api(root, f"repos/{GITHUB_REPO}/actions/runs",
                         fields={"event": "push", "head_sha": head, "branch": STAGING_BRANCH, "per_page": "100"})
    runs = [r for r in payload["workflow_runs"]
            if r.get("event") == "push"
            and r.get("path", "").split("@", 1)[0] == RELEASE_WORKFLOW
            and r.get("head_sha") == head
            and r.get("head_branch") == STAGING_BRANCH
            and r.get("display_title") == f"NexOS package candidate {head}"
            and (r.get("actor") or {}).get("login") in TRUSTED_MAINTAINERS
            and (r.get("head_repository") or {}).get("full_name") == GITHUB_REPO]
    return max(runs, key=lambda r: r["id"], default=None)


def remote_head(root, branch):
    ref = f"refs/heads/{branch}"
    data = run(["git", "ls-remote", "--heads", "origin", ref], root, capture=True)
    if not data:
        return None
    fields = data.split()
    if len(fields) != 2 or fields[1] != ref or not re.fullmatch(r"[0-9a-f]{40}", fields[0]):
        raise UpdateError(f"Respuesta Git inesperada para {branch}.")
    return fields[0]


def candidate_base(root):
    message = run(["git", "log", "-1", "--format=%B"], root, capture=True)
    entries = re.findall(r"(?m)^NexOS-Base: ([0-9a-f]{40})$", message)
    return entries[0] if len(entries) == 1 else None


def mark_candidate(root, base, message):
    commit = ["git"]
    if not git_probe(root, "var", "GIT_AUTHOR_IDENT"):
        commit.extend(["-c", "user.name=NexOS updater", "-c", "user.email=nexos-updater@localhost"])
    run(commit + ["commit", "--allow-empty", "-m", message, "-m", f"NexOS-Base: {base}"], root)
    return run(["git", "rev-parse", "HEAD"], root, capture=True)


def verify_completed_run(root, base, head):
    if head == base:
        return
    if candidate_base(root) != base or remote_head(root, TARGET_BRANCH) != base:
        raise UpdateError("La base exacta cambió; stable no se modifica.")
    result = exact_run(root, base, head)
    if not result or result.get("status") != "completed" or result.get("conclusion") != "success":
        raise UpdateError("No existe una ejecución exitosa para la candidata exacta; stable no se modifica.")
    jobs = github_api(root, f"repos/{GITHUB_REPO}/actions/runs/{result['id']}/jobs")["jobs"]
    completed = {j["name"] for j in jobs if j["status"] == "completed" and j["conclusion"] == "success"}
    if not RELEASE_JOBS <= completed:
        raise UpdateError("La ejecución no completó validación, publicación y descarga limpia.")
    return result


def qualify_candidate(root, base, branch):
    head = prepare_candidate(root)
    if head == base:
        print("No hay cambios de paquetes respecto a stable.", flush=True)
        return head
    if not re.fullmatch(r"update/packages-[A-Za-z0-9-]+", branch):
        raise UpdateError("Nombre de rama candidata inválido.")
    urls = git_probe(root, "remote", "get-url", "--push", "--all", "origin")
    if not urls or any(not is_nexos_url(url) for url in urls.splitlines()):
        raise UpdateError("El destino de la candidata no es robotmindio/nexos.")
    if remote_head(root, TARGET_BRANCH) != base:
        raise UpdateError("stable cambió; vuelve a ejecutar el mismo script.")
    if candidate_base(root) != base:
        head = mark_candidate(root, base, "Identify NexOS package candidate")
    previous = exact_run(root, base, head)
    if previous and previous.get("status") == "completed" and previous.get("conclusion") != "success":
        # A new immutable retry commit triggers CI without a second credential.
        head = mark_candidate(root, base, "Retry NexOS package qualification")
        previous = None
    if not previous:
        # Preserve every candidate on its unique branch. Only the protected
        # staging ref may be replaced, and only with an exact remote lease.
        run(["git", "push", "--no-follow-tags", "origin", f"{head}:refs/heads/{branch}"], root)
        current = remote_head(root, STAGING_BRANCH)
        if current != head:
            lease = f"--force-with-lease=refs/heads/{STAGING_BRANCH}:{current or ''}"
            print(f"Enviando candidata {head} a GitHub Actions...", flush=True)
            run(["git", "push", "--no-follow-tags", lease, "origin",
                 f"{head}:refs/heads/{STAGING_BRANCH}"], root)
    deadline = time.monotonic() + 3 * 60 * 60
    while time.monotonic() < deadline:
        result = exact_run(root, base, head)
        if result:
            print(f"GitHub Actions: {result['status']} — {result['html_url']}", flush=True)
            if result["status"] == "completed":
                verify_completed_run(root, base, head)
                print("Candidata validada; Cachix y cliente limpio comprobados.", flush=True)
                return head
        else:
            print("Esperando que GitHub Actions inicie la ejecución exacta...", flush=True)
        time.sleep(90)
    raise UpdateError("Tiempo de espera agotado. Vuelve a ejecutar el mismo script; la candidata se conserva.")


def publish_candidate(root, verified_commit, base):
    if (not isinstance(verified_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", verified_commit)
            or git_probe(root, "rev-parse", "HEAD") != verified_commit
            or git_probe(root, "status", "--porcelain") != ""):
        raise UpdateError("La candidata cambió después de las comprobaciones; hay que repetirlas.")
    urls = git_probe(root, "remote", "get-url", "--push", "--all", "origin")
    if not urls or any(not is_nexos_url(url) for url in urls.splitlines()):
        raise UpdateError("El destino de push de origin no es robotmindio/nexos.")
    verify_completed_run(root, base, verified_commit)
    if verified_commit == base:
        return
    if (git_probe(root, "rev-parse", "HEAD") != verified_commit
            or git_probe(root, "status", "--porcelain") != ""):
        raise UpdateError("La candidata cambió durante la comprobación de GitHub Actions.")
    print(f"Publicando {verified_commit} en robotmindio/nexos:{TARGET_BRANCH}...", flush=True)
    try:
        run(["git", "push", "--no-follow-tags", "origin",
             f"{verified_commit}:refs/heads/{TARGET_BRANCH}"], root)
    except subprocess.CalledProcessError as error:
        raise UpdateError(
            "No se completó el push. Revisa el error de Git (acceso, protección de rama o cambios "
            "remotos) y vuelve a ejecutar el mismo script. La candidata se conserva; no se usa force."
        ) from error
    print(f"Actualización publicada en {TARGET_BRANCH}: {verified_commit}", flush=True)


def main():
    if sys.argv[1:] == ["--validate-only"]:
        try:
            root = known_repository(Path.cwd())
            if root is None or git_probe(root, "status", "--porcelain") != "":
                raise UpdateError("Ejecute --validate-only desde un checkout NexOS limpio.")
            expected = git_probe(root, "rev-parse", "HEAD")
            if validate_candidate(root) != expected:
                raise UpdateError("Las pruebas cambiaron el commit en evaluación.")
            return 0
        except (UpdateError, subprocess.CalledProcessError, OSError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 1
    if sys.argv[1:] == ["--cache-only"]:
        try:
            root = known_repository(Path.cwd())
            if root is None or git_probe(root, "status", "--porcelain") != "":
                raise UpdateError("Ejecute --cache-only desde un checkout NexOS limpio.")
            revision = run(["git", "rev-parse", "HEAD"], root, capture=True)
            if not publish_binary_cache(root):
                raise UpdateError("No se ha configurado la caché de release.")
            if (git_probe(root, "rev-parse", "HEAD") != revision
                    or git_probe(root, "status", "--porcelain") != ""):
                raise UpdateError("El checkout cambió durante la preparación de la caché.")
            print(f"Caché preparada para {revision}; no se ha publicado stable.", flush=True)
            return 0
        except (UpdateError, subprocess.CalledProcessError, OSError, ValueError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 1
    if len(sys.argv) != 1:
        print("Este script se ejecuta sin argumentos: python3 actualizar_nexos.py", file=sys.stderr)
        return 2
    root = None
    lock = None
    try:
        for command in ("git", "nix"):
            if shutil.which(command) is None:
                raise UpdateError(f"Falta {command}; ejecútalo en un equipo o runner con Git y Nix.")
        home = Path.home()
        data_dir = private_directory("XDG_DATA_HOME", home / ".local/share")
        state_dir = private_directory("XDG_STATE_HOME", home / ".local/state")
        lock = (state_dir / "update.lock").open("a")
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UpdateError("Ya hay una actualización en ejecución para este usuario.")
        state_path = state_dir / "state.json"
        state = load_pending_state(state_path)
        if state is not None:
            repo, root = Path(state["repo"]), Path(state["worktree"])
        else:
            repo = locate_repository(data_dir)
        print(f"Repositorio detectado: {repo}\nRama de NexOS: {TARGET_BRANCH}", flush=True)
        run(["git", "fetch", "origin", f"refs/heads/{TARGET_BRANCH}"], repo)
        base = run(["git", "rev-parse", "FETCH_HEAD"], repo, capture=True)
        if state is not None and state["base"] != base:
            # A retained candidate may contain outdated tests or user edits.
            # Keep it intact; regenerate and validate against the current release.
            archived = archive_state(state_path)
            print(f"{TARGET_BRANCH} cambió; candidata anterior conservada en {root}. "
                  f"Estado guardado en {archived}.", flush=True)
            state = None
            root = None
        if state is not None:
            print(f"Reanudando automáticamente: {root} ({state['phase']})", flush=True)
        else:
            candidate_parent = repo.parent / (repo.name + "-updates")
            candidate_parent.mkdir(exist_ok=True)
            root = Path(tempfile.mkdtemp(prefix="candidate-", dir=candidate_parent))
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            branch = f"update/packages-{stamp}-{root.name.rsplit('-', 1)[-1]}"
            run(["git", "worktree", "add", "-b", branch, str(root), base], repo)
            state = {"repo": str(repo), "worktree": str(root), "branch": branch,
                     "base": base, "target_branch": TARGET_BRANCH, "phase": "preparing"}
            save_state(state_path, state)
            print(f"\nCandidata: {root}\nRama: {branch}\nBase {TARGET_BRANCH}: {base}\n", flush=True)
        if state["phase"] == "preparing":
            for relative in ("flake.nix", "flake.lock", "nexos.nix", "profiles/firefox.nix", "profiles/server-nes.nix"):
                if not (root / relative).is_file():
                    raise UpdateError(f"No parece el repositorio NexOS esperado: falta {relative}.")
            update_channel(root, NIXPKGS_CHANNEL)
            run(NIX + ["flake", "update", "--refresh"], root)
            update_ublock(root)
            update_dotfiles(root)
            update_manifest(root)
            print("\nCambios preparados:", flush=True)
            run(["git", "diff", "--stat", "HEAD"], root)
            state["phase"] = "checking"
            save_state(state_path, state)
        if state["phase"] == "publishing" and (
                git_probe(root, "rev-parse", "HEAD") != state.get("verified_commit")
                or git_probe(root, "status", "--porcelain") != ""):
            state["phase"] = "checking"
            state.pop("verified_commit", None)
            save_state(state_path, state)
        if state["phase"] == "checking":
            state["verified_commit"] = qualify_candidate(root, state["base"], state["branch"])
            state["phase"] = "publishing"
            save_state(state_path, state)
        publish_candidate(root, state["verified_commit"], state["base"])
        state["phase"] = "published"
        save_state(state_path, state)
        return 0
    except (UpdateError, subprocess.CalledProcessError, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"\nERROR: {error}", file=sys.stderr)
        if root is not None and (root / ".git").exists():
            print(f"Se conserva la candidata en: {root}", file=sys.stderr)
            print("Después de corregirla, ejecuta este mismo script sin argumentos para continuar:", file=sys.stderr)
            script = Path(__file__).resolve()
            launcher = script.with_suffix(".sh")
            command = [str(launcher)] if launcher.is_file() else ["python3", str(script)]
            print(shlex.join(command), file=sys.stderr)
        return 3 if isinstance(error, GraphicsBlocked) else 1
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    sys.exit(main())
