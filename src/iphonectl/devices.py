"""Device profiles: one JSON file per phone, the active marker, the mirroring phone.

    ~/.config/iphone-control/devices/02-00-00-AA-BB-CC.json   one per phone
    ~/.config/iphone-control/devices/active                   deviceID of the active one
    $XDG_RUNTIME_DIR/iphone-client.txt                        last connection (mirror script)

`resolve` decides which profile is used and builds the effective config
(machine config + that profile). The daemon calls it with apply=True, which
also performs the switch to a newly mirroring phone, creates its profile and
migrates per-phone values left in config.json. Clients call it read-only.
Standard library only (the CLI imports it).
"""

from __future__ import annotations

import dataclasses
import re
import sys
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from . import config as config_mod
from . import models, paths
from .config import PHONE_KEYS, Config, ConfigError

NO_PROFILE = (
    "no phone profile yet. Start the mirror and turn on Screen Mirroring on the "
    "iPhone, then run `iphonectl setup`"
)


@dataclass
class Profile:
    device_id: str  # AirPlay deviceID, e.g. 02:00:00:AA:BB:CC
    name: str = ""  # the phone's name, e.g. "My iPhone"
    model: str = ""  # model identifier, e.g. iPhone16,1
    screen_w: int = 0
    screen_h: int = 0
    scale_x: float = Config.scale_x
    scale_y: float = Config.scale_y
    gain_x: float = Config.gain_x
    gain_y: float = Config.gain_y
    pointer_d: float = Config.pointer_d
    calibrated: str = ""  # time of the last calibration (ISO 8601), "" = never

    def validate(self) -> None:
        if not self.device_id or any(ch in self.device_id for ch in "/\\\n\0"):
            raise ConfigError(f"invalid deviceID {self.device_id!r}")
        if not (100 <= self.screen_w <= 2000 and 100 <= self.screen_h <= 3000):
            raise ConfigError(f"screen size {self.screen_w}x{self.screen_h} is not plausible")
        Config(**self.phone_values()).validate()  # same ranges as the config

    def phone_values(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in PHONE_KEYS}

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    def set(self, key: str, raw: str | int | float | bool) -> None:
        """Set one key from a string (CLI) or a typed value; validates."""
        if key not in {f.name for f in fields(self)} or key == "device_id":
            raise ConfigError(f"unknown profile key {key!r}")
        old = getattr(self, key)
        setattr(self, key, config_mod.coerce(raw, type(old), key))
        try:
            self.validate()
        except ConfigError:
            setattr(self, key, old)
            raise

    @property
    def label(self) -> str:
        model = models.lookup(self.model)
        kind = model.name if model else self.model or "unknown model"
        return f"{self.name or self.device_id} ({kind}, {self.screen_w}x{self.screen_h})"


def profile_from_dict(data: dict[str, Any], source: Path, *, warn: bool = True) -> Profile:
    if not isinstance(data.get("device_id"), str):
        raise ConfigError(f"{source}: missing device_id")
    p = Profile(data["device_id"])
    valid = {f.name for f in fields(Profile)}
    for key, value in data.items():
        if key == "device_id":
            continue
        if key in valid:
            setattr(p, key, config_mod.coerce(value, type(getattr(p, key)), key))
        elif warn:
            print(f"warning: {source}: unknown key {key!r} ignored", file=sys.stderr)
    try:
        p.validate()
    except ConfigError as e:
        raise ConfigError(f"{source}: {e}") from None
    return p


# ------------------------------------------------------------------ mirroring phone

# UxPlay 1.73: "connection request from <name> (<model>) with deviceID = <id>".
# The name may contain spaces and parentheses: the model is the last "(...)".
_CLIENT = re.compile(
    r"connection request from (?P<name>.+) \((?P<model>[^()\s]+)\) "
    r"with deviceID = (?P<id>[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\b"
)


@dataclass(frozen=True)
class MirrorClient:
    name: str
    model: str
    device_id: str
    t: float  # unix time the connection was seen


def parse_client_line(line: str, t: float = 0.0) -> MirrorClient | None:
    m = _CLIENT.search(line)
    if m is None:
        return None
    return MirrorClient(m["name"].strip(), m["model"], m["id"].upper(), t)


def parse_client_file(text: str) -> MirrorClient | None:
    """The file holds the unix time on the first line and UxPlay's line on the second."""
    head, _, line = text.partition("\n")
    try:
        t = float(head.strip())
    except ValueError:
        return None
    return parse_client_line(line, t)


# ------------------------------------------------------------------ store


class Store:
    """Profile files, the active marker and the client file."""

    def __init__(
        self,
        directory: Path | None = None,
        config_path: Path | None = None,
        client_path: Path | None = None,
    ) -> None:
        self.dir = directory or paths.devices_dir()
        self.config_path = config_path or paths.config_path()
        self.client_path = client_path or paths.client_path()

    @property
    def active_path(self) -> Path:
        return self.dir / "active"

    def profile_path(self, device_id: str) -> Path:
        return self.dir / (device_id.replace(":", "-") + ".json")

    def load(self, device_id: str, *, warn: bool = True) -> Profile | None:
        path = self.profile_path(device_id)
        if not path.exists():
            return None
        return profile_from_dict(config_mod.read_json(path), path, warn=warn)

    def save(self, p: Profile) -> Path:
        p.validate()
        path = self.profile_path(p.device_id)
        config_mod.write_json(path, p.to_dict())
        return path

    def profiles(self, *, warn: bool = True) -> list[Profile]:
        if not self.dir.is_dir():
            return []
        out = []
        for path in sorted(self.dir.glob("*.json")):
            try:
                out.append(profile_from_dict(config_mod.read_json(path), path, warn=warn))
            except ConfigError as e:
                if warn:
                    print(f"warning: {e}", file=sys.stderr)
        return out

    def active_id(self) -> str | None:
        try:
            text = self.active_path.read_text().strip()
        except FileNotFoundError:
            return None
        return text or None

    def active_mtime(self) -> float:
        try:
            return self.active_path.stat().st_mtime
        except FileNotFoundError:
            return 0.0

    def set_active(self, device_id: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / ".active.tmp"
        tmp.write_text(device_id + "\n")
        tmp.replace(self.active_path)

    def forget(self, device_id: str) -> None:
        self.profile_path(device_id).unlink(missing_ok=True)
        if self.active_id() == device_id:
            self.active_path.unlink(missing_ok=True)

    def find(self, key: str) -> Profile:
        """A profile by deviceID (with ':' or '-') or by name."""
        wanted = key.strip().upper().replace("-", ":")
        all_ = self.profiles()
        hits = [p for p in all_ if p.device_id.upper() == wanted]
        hits = hits or [p for p in all_ if p.name == key]
        hits = hits or [p for p in all_ if p.name.lower() == key.lower()]
        if not hits:
            raise ConfigError(f"no profile {key!r}. See `iphonectl device list`")
        if len(hits) > 1:
            raise ConfigError(f"{len(hits)} profiles are called {key!r}: use the deviceID")
        return hits[0]

    def client(self) -> MirrorClient | None:
        try:
            return parse_client_file(self.client_path.read_text())
        except (FileNotFoundError, UnicodeDecodeError):
            return None

    def mtimes(self) -> tuple[float, ...]:
        """Modification times of every file `resolve` reads (0 = missing)."""
        active = self.active_id()
        files = [self.config_path, self.active_path, self.client_path]
        if active:
            files.append(self.profile_path(active))
        out = []
        for f in files:
            try:
                out.append(f.stat().st_mtime)
            except FileNotFoundError:
                out.append(0.0)
        return tuple(out)


# ------------------------------------------------------------------ resolution


@dataclass
class Resolved:
    cfg: Config  # effective config: machine + profile (or legacy values)
    profile: Profile | None  # the active phone's profile
    client: MirrorClient | None  # the phone that mirrors (last connection seen)
    legacy: dict[str, Any]  # per-phone values still in config.json
    problem: str | None = None  # why pointer and screen requests cannot run
    switched: bool = False  # apply=True switched to another phone
    migrated: bool = False  # apply=True moved legacy values into the profile

    @property
    def source(self) -> str:
        if self.profile is not None:
            return "profile"
        return "legacy" if self.legacy and self.problem is None else "none"

    @property
    def mirroring_other(self) -> bool:
        """The active profile is not the phone that mirrors (chosen by hand)."""
        return (
            self.profile is not None
            and self.client is not None
            and self.client.device_id != self.profile.device_id
        )

    def device_info(self) -> dict[str, Any] | None:
        p = self.profile
        if p is None:
            if self.source == "legacy":
                c = self.cfg
                return {
                    "device_id": None,
                    "name": "(settings from config.json)",
                    "model": "",
                    "model_name": "",
                    "screen": [c.screen_w, c.screen_h],
                    "calibrated": "",
                }
            return None
        m = models.lookup(p.model)
        return {
            "device_id": p.device_id,
            "name": p.name,
            "model": p.model,
            "model_name": m.name if m else "",
            "screen": [p.screen_w, p.screen_h],
            "calibrated": p.calibrated,
        }

    def mirroring_info(self) -> dict[str, Any] | None:
        c = self.client
        if c is None:
            return None
        return {"name": c.name, "model": c.model, "device_id": c.device_id}


def new_profile(client: MirrorClient, legacy: dict[str, Any]) -> tuple[Profile | None, str | None]:
    """Profile for a phone seen for the first time: legacy values if any, else
    defaults; screen size from the model table (legacy size for unknown models)."""
    p = Profile(client.device_id, client.name, client.model)
    for k, v in legacy.items():
        setattr(p, k, v)
    model = models.lookup(client.model)
    if model is not None:
        p.screen_w, p.screen_h = model.screen_w, model.screen_h
    if not (p.screen_w and p.screen_h):
        return None, (
            f"unknown iPhone model {client.model!r} ({client.name}): run "
            "`iphonectl setup --screen WxH` with its screen size in points"
        )
    return p, None


def resolve(store: Store, *, apply: bool = False, warn: bool = True) -> Resolved:
    """Which phone is active, and the effective config for it.

    The phone that mirrors wins when its connection is newer than the last
    manual choice (`active`). apply=True writes the switch, a new profile and
    the migration; otherwise nothing is written.
    """
    machine, legacy = config_mod.read(store.config_path, warn=warn)
    client = store.client()
    active = store.active_id()
    res = Resolved(machine, None, client, legacy)
    if (
        client is not None
        and client.device_id != active
        and (active is None or client.t > store.active_mtime())
    ):
        profile = store.load(client.device_id, warn=warn)
        if profile is None:
            profile, problem = new_profile(client, legacy)
            if profile is None:
                res.problem = problem
                return res
            res.migrated = bool(legacy)
            if apply:
                store.save(profile)  # first: the values are safe in the profile
                if legacy:
                    config_mod.save(machine, store.config_path)  # then drop them here
                    res.legacy = {}
        if apply:
            store.set_active(client.device_id)
        res.switched = True
    else:
        profile = store.load(active, warn=warn) if active else None
    if profile is not None:
        res.profile = profile
        res.cfg = dataclasses.replace(machine, **profile.phone_values())
    elif not legacy or not (machine.screen_w and machine.screen_h):
        res.problem = NO_PROFILE
    return res


def set_value(store: Store, key: str, raw: str) -> tuple[Any, Path]:
    """`iphonectl config KEY VALUE`: per-phone keys go to the active profile."""
    machine, legacy = config_mod.read(store.config_path)
    if key in PHONE_KEYS:
        res = resolve(store)
        if res.profile is not None:
            res.profile.set(key, raw)
            return getattr(res.profile, key), store.save(res.profile)
        if not legacy:
            raise ConfigError(f"{key} is a per-phone value and {NO_PROFILE}")
        legacy[key] = None  # not migrated yet: keep it in config.json
    machine.set(key, raw)
    config_mod.save(machine, store.config_path, keep=tuple(legacy))
    return getattr(machine, key), store.config_path
