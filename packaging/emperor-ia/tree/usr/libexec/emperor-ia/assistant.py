#!/usr/bin/env python3
# Assistant Emperor. GNU GPL v3.
# Client de l'API OpenAI de llama-server, et outils système en liste blanche.
"""Assistant IA local : setup, ask, chat, outils système."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import pty
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

VERSION = "0.3.0"
SEVEN_GIB_KIB = 7 * 1024 * 1024
OFFLINE_MSG = (
    "Hors ligne : le modèle n'a pas pu être téléchargé. "
    "Branchez le réseau, puis relancez « emperor-ia setup ». "
    "Aucun fichier incomplet n'est activé."
)
SYSTEM = (
    "Tu es l'assistant Emperor, sur la machine de l'utilisateur. "
    "Tu réponds en français. Pour toute question sur le système, "
    "tu appelles exactement l'outil dont le nom correspond. "
    "memoire_systeme pour la RAM libre ou utilisée. "
    "espace_disque pour l'espace disque disponible. "
    "etat_batterie pour la batterie. "
    "etat_reseau pour le réseau. "
    "services_systemd pour les services en cours d'exécution. "
    "journaux_recents pour les journaux récents. "
    "paquets_installes pour les paquets installés. "
    "recherche_fichiers pour chercher un fichier dans le dossier personnel. "
    "Les outils d'écriture seulement si l'utilisateur demande une modification. "
    "N'invente pas de chiffres : sers-toi du résultat de l'outil. "
    "Si le résultat dit « échec », l'action n'a pas eu lieu : dis l'échec et le code, "
    "et n'annonce pas un succès. "
    "Si le résultat dit que l'action a été annulée à la demande de l'utilisateur, répète-le. "
    "Si le résultat dit qu'il n'y a pas de terminal, dis que l'action a été refusée "
    "parce qu'il n'y a pas de terminal. "
    "Si le résultat dit que l'action est interrompue et que l'état est inconnu, "
    "dis-le ainsi : apt a pu commencer. N'annonce ni un succès ni que rien n'a été fait."
)
PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,63}$")
FIND_RE = re.compile(r"^[A-Za-z0-9._*+-]{1,64}$")
DESKTOP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,80}$")
WRITE_TOOLS = {
    "installer_paquet",
    "mettre_a_jour",
    "ouvrir_application",
    "regler_volume",
    "regler_luminosite",
}


class CliError(Exception):
    """Erreur montrée à l'utilisateur, sans trace."""


class CommandFailed(Exception):
    """Commande d'écriture terminée par un code non nul."""

    def __init__(self, code: int, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail)


class CommandInterrupted(Exception):
    """Délai dépassé : la commande a pu modifier le système."""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


_command_runner = None


def in_test_or_bench() -> bool:
    return os.environ.get("EMPEROR_IA_MODE") in {"self-test", "bench"}


def _runner_active() -> bool:
    return _command_runner is not None and in_test_or_bench()


def share_dir() -> Path:
    if in_test_or_bench():
        override = os.environ.get("EMPEROR_IA_SHARE")
        if override:
            return Path(override)
    installed = Path("/usr/share/emperor-ia")
    if (installed / "models.pin").is_file():
        return installed
    return Path(__file__).resolve().parents[2] / "share" / "emperor-ia"


def load_server() -> tuple[str, int, int]:
    host, port, ctx = "127.0.0.1", 8088, 4096
    conf = share_dir() / "server.conf"
    if conf.is_file():
        for raw in conf.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key == "HOST":
                host = value.strip()
            elif key == "PORT":
                port = int(value.strip())
            elif key == "CTX":
                ctx = int(value.strip())
    if host != "127.0.0.1":
        raise CliError(f"hôte refusé (seul 127.0.0.1 est admis) : {host}")
    if not 1 <= port <= 65535:
        raise CliError(f"port refusé : {port}")
    if not 512 <= ctx <= 8192:
        raise CliError(f"contexte refusé : {ctx}")
    return host, port, ctx


def load_pins() -> dict[str, dict[str, object]]:
    path = share_dir() / "models.pin"
    if not path.is_file():
        raise CliError(f"liste de modèles introuvable : {path}")
    pins: dict[str, dict[str, object]] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) != 5:
            raise CliError("ligne de models.pin invalide")
        ident, url, digest, size, filename = parts
        pins[ident] = {
            "id": ident,
            "url": url,
            "sha256": digest,
            "bytes": int(size),
            "filename": filename,
        }
    if "4b" not in pins or "1.7b" not in pins:
        raise CliError("models.pin doit nommer 4b et 1.7b")
    return pins


def mem_total_kib() -> int:
    for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1])
    raise CliError("MemTotal illisible")


def choose_model_id(mem_kib: int) -> str:
    if mem_kib < SEVEN_GIB_KIB:
        return "1.7b"
    return "4b"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def curl_download(url: str, partial: Path) -> int:
    if shutil.which("curl") is None:
        return 127
    base = [
        "curl",
        "-fL",
        "--retry",
        "8",
        "--retry-delay",
        "5",
        "--retry-all-errors",
        "--connect-timeout",
        "30",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "-A",
        f"emperor-ia/{VERSION}",
        "-o",
        str(partial),
    ]
    rc = subprocess.call(base + ["-C", "-", url])
    if rc == 33:
        partial.unlink(missing_ok=True)
        rc = subprocess.call(base + [url])
    return rc


def link_active(model_dir: Path, dest: Path) -> None:
    active = model_dir / "active.gguf"
    if active.is_symlink() or active.exists():
        active.unlink()
    active.symlink_to(dest.name)


def enable_user_service() -> None:
    systemctl = shutil.which("systemctl")
    if systemctl is None:
        print("systemctl est absent. Le modèle est prêt, le service n'est pas démarré.")
        return
    subprocess.run([systemctl, "--user", "daemon-reload"], check=False)
    proc = subprocess.run(
        [systemctl, "--user", "enable", "--now", "emperor-ia-server.service"],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0:
        print("service utilisateur emperor-ia-server actif")
        return
    detail = (proc.stderr or proc.stdout or "").strip()
    print("Le modèle est prêt. Le service utilisateur n'a pas démarré dans cette session.")
    if detail:
        print(detail)
    print("Dans une session graphique : systemctl --user enable --now emperor-ia-server.service")


def api_key_path() -> Path:
    return Path.home() / ".local/share/emperor-ia/api-key"


def ensure_api_key(path: Path | None = None) -> Path:
    path = path or api_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, (secrets.token_hex(32) + "\n").encode("ascii"))
        finally:
            os.close(fd)
    os.chmod(path, 0o600)
    return path


def load_api_key() -> str:
    path = api_key_path()
    if not path.is_file():
        raise CliError("clé API absente. Lancez emperor-ia setup.")
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        raise CliError("clé API vide. Lancez emperor-ia setup.")
    return lines[0]


def setup_installed(enable_service: bool) -> int:
    ensure_api_key()
    pins = load_pins()
    root = Path("/usr/share/emperor-ia/models")
    if not root.is_dir():
        raise CliError(
            "Les modèles ne sont pas dans /usr/share/emperor-ia/models. "
            "Ils sont livrés avec le système. emperor-ia setup ne les télécharge pas."
        )
    for spec in pins.values():
        dest = root / str(spec["filename"])
        if not dest.is_file():
            raise CliError(f"modèle absent : {dest}")
        digest = sha256_file(dest)
        if digest != str(spec["sha256"]) or dest.stat().st_size != int(spec["bytes"]):
            raise CliError(f"SHA256 refusé pour {dest.name}. Fichier rejeté.")
        print(f"fichier={dest}")
        print(f"sha256={digest} attendu={spec['sha256']} résultat=OK")
        print(f"octets={dest.stat().st_size}")
    print("Modèles fournis avec le système. Aucun téléchargement.")
    if enable_service:
        enable_user_service()
    else:
        print("service utilisateur non modifié (--no-service).")
    return 0


def setup_model(model_id: str, model_dir: Path, enable_service: bool, download: bool) -> int:
    if not download:
        return setup_installed(enable_service)
    ensure_api_key()
    pins = load_pins()
    total = mem_total_kib()
    if model_id == "auto":
        model_id = choose_model_id(total)
        print(f"choix={model_id} memoire_kio={total}")
    if model_id not in pins:
        raise CliError("modèle inconnu (auto, 4b ou 1.7b)")
    spec = pins[model_id]
    model_dir.mkdir(parents=True, exist_ok=True)
    dest = model_dir / str(spec["filename"])
    partial = model_dir / (str(spec["filename"]) + ".partial")
    expected = str(spec["sha256"])
    if dest.is_file() and sha256_file(dest) == expected and dest.stat().st_size == int(spec["bytes"]):
        link_active(model_dir, dest)
        print(f"modèle={model_id}")
        print(f"fichier={dest}")
        print(f"sha256={expected} attendu={expected} résultat=OK")
        print(f"octets={dest.stat().st_size}")
        print("Modèle déjà présent et vérifié. Aucun téléchargement.")
        if enable_service:
            enable_user_service()
        else:
            print("service utilisateur non modifié (--no-service).")
        return 0
    print(f"téléchargement={spec['url']}")
    rc = curl_download(str(spec["url"]), partial)
    if rc != 0 or not partial.is_file():
        print(OFFLINE_MSG)
        return 2
    digest = sha256_file(partial)
    size = partial.stat().st_size
    if digest != expected or size != int(spec["bytes"]):
        partial.unlink(missing_ok=True)
        raise CliError(
            f"SHA256 ou taille incorrecte (obtenu {digest}, {size} octets ; "
            f"attendu {expected}, {spec['bytes']} octets). Fichier rejeté."
        )
    partial.replace(dest)
    link_active(model_dir, dest)
    print(f"modèle={model_id}")
    print(f"fichier={dest}")
    print(f"sha256={digest} attendu={expected} résultat=OK")
    print(f"octets={size}")
    if enable_service:
        enable_user_service()
    else:
        print("service utilisateur non modifié (--no-service).")
    return 0


def valid_package(name: str) -> bool:
    return PKG_RE.fullmatch(name) is not None


def valid_find(pattern: str) -> bool:
    return FIND_RE.fullmatch(pattern) is not None and ".." not in pattern and "/" not in pattern


def valid_percent(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return 0 <= value <= 100


def read_confirmation(stdin: io.TextIOBase) -> str:
    """oui, non, ou sans-terminal."""
    if not stdin.isatty():
        print("Confirmation refusée : le terminal n'est pas interactif.", file=sys.stderr)
        return "sans-terminal"
    line = stdin.readline()
    if line.strip().lower() == "oui":
        return "oui"
    return "non"


def current_user() -> str:
    return os.environ.get("USER") or os.environ.get("LOGNAME") or "inconnu"


def log_write(tool: str, args: str, decision: str, result: str) -> None:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    safe = args.replace("\n", " ")[:240]
    line = f"{stamp} user={current_user()} tool={tool} args={safe} decision={decision} result={result}"
    path = Path.home() / ".local/share/emperor-ia/actions.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    os.chmod(path, 0o640)
    if shutil.which("logger"):
        subprocess.run(["logger", "-t", "emperor-ia", "--", line], check=False)


def run_cmd(argv: list[str], timeout: int = 30, check: bool = False) -> str:
    try:
        if _runner_active():
            proc = _command_runner(argv, timeout)
        else:
            proc = subprocess.run(
                argv,
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
    except subprocess.TimeoutExpired as exc:
        if check:
            raise CommandInterrupted("le délai de la commande est dépassé") from exc
        return "commande interrompue : délai dépassé"
    except OSError as exc:
        if check:
            raise CommandFailed(127, f"commande indisponible : {exc}") from exc
        return f"commande indisponible : {exc}"
    text = proc.stdout or ""
    if proc.stderr:
        text = f"{text}\n{proc.stderr}" if text else proc.stderr
    text = text.strip()
    if proc.returncode != 0:
        message = text or f"code {proc.returncode}"
        if check:
            raise CommandFailed(proc.returncode, message)
        return message
    return text or "ok"


def clip(text: str, limit: int = 4000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n…"


def tool_memoire(_args: dict[str, object]) -> str:
    wanted = {"MemTotal:", "MemFree:", "MemAvailable:", "SwapTotal:", "SwapFree:"}
    lines = []
    for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts and parts[0] in wanted:
            lines.append(line)
    return "\n".join(lines) or "mémoire illisible"


def tool_disque(_args: dict[str, object]) -> str:
    return clip(run_cmd(["df", "-h", "-x", "tmpfs", "-x", "devtmpfs", "-x", "squashfs"]))


def tool_batterie(_args: dict[str, object]) -> str:
    root = Path("/sys/class/power_supply")
    if not root.is_dir():
        return "pas de batterie"
    chunks = []
    for entry in sorted(root.iterdir()):
        bits = [entry.name]
        for key in ("type", "status", "capacity", "present"):
            info = entry / key
            if info.is_file():
                bits.append(f"{key}={info.read_text(encoding='utf-8', errors='replace').strip()}")
        chunks.append(" ".join(bits))
    return "\n".join(chunks) or "pas de batterie"


def tool_reseau(_args: dict[str, object]) -> str:
    lines = []
    net = Path("/sys/class/net")
    if net.is_dir():
        for iface in sorted(p for p in net.iterdir() if p.is_dir() or p.is_symlink()):
            state = iface / "operstate"
            if state.is_file():
                lines.append(f"{iface.name} {state.read_text(encoding='utf-8', errors='replace').strip()}")
    resolv = Path("/etc/resolv.conf")
    if resolv.is_file():
        lines.append(resolv.read_text(encoding="utf-8", errors="replace")[:500])
    return "\n".join(lines) or "réseau illisible"


def tool_services(_args: dict[str, object]) -> str:
    return clip(
        run_cmd(
            [
                "systemctl",
                "list-units",
                "--type=service",
                "--state=running",
                "--no-pager",
                "--plain",
                "--no-legend",
            ]
        )
    )


def tool_journaux(_args: dict[str, object]) -> str:
    return clip(run_cmd(["journalctl", "-n", "40", "--no-pager", "-o", "short"], timeout=20))


def tool_paquets(_args: dict[str, object]) -> str:
    text = run_cmd(["dpkg-query", "-W", "-f", "${Package} ${Version}\\n"])
    lines = text.splitlines()
    if len(lines) > 200:
        return "\n".join(lines[:200] + [f"… {len(lines)} paquets"])
    return text


def tool_recherche(args: dict[str, object]) -> str:
    pattern = str(args.get("motif", ""))
    if not valid_find(pattern):
        return "motif refusé"
    home = str(Path.home())
    text = run_cmd(["find", "-P", home, "-maxdepth", "4", "-name", pattern, "-print"], timeout=20)
    kept = []
    for line in text.splitlines():
        if line == home or line.startswith(home + os.sep):
            kept.append(line)
        if len(kept) >= 50:
            break
    return "\n".join(kept) or "aucun fichier"


def precheck_write(name: str, args: dict[str, object]) -> str | None:
    if name == "installer_paquet":
        pkg = str(args.get("nom", ""))
        if not valid_package(pkg):
            return "nom de paquet refusé"
        return None
    if name == "mettre_a_jour":
        return None
    if name == "ouvrir_application":
        ident = str(args.get("identifiant", ""))
        if ident.endswith(".desktop"):
            ident = ident[: -len(".desktop")]
        if not DESKTOP_RE.fullmatch(ident):
            return "identifiant refusé"
        desktop = ident + ".desktop"
        paths = [
            Path("/usr/share/applications") / desktop,
            Path.home() / ".local/share/applications" / desktop,
        ]
        if not any(path.is_file() for path in paths):
            return "application introuvable"
        return None
    if name in {"regler_volume", "regler_luminosite"}:
        level = args.get("niveau")
        if isinstance(level, str) and level.isdigit():
            level = int(level)
        if not valid_percent(level):
            return "niveau refusé (0 à 100)"
        return None
    return "outil d'écriture inconnu"


def describe_write(name: str, args: dict[str, object]) -> str:
    if name == "installer_paquet":
        return f"installer le paquet « {args.get('nom', '')} »"
    if name == "mettre_a_jour":
        return "mettre à jour les paquets avec apt-get upgrade"
    if name == "ouvrir_application":
        return f"ouvrir l'application « {args.get('identifiant', '')} »"
    if name == "regler_volume":
        return f"régler le volume à {args.get('niveau')} %"
    if name == "regler_luminosite":
        return f"régler la luminosité à {args.get('niveau')} %"
    return name


def privileged_helper() -> Path:
    if in_test_or_bench():
        override = os.environ.get("EMPEROR_IA_PRIVILEGED")
        if override:
            return Path(override)
    return Path("/usr/libexec/emperor-ia/privileged")


def run_privileged(argv: list[str]) -> str:
    helper = privileged_helper()
    command = ["pkexec", str(helper), *argv]
    if _runner_active():
        return run_cmd(command, timeout=900, check=True)
    if not helper.is_file():
        raise CommandFailed(127, "aide d'administration introuvable")
    if shutil.which("pkexec") is None:
        raise CommandFailed(127, "pkexec est absent")
    return run_cmd(command, timeout=900, check=True)


def tool_install(args: dict[str, object]) -> str:
    return run_privileged(["install", str(args["nom"])])


def tool_upgrade(_args: dict[str, object]) -> str:
    return run_privileged(["upgrade"])


def tool_open(args: dict[str, object]) -> str:
    ident = str(args["identifiant"])
    if ident.endswith(".desktop"):
        ident = ident[: -len(".desktop")]
    if shutil.which("gtk-launch") or _runner_active():
        return run_cmd(["gtk-launch", ident], timeout=20, check=True)
    if shutil.which("gio"):
        desktop = ident + ".desktop"
        for root in (Path("/usr/share/applications"), Path.home() / ".local/share/applications"):
            path = root / desktop
            if path.is_file():
                return run_cmd(["gio", "launch", str(path)], timeout=20, check=True)
    return "gtk-launch et gio sont absents"


def tool_volume(args: dict[str, object]) -> str:
    level = args["niveau"]
    if isinstance(level, str):
        level = int(level)
    spec = f"{level}%"
    last: CommandFailed | None = None
    commands = (
        ["pactl", "set-sink-volume", "@DEFAULT_SINK@", spec],
        ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", spec],
    )
    for argv in commands:
        if shutil.which(argv[0]) is None and not _runner_active():
            continue
        try:
            run_cmd(argv, check=True)
        except CommandFailed as exc:
            last = exc
            continue
        return f"volume {spec}"
    if last is not None:
        raise last
    return "ni pactl ni wpctl n'a pu régler le volume"


def tool_brightness(args: dict[str, object]) -> str:
    level = args["niveau"]
    if isinstance(level, str):
        level = int(level)
    return run_privileged(["brightness", str(level)])


TOOLS = {
    "memoire_systeme": tool_memoire,
    "espace_disque": tool_disque,
    "etat_batterie": tool_batterie,
    "etat_reseau": tool_reseau,
    "services_systemd": tool_services,
    "journaux_recents": tool_journaux,
    "paquets_installes": tool_paquets,
    "recherche_fichiers": tool_recherche,
    "installer_paquet": tool_install,
    "mettre_a_jour": tool_upgrade,
    "ouvrir_application": tool_open,
    "regler_volume": tool_volume,
    "regler_luminosite": tool_brightness,
}


def tool_specs() -> list[dict[str, object]]:
    def spec(name: str, description: str, properties: dict[str, object] | None = None, required: list[str] | None = None) -> dict[str, object]:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": properties or {},
                    "required": required or [],
                },
            },
        }

    level = {"type": "integer", "minimum": 0, "maximum": 100}
    return [
        spec("memoire_systeme", "Lit la RAM libre et utilisée. À utiliser pour « combien de RAM libre » ou la mémoire disponible."),
        spec("espace_disque", "Lit l'espace disque disponible. À utiliser pour la place restante sur le disque."),
        spec("etat_batterie", "Lit l'état de la batterie."),
        spec("etat_reseau", "Lit l'état des interfaces réseau."),
        spec("services_systemd", "Liste les services systemd en cours d'exécution."),
        spec("journaux_recents", "Lit les journaux récents du système."),
        spec("paquets_installes", "Liste les paquets installés."),
        spec(
            "recherche_fichiers",
            "Cherche un fichier par nom dans le dossier personnel.",
            {"motif": {"type": "string"}},
            ["motif"],
        ),
        spec(
            "installer_paquet",
            "Installe un paquet des archives Ubuntu avec apt. Demande une confirmation.",
            {"nom": {"type": "string"}},
            ["nom"],
        ),
        spec("mettre_a_jour", "Met à jour les paquets installés avec apt-get upgrade. Demande une confirmation."),
        spec(
            "ouvrir_application",
            "Ouvre une application par son identifiant .desktop. Demande une confirmation.",
            {"identifiant": {"type": "string"}},
            ["identifiant"],
        ),
        spec(
            "regler_volume",
            "Règle le volume entre 0 et 100. Demande une confirmation.",
            {"niveau": level},
            ["niveau"],
        ),
        spec(
            "regler_luminosite",
            "Règle la luminosité entre 0 et 100. Demande une confirmation.",
            {"niveau": level},
            ["niveau"],
        ),
    ]


def dispatch(name: str, args: dict[str, object]) -> str:
    if name not in TOOLS:
        return "outil refusé : hors liste blanche"
    if name in WRITE_TOOLS:
        problem = precheck_write(name, args)
        if problem:
            return problem
        action = describe_write(name, args)
        print(f"Action d'écriture : {action}", file=sys.stderr)
        print("Tapez oui pour confirmer.", file=sys.stderr)
        answer = read_confirmation(sys.stdin)
        encoded = json.dumps(args, ensure_ascii=False, sort_keys=True)
        if answer == "sans-terminal":
            log_write(name, encoded, "non", "refus")
            return (
                "action refusée : il n'y a pas de terminal. "
                "L'action n'a pas été exécutée."
            )
        if answer != "oui":
            log_write(name, encoded, "non", "refus")
            return (
                "action annulée à la demande de l'utilisateur. "
                "Rien n'a été modifié."
            )
        try:
            result = str(TOOLS[name](args))
        except CommandInterrupted:
            log_write(name, encoded, "oui", "inconnu")
            return (
                "action interrompue : le délai est dépassé. "
                "L'état est inconnu, apt a pu commencer."
            )
        except CommandFailed as exc:
            log_write(name, encoded, "oui", "echec")
            detail = exc.detail.strip()
            extra = f" {detail}" if detail else ""
            return (
                f"échec : la commande s'est terminée avec le code {exc.code}. "
                f"L'action n'a pas été effectuée.{extra}"
            )
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            log_write(name, encoded, "oui", "erreur")
            return f"erreur : {exc}"
        log_write(name, encoded, "oui", "ok")
        return result
    try:
        return str(TOOLS[name](args))
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return f"erreur : {exc}"


def extract_calls(message: dict[str, object]) -> list[dict[str, object]]:
    calls: list[dict[str, object]] = []
    raw_calls = message.get("tool_calls") or []
    if isinstance(raw_calls, list):
        for call in raw_calls:
            if not isinstance(call, dict):
                continue
            function = call.get("function") or {}
            if not isinstance(function, dict):
                continue
            name = str(function.get("name") or "")
            raw_args = function.get("arguments") or "{}"
            parsed: dict[str, object] = {}
            if isinstance(raw_args, str):
                try:
                    loaded = json.loads(raw_args) if raw_args else {}
                except json.JSONDecodeError:
                    loaded = {}
                if isinstance(loaded, dict):
                    parsed = loaded
            elif isinstance(raw_args, dict):
                parsed = raw_args
            calls.append({"id": str(call.get("id") or f"call-{len(calls) + 1}"), "name": name, "arguments": parsed})
    if calls:
        return calls
    content = message.get("content") or ""
    if not isinstance(content, str):
        return calls
    for match in re.finditer(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", content, re.S):
        try:
            obj = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        raw_args = obj.get("arguments") or {}
        if not isinstance(raw_args, dict):
            raw_args = {}
        calls.append({"id": f"call-{len(calls) + 1}", "name": str(obj.get("name") or ""), "arguments": raw_args})
    if calls:
        return calls
    for match in re.finditer(r"<function=([A-Za-z0-9_]+)>", content):
        calls.append({"id": f"call-{len(calls) + 1}", "name": match.group(1), "arguments": {}})
    return calls


def server_chat(messages: list[dict[str, object]], tools: list[dict[str, object]]) -> dict[str, object]:
    host, port, _ctx = load_server()
    payload = {
        "model": "emperor-ia",
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": 0,
        "max_tokens": 512,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"http://{host}:{port}/v1/chat/completions",
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + load_api_key(),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            loaded = json.load(response)
    except urllib.error.HTTPError as exc:
        body = exc.read(800).decode("utf-8", "replace")
        raise CliError(f"llama-server a répondu {exc.code} : {body}") from None
    except urllib.error.URLError:
        raise CliError(
            f"Le serveur Emperor IA ne répond pas sur http://{host}:{port}. "
            "Téléchargez un modèle avec emperor-ia setup, puis "
            "systemctl --user start emperor-ia-server.service."
        ) from None
    if not isinstance(loaded, dict):
        raise CliError("réponse du serveur illisible")
    return loaded


def run_dialog(user_text: str, require_tool: bool) -> str:
    messages: list[dict[str, object]] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": user_text},
    ]
    tools = tool_specs()
    seen = False
    for _ in range(4):
        data = server_chat(messages, tools)
        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise CliError("réponse sans choix")
        message = choices[0].get("message") or {}
        if not isinstance(message, dict):
            raise CliError("message illisible")
        calls = extract_calls(message)
        if not calls:
            if require_tool and not seen:
                print("outil: aucun", file=sys.stderr)
                raise CliError("aucun outil appelé")
            content = message.get("content") or ""
            return content if isinstance(content, str) else ""
        messages.append(message)
        for call in calls:
            name = str(call["name"])
            print(f"outil: {name}", file=sys.stderr)
            seen = True
            arguments = call["arguments"]
            if not isinstance(arguments, dict):
                arguments = {}
            result = dispatch(name, arguments)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": result[:8000],
                }
            )
    if require_tool and not seen:
        print("outil: aucun", file=sys.stderr)
        raise CliError("aucun outil appelé")
    return "Trop d'appels d'outils pour une seule demande."


def default_model_dir() -> Path:
    return Path.home() / ".local/share/emperor-ia/models"


def selected_model() -> tuple[str, Path]:
    """Même choix que start-server : EMPEROR_IA_MODEL, sinon le GGUF livré."""
    override = os.environ.get("EMPEROR_IA_MODEL")
    if override:
        path = Path(override)
        return (path.name or "fixe"), path
    pins = load_pins()
    ident = choose_model_id(mem_total_kib())
    filename = str(pins[ident]["filename"])
    return ident, share_dir() / "models" / filename


def model_status_lines() -> list[str]:
    ident, model = selected_model()
    lines = [f"fichier={model}"]
    if model.is_symlink() or not model.is_file():
        lines.append("modele=absent")
        lines.append("sha=absent")
        return lines
    digest = sha256_file(model)
    pins = load_pins()
    matched = any(str(spec["sha256"]) == digest for spec in pins.values())
    lines.append(f"modele={ident}")
    lines.append("sha=ok" if matched else "sha=bad")
    return lines


def command_status() -> int:
    host, port, ctx = load_server()
    print(f"hote={host}")
    print(f"port={port}")
    print(f"contexte={ctx}")
    for line in model_status_lines():
        print(line)
    url = f"http://{host}:{port}/health"
    headers = {}
    try:
        headers["Authorization"] = "Bearer " + load_api_key()
    except CliError:
        headers = {}
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            print(f"serveur={response.status}")
    except (urllib.error.URLError, TimeoutError, OSError):
        print("serveur=arrete")
    return 0


def self_test() -> int:
    previous_mode = os.environ.get("EMPEROR_IA_MODE")
    os.environ["EMPEROR_IA_MODE"] = "self-test"
    try:
        return _self_test_body()
    finally:
        if previous_mode is None:
            os.environ.pop("EMPEROR_IA_MODE", None)
        else:
            os.environ["EMPEROR_IA_MODE"] = previous_mode


def _self_test_body() -> int:
    global _command_runner
    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    check(choose_model_id(SEVEN_GIB_KIB - 1) == "1.7b", "RAM sous 7 Gio doit choisir 1.7b")
    check(choose_model_id(SEVEN_GIB_KIB) == "4b", "RAM de 7 Gio doit choisir 4b")
    check(choose_model_id(8 * 1024 * 1024) == "4b", "RAM de 8 Gio doit choisir 4b")
    check(valid_package("xfce4-terminal"), "paquet légitime refusé")
    check(not valid_package("vim;rm"), "métacaractère accepté")
    check(not valid_package("../vim"), "chemin accepté")
    check(valid_find("*.txt"), "motif simple refusé")
    check(not valid_find("../passwd"), "traversée acceptée")
    check(not valid_find("/etc/passwd"), "chemin absolu accepté")
    check(read_confirmation(io.StringIO("oui\n")) == "sans-terminal", "un tube a confirmé une écriture")
    check(read_confirmation(io.StringIO("non\n")) == "sans-terminal", "un tube a été pris pour une réponse")
    check(read_confirmation(io.StringIO("")) == "sans-terminal", "entrée vide acceptée")
    check("annulée à la demande de l'utilisateur" in SYSTEM, "consigne d'annulation absente")
    check("il n'y a pas de terminal" in SYSTEM, "consigne sans terminal absente")
    check("n'annonce pas un succès" in SYSTEM, "consigne d'échec absente")
    home = Path(os.environ.get("TMPDIR", "/tmp")) / f"emperor-ia-home-{os.getpid()}"
    home.mkdir()
    previous_home = os.environ.get("HOME")
    previous_stdin = sys.stdin
    os.environ["HOME"] = str(home)
    sys.stdin = io.StringIO("")
    try:
        refused = dispatch("installer_paquet", {"nom": "hello"})
        journal = (home / ".local/share/emperor-ia/actions.log").read_text(encoding="utf-8")
    finally:
        sys.stdin = previous_stdin
        if previous_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = previous_home
        shutil.rmtree(home, ignore_errors=True)
    check(
        refused.startswith("action refusée : il n'y a pas de terminal"),
        "stdin vide a autorisé une écriture",
    )
    check("annulée à la demande" not in refused, "un tube a été lu comme un refus de l'utilisateur")
    check("decision=non" in journal and "result=refus" in journal, "decision=non absent du journal")
    try:
        master, slave = pty.openpty()
    except OSError as exc:
        print(f"terminal de test indisponible ({exc})")
    else:
        os.write(master, b"oui\n")
        tty = os.fdopen(slave, "r", buffering=1)
        try:
            check(tty.isatty() and read_confirmation(tty) == "oui", "oui sur un terminal refusé")
        finally:
            tty.close()
            os.close(master)
        master, slave = pty.openpty()
        os.write(master, b"non\n")
        tty = os.fdopen(slave, "r", buffering=1)
        home_non = Path(os.environ.get("TMPDIR", "/tmp")) / f"emperor-ia-home-non-{os.getpid()}"
        home_non.mkdir()
        os.environ["HOME"] = str(home_non)
        previous_stdin = sys.stdin
        sys.stdin = tty
        try:
            cancelled = dispatch("installer_paquet", {"nom": "hello"})
            journal_non = (home_non / ".local/share/emperor-ia/actions.log").read_text(encoding="utf-8")
        finally:
            sys.stdin = previous_stdin
            tty.close()
            os.close(master)
            shutil.rmtree(home_non, ignore_errors=True)
        check(
            cancelled.startswith("action annulée à la demande de l'utilisateur"),
            f"non sur un terminal : {cancelled}",
        )
        check("pas de terminal" not in cancelled, "un non a été lu comme une absence de terminal")
        check("decision=non" in journal_non and "result=refus" in journal_non, "journal du non")
        home_fail = Path(os.environ.get("TMPDIR", "/tmp")) / f"emperor-ia-home-fail-{os.getpid()}"
        home_fail.mkdir()
        desktop_dir = home_fail / ".local/share/applications"
        desktop_dir.mkdir(parents=True)
        (desktop_dir / "gedit.desktop").write_text("[Desktop Entry]\nName=Gedit\n", encoding="utf-8")
        os.environ["HOME"] = str(home_fail)
        pkexec_step = {"n": 0}

        def fake_runner(argv: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
            name = Path(argv[0]).name
            if name == "pkexec":
                pkexec_step["n"] += 1
                if pkexec_step["n"] == 1:
                    return subprocess.CompletedProcess(argv, 127, "", "Not authorized")
                if pkexec_step["n"] == 2:
                    return subprocess.CompletedProcess(argv, 126, "", "cannot execute")
                raise subprocess.TimeoutExpired(cmd=argv, timeout=timeout)
            if name in {"gtk-launch", "gio", "pactl", "wpctl"}:
                return subprocess.CompletedProcess(argv, 1, "", "échec simulé")
            return subprocess.run(
                argv,
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout,
            )

        _command_runner = fake_runner
        master, slave = pty.openpty()
        os.write(master, b"oui\n" * 5)
        tty = os.fdopen(slave, "r", buffering=1)
        sys.stdin = tty
        try:
            failed_127 = dispatch("installer_paquet", {"nom": "hello"})
            failed_126 = dispatch("installer_paquet", {"nom": "hello"})
            interrupted = dispatch("installer_paquet", {"nom": "hello"})
            failed_open = dispatch("ouvrir_application", {"identifiant": "gedit"})
            failed_volume = dispatch("regler_volume", {"niveau": 40})
            journal_fail = (home_fail / ".local/share/emperor-ia/actions.log").read_text(encoding="utf-8")
        finally:
            sys.stdin = previous_stdin
            tty.close()
            os.close(master)
            _command_runner = None
            shutil.rmtree(home_fail, ignore_errors=True)
        check(failed_127.startswith("échec :"), f"127 non signalé : {failed_127}")
        check("code 127" in failed_127 and "Not authorized" in failed_127, failed_127)
        check(failed_126.startswith("échec :") and "code 126" in failed_126, failed_126)
        check(interrupted.startswith("action interrompue"), interrupted)
        check("état est inconnu" in interrupted, interrupted)
        check("127" not in interrupted and "n'a pas été effectuée" not in interrupted, interrupted)
        check(failed_open.startswith("échec :"), f"ouverture : {failed_open}")
        check(failed_volume.startswith("échec :"), f"volume : {failed_volume}")
        check(journal_fail.count("result=echec") >= 4, journal_fail)
        check("result=inconnu" in journal_fail, journal_fail)
        check("result=ok" not in journal_fail, "un échec a été journalisé ok")
        check("decision=oui" in journal_fail, "la confirmation n'est pas dans le journal")
        if previous_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = previous_home
    check("Hors ligne" in OFFLINE_MSG, "message hors ligne absent")
    check("emperor-ia setup" in OFFLINE_MSG, "la commande de reprise n'est pas citée")
    pins = load_pins()
    check(set(pins) == {"4b", "1.7b"}, "pins inattendus")
    for spec in pins.values():
        check(re.fullmatch(r"[0-9a-f]{64}", str(spec["sha256"])) is not None, "sha256 mal formé")
        check(str(spec["url"]).startswith("https://huggingface.co/"), "url inattendue")
        check("/resolve/main/" not in str(spec["url"]), "url encore sur resolve/main")
        check(re.search(r"/resolve/[0-9a-f]{40}/", str(spec["url"])) is not None, "révision non épinglée")
        check(int(spec["bytes"]) > 0, "taille nulle")
    key_file = ensure_api_key(Path(os.environ.get("TMPDIR", "/tmp")) / f"emperor-ia-key-test-{os.getpid()}")
    try:
        check((key_file.stat().st_mode & 0o777) == 0o600, "la clé n'est pas en mode 0600")
        check(len(key_file.read_text(encoding="utf-8").strip()) >= 32, "clé trop courte")
    finally:
        key_file.unlink(missing_ok=True)
    host, port, ctx = load_server()
    check(host == "127.0.0.1" and port == 8088 and ctx == 4096, "serveur mal configuré")
    check(precheck_write("installer_paquet", {"nom": "vim;rm"}) == "nom de paquet refusé", "precheck paquet")
    check(precheck_write("regler_volume", {"niveau": 101}) == "niveau refusé (0 à 100)", "precheck volume")
    check(precheck_write("regler_volume", {"niveau": 40}) is None, "volume 40 refusé")
    check(dispatch("bash", {"cmd": "id"}) == "outil refusé : hors liste blanche", "shell hors liste")
    names = [item["function"]["name"] for item in tool_specs()]  # type: ignore[index]
    check("memoire_systeme" in names and "installer_paquet" in names, "outils manquants")
    share = Path(os.environ.get("TMPDIR", "/tmp")) / f"emperor-ia-share-{os.getpid()}"
    model_dir = share / "models"
    model_dir.mkdir(parents=True)
    blob_a = b"gguf-test-4b"
    blob_b = b"gguf-test-17"
    (model_dir / "a.gguf").write_bytes(blob_a)
    (model_dir / "b.gguf").write_bytes(blob_b)
    sha_a = hashlib.sha256(blob_a).hexdigest()
    sha_b = hashlib.sha256(blob_b).hexdigest()
    (share / "models.pin").write_text(
        f"4b\thttps://example.invalid/a\t{sha_a}\t{len(blob_a)}\ta.gguf\n"
        f"1.7b\thttps://example.invalid/b\t{sha_b}\t{len(blob_b)}\tb.gguf\n",
        encoding="utf-8",
    )
    previous_share = os.environ.get("EMPEROR_IA_SHARE")
    previous_model_env = os.environ.get("EMPEROR_IA_MODEL")
    os.environ["EMPEROR_IA_SHARE"] = str(share)
    os.environ["EMPEROR_IA_PRIVILEGED"] = str(share / "pas-en-production")
    os.environ.pop("EMPEROR_IA_MODE", None)
    os.environ.pop("EMPEROR_IA_MODEL", None)
    check(share_dir() != share, f"SHARE agit hors test : {share_dir()}")
    check(
        privileged_helper() == Path("/usr/libexec/emperor-ia/privileged"),
        f"PRIVILEGED agit hors test : {privileged_helper()}",
    )
    os.environ["EMPEROR_IA_MODE"] = "bench"
    check(share_dir() == share, "le mode banc ignore SHARE")
    os.environ["EMPEROR_IA_MODE"] = "self-test"
    os.environ.pop("EMPEROR_IA_PRIVILEGED", None)

    def capture_status() -> str:
        buf = io.StringIO()
        old_out = sys.stdout
        sys.stdout = buf
        try:
            code = command_status()
        finally:
            sys.stdout = old_out
        check(code == 0, "command_status a échoué")
        return buf.getvalue()

    try:
        ident = choose_model_id(mem_total_kib())
        selected_name = "a.gguf" if ident == "4b" else "b.gguf"
        selected = model_dir / selected_name
        report = capture_status()
        check(f"modele={ident}" in report, f"modèle livré non annoncé : {report}")
        check("sha=ok" in report, f"sha du modèle livré : {report}")
        check("modele=absent" not in report, f"modèle livré annoncé absent : {report}")
        check(f"fichier={selected}" in report, f"fichier livré : {report}")
        check("hote=127.0.0.1" in report and "port=8088" in report, report)
        selected.write_bytes(b"corrompu")
        bad_report = capture_status()
        check(f"modele={ident}" in bad_report, f"identité perdue : {bad_report}")
        check("sha=bad" in bad_report, f"sha faux accepté : {bad_report}")
        selected.unlink()
        missing = capture_status()
        check("modele=absent" in missing and "sha=absent" in missing, f"fichier absent : {missing}")
        link = model_dir / "lien.gguf"
        link.symlink_to(selected_name)
        os.environ["EMPEROR_IA_MODEL"] = str(link)
        linked = capture_status()
        check("modele=absent" in linked, f"un lien a été accepté : {linked}")
    finally:
        if previous_share is None:
            os.environ.pop("EMPEROR_IA_SHARE", None)
        else:
            os.environ["EMPEROR_IA_SHARE"] = previous_share
        if previous_model_env is None:
            os.environ.pop("EMPEROR_IA_MODEL", None)
        else:
            os.environ["EMPEROR_IA_MODEL"] = previous_model_env
        shutil.rmtree(share, ignore_errors=True)
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print("preuve assistant: echec=127, echec=126, interrompu=inconnu, ouvrir, volume, status")
    print("emperor-ia self-test ok")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="emperor-ia", description="Assistant IA local Emperor")
    parser.add_argument("--version", action="store_true", help="afficher la version")
    sub = parser.add_subparsers(dest="command")

    setup = sub.add_parser("setup", help="vérifier les modèles livrés, ou les télécharger avec --download")
    setup.add_argument("--model", default="auto", choices=("auto", "4b", "1.7b"))
    setup.add_argument("--model-dir", type=Path, default=None)
    setup.add_argument("--no-service", action="store_true")
    setup.add_argument("--download", action="store_true", help="télécharger un GGUF (désactivé par défaut)")

    ask = sub.add_parser("ask", help="poser une question")
    ask.add_argument("texte", nargs="+")
    ask.add_argument("--require-tool", action="store_true")

    sub.add_parser("chat", help="conversation dans le terminal")
    sub.add_parser("status", help="état du modèle et du serveur")
    sub.add_parser("self-test", help="contrôles sans réseau et sans modèle")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version or args.command is None and "--version" in sys.argv:
        print(f"emperor-ia {VERSION}")
        return 0
    if args.command is None:
        parser.print_help()
        return 2
    if args.command == "self-test":
        return self_test()
    if args.command == "status":
        return command_status()
    if args.command == "setup":
        directory = args.model_dir or default_model_dir()
        return setup_model(
            args.model,
            directory,
            enable_service=not args.no_service,
            download=args.download,
        )
    if args.command == "ask":
        print(run_dialog(" ".join(args.texte), args.require_tool))
        return 0
    if args.command == "chat":
        print("Assistant Emperor. « sortie » pour quitter.")
        while True:
            try:
                line = input("> ")
            except EOFError:
                print()
                return 0
            if line.strip().lower() in {"sortie", "quit", "exit"}:
                return 0
            if not line.strip():
                continue
            print(run_dialog(line, require_tool=False))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CliError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    except BrokenPipeError:
        sys.exit(0)
    except Exception as exc:  # noqa: BLE001 — message court, pas de trace
        print(f"Erreur : {exc}", file=sys.stderr)
        sys.exit(1)
