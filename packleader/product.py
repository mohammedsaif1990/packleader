"""The product model built from validated pack configuration."""

from __future__ import annotations

import sys
from dataclasses import dataclass

from . import config


def _platform_os():
    name = sys.platform
    if name == "win32":
        return "windows"
    if name == "darwin":
        return "macos"
    return "linux"


def _default_shell(os_name):
    return "powershell" if os_name == "windows" else "posix"


@dataclass(frozen=True)
class Host:
    name: str
    ssh: str | None
    os: str
    shell: str
    work_root: str | None
    live_paths: tuple
    busy: tuple = ()
    busy_wait: int = 0


@dataclass(frozen=True)
class Member:
    id: str
    role: str
    base: str
    path: str | None
    remote: str | None
    forge: str
    host: str
    judge_path: str | None = None


@dataclass(frozen=True)
class Role:
    agent: str
    model: str | None
    effort: str | None
    fallback: tuple


@dataclass(frozen=True)
class Product:
    name: str
    version: str
    schema: int
    members: dict
    hosts: dict
    roles: dict
    reviewer: str

    @property
    def is_single_repo(self):
        return len(self.members) == 1

    @classmethod
    def from_config(cls, data) -> Product:
        """Build a product from config data; raise ``ValueError`` if invalid."""
        errors, _warnings = config.validate(data)
        if errors:
            raise ValueError("; ".join(errors))
        roles_data = data.get("roles") or {}
        reviewer = roles_data.get("reviewer", "none")
        defaults = {
            "judge": Role("claude", "claude-sonnet-5-5", "medium", ()),
            "inventory": Role("claude", "claude-sonnet-5-5", None, ()),
            "implementer": Role("claude", "claude-sonnet-5-5", None, ()),
        }
        roles = {}
        for name in ("judge", "inventory", "implementer"):
            table = roles_data.get(name)
            if table is None:
                roles[name] = defaults[name]
            else:
                roles[name] = Role(
                    agent=table["agent"],
                    model=table.get("model"),
                    effort=table.get("effort"),
                    fallback=tuple(table.get("fallback", ())),
                )
        hosts_data = data.get("hosts") or {}
        hosts = {}
        local_table = hosts_data.get("local") or {}
        local_os = local_table.get("os") or _platform_os()
        hosts["local"] = Host(
            name="local",
            ssh=None,
            os=local_os,
            shell=local_table.get("shell") or _default_shell(local_os),
            work_root=local_table.get("work_root"),
            live_paths=tuple(local_table.get("live_paths", ())),
        )
        for name, table in hosts_data.items():
            if name == "local":
                continue
            hosts[name] = Host(
                name=name,
                ssh=table.get("ssh"),
                os=table.get("os"),
                shell=table.get("shell") or _default_shell(table.get("os")),
                work_root=table.get("work_root"),
                live_paths=tuple(table.get("live_paths", ())),
                busy=tuple(table.get("busy", ())),
                busy_wait=table.get("busy_wait", 0),
            )
        members = {}
        for member_id, table in (data.get("members") or {}).items():
            members[member_id] = Member(
                id=member_id,
                role=table["role"],
                base=table["base"],
                path=table.get("path"),
                remote=table.get("remote"),
                forge=table.get("forge", "none"),
                host=table.get("host", "local"),
                judge_path=table.get("judge_path"),
            )
        return cls(
            name=data["product"],
            version=data["version"],
            schema=data["schema"],
            members=members,
            hosts=hosts,
            roles=roles,
            reviewer=reviewer,
        )
