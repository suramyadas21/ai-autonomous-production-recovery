"""Reject dependency lock entries that are not exact name/version pins."""

from __future__ import annotations

import re
import sys
from pathlib import Path
import tomllib

from pip._vendor.packaging.requirements import Requirement

_PIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*==[A-Za-z0-9][A-Za-z0-9.!+_-]*$")


_BUILD_REQUIREMENTS = {"pytest", "pytest-asyncio", "aiosqlite"}
_EXTRA_REQUIREMENTS = {
    ("psycopg", "binary"): {"psycopg-binary"},
    ("sqlalchemy", "asyncio"): {"greenlet"},
    ("uvicorn", "standard"): {
        "httptools", "python-dotenv", "pyyaml", "uvloop", "watchfiles", "websockets",
    },
}
_PROJECTS = (
    "shared",
    "services/core-api",
    "services/recovery-orchestrator",
    "services/ai-investigation",
    "services/patch-validation",
    "services/validation-worker",
)


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def verify(path: Path, project_root: Path) -> None:
    names: set[str] = set()
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not _PIN.fullmatch(line):
            raise SystemExit(f"Unpinned or invalid requirement at line {number}")
        name = _normalized(line.split("==", 1)[0])
        if name in names:
            raise SystemExit(f"Duplicate normalized requirement at line {number}")
        names.add(name)
    if not names:
        raise SystemExit("Dependency lock is empty")
    local_projects: set[str] = set()
    project_dependencies: list[str] = []
    for relative in _PROJECTS:
        project_file = project_root / relative / "pyproject.toml"
        document = tomllib.loads(project_file.read_text(encoding="utf-8"))
        project = document.get("project", {})
        if project.get("name"):
            local_projects.add(_normalized(project["name"]))
        project_dependencies.extend(project.get("dependencies", []))
    for raw_requirement in project_dependencies:
        requirement = Requirement(raw_requirement)
        normalized = _normalized(requirement.name)
        if normalized in local_projects:
            continue
        if normalized not in names:
            raise SystemExit(f"Project dependency is missing from lock: {requirement.name}")
        pinned = next(
            line.split("==", 1)[1]
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
            and _normalized(line.split("==", 1)[0]) == normalized
        )
        if requirement.specifier and not requirement.specifier.contains(pinned, prereleases=True):
            raise SystemExit(f"Locked version does not satisfy project dependency: {requirement.name}")
        for extra in requirement.extras:
            extra_key = (normalized, _normalized(extra))
            extra_dependencies = _EXTRA_REQUIREMENTS.get(extra_key)
            if extra_dependencies is None:
                raise SystemExit(f"No reviewed lock coverage for requested extra: {requirement.name}[{extra}]")
            missing_extra_dependencies = extra_dependencies - names
            if missing_extra_dependencies:
                raise SystemExit(
                    f"Extra dependencies missing from lock for {requirement.name}[{extra}]: "
                    + ", ".join(sorted(missing_extra_dependencies))
                )
    missing_tools = _BUILD_REQUIREMENTS - names
    if missing_tools:
        raise SystemExit("Build/test tools missing from lock: " + ", ".join(sorted(missing_tools)))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: verify_lock.py requirements.lock project-root")
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
