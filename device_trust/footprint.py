"""Deterministic SHA-256 hardware footprint from stable platform identifiers.

Only the final hash leaves the device; raw identifiers are never sent or logged.
"""

import hashlib
import json
import os
import subprocess
from pathlib import Path

DOMAIN = "michael-ai/device-footprint/v1"
PLACEHOLDERS = {
    "",
    "none",
    "unknown",
    "default string",
    "to be filled by o.e.m.",
    "not specified",
    "0",
    "00000000",
    "0000000000000000",
    "00000000-0000-0000-0000-000000000000",
}
VIRTUAL_INTERFACE_PREFIXES = (
    "lo",
    "docker",
    "veth",
    "br",
    "virbr",
    "tun",
    "tap",
    "wg",
    "tailscale",
    "zt",
)
ANDROID_PROPERTIES = ("ro.serialno", "ro.boot.serialno", "ro.product.board")

# CPU model/hardware strings are shared by every unit of a board, so at least
# one of these per-unit identifiers must be readable.
UNIQUE_LABELS = {
    "os.machine_id",
    "dmi.board_serial",
    "dmi.product_uuid",
    "dmi.product_serial",
    "board.device_tree_serial",
    "cpu.serial",
    "net.primary",
    "android.ro.serialno",
    "android.ro.boot.serialno",
}


class FootprintUnavailable(RuntimeError):
    """No stable hardware identifier could be read, so no trust can be derived."""


def _read(path: Path) -> str | None:
    try:
        value = path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return None
    value = value.replace("\x00", "")
    return None if value.lower() in PLACEHOLDERS else value


def _cpuinfo_identifiers(root: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    text = _read(root / "proc/cpuinfo") or ""
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key in {"serial", "hardware", "model"} and value.lower() not in PLACEHOLDERS:
            found.setdefault(f"cpu.{key}", value)
    return found


def _primary_interface_identifier(root: Path) -> str | None:
    base = root / "sys/class/net"
    try:
        names = sorted(entry.name for entry in base.iterdir())
    except OSError:
        return None
    for name in names:
        if name.startswith(VIRTUAL_INTERFACE_PREFIXES):
            continue
        if not (base / name / "device").exists():
            continue
        address = _read(base / name / "address")
        if address:
            return f"{name}:{address.lower()}"
    return None


def _is_android(root: Path, environ: dict[str, str]) -> bool:
    return (
        bool(environ.get("ANDROID_ROOT") or environ.get("TERMUX_VERSION"))
        or (root / "system/build.prop").exists()
    )


def _android_property(name: str) -> str | None:
    try:
        result = subprocess.run(
            ["getprop", name],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return None if value.lower() in PLACEHOLDERS else value


def collect_identifiers(
    root: Path = Path("/"), environ: dict[str, str] | None = None
) -> dict[str, str]:
    """Return labelled identifiers; unreadable or placeholder values are skipped."""
    environ = dict(os.environ) if environ is None else environ
    found: dict[str, str] = {}
    candidates = {
        "os.machine_id": root / "etc/machine-id",
        "dmi.board_serial": root / "sys/class/dmi/id/board_serial",
        "dmi.product_uuid": root / "sys/class/dmi/id/product_uuid",
        "dmi.product_serial": root / "sys/class/dmi/id/product_serial",
        "board.device_tree_serial": root / "proc/device-tree/serial-number",
    }
    for label, path in candidates.items():
        value = _read(path)
        if value:
            found[label] = value
    found.update(_cpuinfo_identifiers(root))
    interface = _primary_interface_identifier(root)
    if interface:
        found["net.primary"] = interface
    if _is_android(root, environ):
        for name in ANDROID_PROPERTIES:
            value = _android_property(name)
            if value:
                found[f"android.{name}"] = value
    return found


def compute_footprint_hash(
    root: Path = Path("/"), environ: dict[str, str] | None = None
) -> str:
    identifiers = collect_identifiers(root, environ)
    if not UNIQUE_LABELS.intersection(identifiers):
        raise FootprintUnavailable("No unique hardware identifier is readable")
    canonical = json.dumps(
        {"domain": DOMAIN, "identifiers": identifiers},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
