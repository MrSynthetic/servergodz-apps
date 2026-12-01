"""ServerGodz marketplace policy for Flatpak apps.

Pure functions, standard library only, so the same checks run in the `sgz`
publisher, in the GitHub publish workflow and on the device before install.
A check returns a list of human-readable problems; an empty list means the app
may be published or installed.
"""
from __future__ import annotations

import configparser
import fnmatch
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_POLICY = Path(__file__).resolve().parents[2] / "marketplace" / "policy.json"
REF_PATTERN = re.compile(r"^app/(?P<id>[^/]+)/(?P<arch>[^/]+)/(?P<branch>[^/]+)$")
VERSION_PATTERN = re.compile(r"^[0-9][0-9A-Za-z.+~-]{0,63}$")


def load_policy(path: Path | str | None = None) -> dict:
    policy = json.loads(Path(path or DEFAULT_POLICY).read_text())
    if policy.get("schemaVersion") != 1:
        raise ValueError("unsupported marketplace policy schema")
    return policy


def parse_keyfile(text: str) -> configparser.ConfigParser:
    """Parse a Flatpak/GKeyFile metadata file, keeping key case."""
    parser = configparser.ConfigParser(interpolation=None, strict=False, delimiters=("=",))
    parser.optionxform = str  # type: ignore[assignment]
    parser.read_string(text)
    return parser


def _list(value: str) -> list[str]:
    return [item.strip() for item in value.split(";") if item.strip()]


@dataclass
class AppInfo:
    ref: str
    app_id: str
    branch: str
    runtime: str = ""
    command: str = ""
    name: str = ""
    summary: str = ""
    version: str = ""
    permissions: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "ref": self.ref,
            "id": self.app_id,
            "branch": self.branch,
            "runtime": self.runtime,
            "command": self.command,
            "name": self.name,
            "summary": self.summary,
            "version": self.version,
            "permissions": self.permissions,
        }


def _filesystem_allowed(requested: str, allowed: list[str]) -> bool:
    # A leading "!" removes access, which is always acceptable.
    if requested.startswith("!"):
        return True
    path, _, mode = requested.partition(":")
    mode = mode or "rw"
    for entry in allowed:
        allowed_path, _, allowed_mode = entry.partition(":")
        if path != allowed_path:
            continue
        if not allowed_mode or allowed_mode == mode or (allowed_mode == "ro" and mode == "ro"):
            return True
        if allowed_mode == "ro" and mode != "ro":
            return False
    return False


def _bus_name_allowed(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def check_metadata(metadata_text: str, ref: str, policy: dict) -> tuple[AppInfo | None, list[str]]:
    problems: list[str] = []
    match = REF_PATTERN.match(ref)
    if not match:
        return None, [f"{ref!r} is not an application ref (app/ID/ARCH/BRANCH)"]
    app_id = match["id"]
    info = AppInfo(ref=ref, app_id=app_id, branch=match["branch"])

    if match["arch"] != policy["architecture"]:
        problems.append(f"architecture {match['arch']} is not supported (devices are {policy['architecture']})")
    if not re.fullmatch(policy["appIdPattern"], app_id):
        problems.append(f"app id {app_id!r} must be reverse-DNS, e.g. uk.co.example.MyApp")
    if any(app_id.startswith(prefix) for prefix in policy["reservedAppIdPrefixes"]):
        problems.append(f"app id {app_id!r} uses a reserved prefix")

    try:
        meta = parse_keyfile(metadata_text)
    except configparser.Error as error:
        return info, problems + [f"metadata is not a valid key file: {error}"]

    if not meta.has_section("Application"):
        problems.append("metadata has no [Application] group (runtimes and extensions cannot be published)")
        return info, problems
    application = meta["Application"]
    if application.get("name") != app_id:
        problems.append("metadata name does not match the ref")
    info.command = application.get("command", "")
    if not info.command:
        problems.append("metadata has no command to launch")

    info.runtime = application.get("runtime", "")
    runtime_id, _, rest = info.runtime.partition("/")
    runtime_branch = rest.split("/")[-1] if rest else ""
    allowed_branches = policy["runtimes"].get(runtime_id)
    if allowed_branches is None:
        problems.append(f"runtime {runtime_id or '(none)'} is not supported; use one of {', '.join(policy['runtimes'])}")
    elif runtime_branch not in allowed_branches:
        problems.append(f"runtime {runtime_id} {runtime_branch} is not supported; use {', '.join(allowed_branches)}")

    for group in policy["forbiddenMetadataGroups"]:
        if meta.has_section(group):
            problems.append(f"[{group}] is not allowed (apps may not download code at install time)")
    for section in meta.sections():
        if section.startswith("Extension ") and not section[len("Extension "):].startswith(app_id + "."):
            problems.append(f"[{section}] would load code outside the app's own namespace")

    allowed_context = policy["context"]
    permissions: dict[str, list[str]] = {}
    if meta.has_section("Context"):
        for key, value in meta["Context"].items():
            items = _list(value)
            permissions[key] = items
            if key == "filesystems":
                for item in items:
                    if not _filesystem_allowed(item, allowed_context["filesystems"]):
                        problems.append(f"filesystem access {item!r} is not allowed")
            elif key in allowed_context:
                for item in items:
                    if not item.startswith("!") and item not in allowed_context[key]:
                        problems.append(f"{key} permission {item!r} is not allowed")
            else:
                problems.append(f"[Context] {key} is not allowed")

    for bus, group in (("session", "Session Bus Policy"), ("system", "System Bus Policy")):
        if not meta.has_section(group):
            continue
        rules = policy["busPolicy"][bus]
        own_pattern = rules.get("ownPattern", "").replace("{appId}", re.escape(app_id))
        granted = []
        for name, access in meta[group].items():
            granted.append(f"{name}={access}")
            if access == "none":
                continue
            if access == "own":
                if not own_pattern or not re.fullmatch(own_pattern, name):
                    problems.append(f"{bus} bus: may not own {name}")
            elif access in ("talk", "see"):
                if not _bus_name_allowed(name, rules["allowedNames"]):
                    problems.append(f"{bus} bus: may not talk to {name}")
            else:
                problems.append(f"{bus} bus: access {access!r} to {name} is not allowed")
        permissions[f"{bus}-bus"] = granted

    info.permissions = permissions
    return info, problems


def parse_metainfo(xml_text: str, app_id: str) -> tuple[dict, list[str]]:
    problems: list[str] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as error:
        return {}, [f"metainfo is not valid XML: {error}"]
    component_id = (root.findtext("id") or "").strip()
    if component_id not in (app_id, app_id + ".desktop"):
        problems.append(f"metainfo id {component_id!r} does not match {app_id!r}")
    # Untranslated elements have no xml:lang attribute.
    lang = "{http://www.w3.org/XML/1998/namespace}lang"
    name = next((e.text or "" for e in root.findall("name") if lang not in e.attrib), "").strip()
    summary = next((e.text or "" for e in root.findall("summary") if lang not in e.attrib), "").strip()
    release = root.find("releases/release")
    version = (release.get("version") if release is not None else "") or ""
    if not name:
        problems.append("metainfo has no <name>")
    if not summary:
        problems.append("metainfo has no <summary>")
    if not version:
        problems.append("metainfo has no <releases><release version=…> entry")
    elif not VERSION_PATTERN.fullmatch(version):
        problems.append(f"release version {version!r} is not a plain version string")
    return {"name": name, "summary": summary, "version": version}, problems
