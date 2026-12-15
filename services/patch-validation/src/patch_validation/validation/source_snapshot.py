"""Resolve and materialize safe snapshots from the trusted Greenfield Git repo.

This module does not execute patches or checks. It reads only committed Git
objects, filters the exported tree, scans content, and returns a disposable
snapshot whose lifetime is controlled by a context manager.
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import re
import stat
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Protocol


TRUSTED_REPOSITORY_ID = "greenfield-demo"
EXCLUSION_POLICY_VERSION = "greenfield-demo-v1"
_SHA_RE = re.compile(r"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")
_MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
_MAX_FILE_BYTES = 32 * 1024 * 1024
_MAX_FILES = 30_000
_PRIVATE_KEY_BLOCK_RE = re.compile(
    rb"-----BEGIN ([A-Z0-9 ]*PRIVATE KEY)-----\r?\n"
    rb"((?:[A-Za-z0-9+/=]+\r?\n)+)-----END \1-----"
)


def _contains_private_key_block(content: bytes) -> bool:
    for match in _PRIVATE_KEY_BLOCK_RE.finditer(content):
        body = match.group(2).replace(b"\r", b"").replace(b"\n", b"")
        if not body:
            continue
        try:
            base64.b64decode(body, validate=True)
        except (ValueError, base64.binascii.Error):
            continue
        return True
    return False


class SourceSnapshotError(Exception):
    """Safe, bounded source snapshot failure with a stable category."""

    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category


class SecretScanner(Protocol):
    """Byte-oriented detector. Implementations must raise on scan uncertainty."""

    def scan(self, path: str, content: bytes) -> list[str]: ...


class PatternSecretScanner:
    """Small built-in fail-closed set of high-confidence credential patterns.

    The scanner is deliberately injectable so deployments can add their
    approved, pinned secret scanner. A scanner exception blocks resolution.
    """

    _patterns = (
        ("aws_access_key", re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
        ("github_token", re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
        ("openai_token", re.compile(rb"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b")),
        (
            "credential_assignment",
            re.compile(
                rb"(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password|passwd|secret[_-]?key)"
                rb"\b\s*[:=]\s*['\"]?([A-Za-z0-9_./+=:-]{16,})"
            ),
        ),
    )
    _placeholders = {
        b"changeme",
        b"change-me",
        b"replace-me",
        b"placeholder",
        b"example",
        b"dummy",
        b"none",
        b"null",
    }
    _nonliteral_sources = (b"settings.", b"os.environ", b"getenv(", b"field(")
    # This exact AWS-shaped marker is retained only in its redaction test.
    # Both source path and full matched-value fingerprint must agree.
    _test_fixture_allowlist = {
        (
            "tests/unit/ai_investigation/test_evidence_redaction.py",
            "b36a18adf436211e5a904289b118c089d9a6c20785b3f7990c2aed1090f17200",
            "aws_access_key",
        )
    }

    def scan(self, path: str, content: bytes) -> list[str]:
        findings: list[str] = []
        if _contains_private_key_block(content):
            findings.append("private_key")
        for category, pattern in self._patterns:
            matches = pattern.findall(content)
            if category == "credential_assignment":
                matches = [
                    value
                    for value in matches
                    if value.strip(b"'\" ").lower() not in self._placeholders
                    and not value.lower().startswith(self._nonliteral_sources)
                ]
            if category == "aws_access_key":
                normalized_path = path.replace("\\", "/")
                matches = [
                    value
                    for value in matches
                    if (
                        normalized_path,
                        hashlib.sha256(value).hexdigest(),
                        category,
                    )
                    not in self._test_fixture_allowlist
                ]
            if matches:
                findings.append(category)
        return findings


@dataclass
class SourceSnapshot:
    repository_identity: str
    commit_sha: str
    source_revision: str
    digest: str
    exclusion_policy_version: str
    path: Path
    _temporary_directory: tempfile.TemporaryDirectory[str]

    def verify_integrity(self) -> bool:
        """Check that the disposable tree still matches its recorded digest."""
        try:
            return self.path.is_dir() and _snapshot_digest(self.path) == self.digest
        except (OSError, SourceSnapshotError, ValueError):
            return False

    def cleanup(self) -> None:
        try:
            self._temporary_directory.cleanup()
        except Exception as exc:
            raise SourceSnapshotError(
                "SNAPSHOT_CLEANUP_FAILED", "Temporary source snapshot could not be removed"
            ) from exc

    def __enter__(self) -> SourceSnapshot:
        return self

    def __exit__(self, exc_type, exc, traceback) -> bool:
        self.cleanup()
        return False


class SourceSnapshotResolver:
    """Export a filtered snapshot for one operator-configured trusted repo."""

    def __init__(
        self,
        repository_path: str | Path,
        *,
        allowlisted_refs: tuple[str, ...] | list[str],
        snapshot_parent: str | Path | None = None,
        secret_scanner: SecretScanner | None = None,
        git_timeout_seconds: int = 30,
    ) -> None:
        self.repository_path = Path(repository_path).expanduser().resolve(strict=True)
        if not self.repository_path.is_dir() or not (self.repository_path / ".git").exists():
            raise SourceSnapshotError(
                "SOURCE_REPOSITORY_UNAVAILABLE", "Configured source repository is unavailable"
            )
        self.allowlisted_refs = tuple(allowlisted_refs)
        self.snapshot_parent = (
            Path(snapshot_parent).expanduser().resolve(strict=False)
            if snapshot_parent is not None
            else Path(tempfile.gettempdir()).resolve(strict=True)
        )
        self.secret_scanner = secret_scanner or PatternSecretScanner()
        self.git_timeout_seconds = git_timeout_seconds
        if not self.allowlisted_refs:
            raise SourceSnapshotError(
                "SOURCE_REF_NOT_CONFIGURED", "No trusted source ref is configured"
            )
        if _is_within(self.snapshot_parent, self.repository_path):
            raise SourceSnapshotError(
                "UNSAFE_SNAPSHOT_LOCATION", "Snapshot location must be outside the repository"
            )

    def resolve(
        self,
        *,
        repository_identity: str,
        requested_revision: str,
        investigation_source_revision: str | None,
    ) -> SourceSnapshot:
        if repository_identity != TRUSTED_REPOSITORY_ID:
            raise SourceSnapshotError(
                "UNKNOWN_REPOSITORY", "Requested source repository is not trusted"
            )
        if not _SHA_RE.fullmatch(requested_revision or ""):
            raise SourceSnapshotError(
                "INVALID_SOURCE_REVISION", "A full immutable Git commit SHA is required"
            )
        if not _SHA_RE.fullmatch(investigation_source_revision or ""):
            raise SourceSnapshotError(
                "INVESTIGATION_REVISION_UNAVAILABLE",
                "Persisted Investigation source revision is unavailable",
            )
        if requested_revision.lower() != investigation_source_revision.lower():
            raise SourceSnapshotError(
                "SOURCE_REVISION_MISMATCH",
                "Requested revision does not match the persisted Investigation revision",
            )

        commit_sha = self._verify_commit(requested_revision.lower())
        if not self._is_allowlisted(commit_sha):
            raise SourceSnapshotError(
                "SOURCE_REVISION_NOT_ALLOWLISTED", "Source revision is not on a trusted ref"
            )

        try:
            self.snapshot_parent.mkdir(parents=True, exist_ok=True)
            temporary = tempfile.TemporaryDirectory(
                prefix="greenfield-snapshot-", dir=self.snapshot_parent
            )
        except Exception as exc:
            raise SourceSnapshotError(
                "SNAPSHOT_UNAVAILABLE", "Temporary source snapshot could not be created"
            ) from exc
        try:
            root = Path(temporary.name).resolve(strict=True)
            if _is_within(root, self.repository_path):
                raise SourceSnapshotError(
                    "UNSAFE_SNAPSHOT_LOCATION", "Snapshot location must be outside the repository"
                )
            archive = self._read_archive(commit_sha)
            if len(archive) > _MAX_ARCHIVE_BYTES:
                raise SourceSnapshotError(
                    "SOURCE_SNAPSHOT_TOO_LARGE", "Committed source snapshot exceeds its size limit"
                )
            self._extract_filtered_archive(io.BytesIO(archive), root)
            digest = _snapshot_digest(root)
            return SourceSnapshot(
                repository_identity=TRUSTED_REPOSITORY_ID,
                commit_sha=commit_sha,
                source_revision=commit_sha,
                digest=digest,
                exclusion_policy_version=EXCLUSION_POLICY_VERSION,
                path=root,
                _temporary_directory=temporary,
            )
        except SourceSnapshotError:
            _cleanup_on_error(temporary)
            raise
        except Exception as exc:
            _cleanup_on_error(temporary)
            raise SourceSnapshotError(
                "SOURCE_SNAPSHOT_UNAVAILABLE", "Committed source snapshot could not be assessed"
            ) from exc

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
        env = os.environ.copy()
        # Never let ambient Git variables redirect this supposedly fixed local
        # checkout to a caller-selected worktree, object store, or config.
        for key in tuple(env):
            if key.startswith("GIT_"):
                env.pop(key, None)
        env.update(
            {
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_OPTIONAL_LOCKS": "0",
                "GIT_TERMINAL_PROMPT": "0",
            }
        )
        try:
            result = subprocess.run(
                [
                    "git",
                    "-c",
                    f"safe.directory={self.repository_path}",
                    "-C",
                    str(self.repository_path),
                    *args,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.git_timeout_seconds,
                check=False,
                env=env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SourceSnapshotError(
                "SOURCE_REPOSITORY_UNAVAILABLE", "Trusted source repository could not be read"
            ) from exc
        if check and result.returncode != 0:
            raise SourceSnapshotError(
                "SOURCE_REPOSITORY_UNAVAILABLE", "Trusted source repository could not be verified"
            )
        return result

    def _verify_commit(self, revision: str) -> str:
        object_format = self._git("rev-parse", "--show-object-format").stdout.decode().strip()
        expected_length = {"sha1": 40, "sha256": 64}.get(object_format)
        if expected_length != len(revision):
            raise SourceSnapshotError(
                "INVALID_SOURCE_REVISION", "Commit SHA length does not match repository format"
            )
        result = self._git(
            "rev-parse", "--verify", "--quiet", "--end-of-options", f"{revision}^{{commit}}",
            check=False,
        )
        if result.returncode != 0:
            raise SourceSnapshotError("SOURCE_COMMIT_NOT_FOUND", "Source commit was not found")
        canonical = result.stdout.decode("ascii", errors="strict").strip().lower()
        if canonical != revision:
            raise SourceSnapshotError(
                "INVALID_SOURCE_REVISION", "Requested revision is not a canonical commit SHA"
            )
        return canonical

    def _is_allowlisted(self, commit_sha: str) -> bool:
        for ref in self.allowlisted_refs:
            if not ref.startswith(("refs/heads/", "refs/tags/")):
                raise SourceSnapshotError(
                    "INVALID_SOURCE_REF", "Configured source ref is not an allowed Git ref"
                )
            valid = self._git("check-ref-format", ref, check=False)
            if valid.returncode != 0:
                raise SourceSnapshotError(
                    "INVALID_SOURCE_REF", "Configured source ref is invalid"
                )
            target = self._git(
                "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}",
                check=False,
            )
            if target.returncode == 0:
                ancestor = self._git(
                    "merge-base", "--is-ancestor", commit_sha, ref, check=False
                )
                if ancestor.returncode == 0:
                    return True
                if ancestor.returncode not in (1,):
                    raise SourceSnapshotError(
                        "SOURCE_REPOSITORY_UNAVAILABLE", "Trusted source ref could not be checked"
                    )
        return False

    def _read_archive(self, commit_sha: str) -> bytes:
        return self._git("archive", "--format=tar", commit_sha).stdout

    def _extract_filtered_archive(self, archive: BinaryIO, root: Path) -> None:
        files: dict[str, tuple[Path, int]] = {}
        symlinks: list[tuple[str, str]] = []
        directories: set[str] = set()
        seen_paths: set[str] = set()
        total_bytes = 0
        try:
            with tarfile.open(fileobj=archive, mode="r|*") as tar:
                for member in tar:
                    relative = _safe_member_path(member.name, is_directory=member.isdir())
                    if relative is None:
                        raise SourceSnapshotError(
                            "UNSAFE_SOURCE_PATH", "Committed source contains an unsafe path"
                        )
                    path_string = relative.as_posix()
                    if path_string in seen_paths:
                        raise SourceSnapshotError(
                            "UNSAFE_SOURCE_PATH", "Committed source contains duplicate paths"
                        )
                    seen_paths.add(path_string)
                    excluded = _is_excluded(relative)
                    if member.issym():
                        if not _safe_symlink_target(relative, member.linkname):
                            raise SourceSnapshotError(
                                "UNSAFE_SOURCE_SYMLINK", "Committed source contains an escaping symlink"
                            )
                        if not excluded:
                            symlinks.append((path_string, member.linkname))
                        continue
                    if member.islnk() or not (member.isdir() or member.isfile()):
                        raise SourceSnapshotError(
                            "UNSAFE_SOURCE_ENTRY", "Committed source contains an unsupported entry"
                        )
                    if excluded:
                        continue
                    if member.isdir():
                        directories.add(path_string)
                        _make_safe_directories(root, relative)
                        continue
                    if len(files) + len(symlinks) >= _MAX_FILES:
                        raise SourceSnapshotError(
                            "SOURCE_SNAPSHOT_TOO_LARGE", "Committed source has too many files"
                        )
                    stream = tar.extractfile(member)
                    if stream is None:
                        raise SourceSnapshotError(
                            "SOURCE_SCAN_UNAVAILABLE", "Committed source file could not be read"
                        )
                    with stream:
                        content = stream.read(_MAX_FILE_BYTES + 1)
                    if len(content) > _MAX_FILE_BYTES:
                        raise SourceSnapshotError(
                            "SOURCE_SNAPSHOT_TOO_LARGE", "Committed source file exceeds its size limit"
                        )
                    total_bytes += len(content)
                    if total_bytes > _MAX_ARCHIVE_BYTES:
                        raise SourceSnapshotError(
                            "SOURCE_SNAPSHOT_TOO_LARGE", "Committed source snapshot exceeds its size limit"
                        )
                    try:
                        findings = self.secret_scanner.scan(path_string, content)
                    except Exception as exc:
                        raise SourceSnapshotError(
                            "SECRET_SCAN_UNAVAILABLE", "Committed source could not be safely scanned"
                        ) from exc
                    if findings:
                        raise SourceSnapshotError(
                            "SOURCE_SECRET_DETECTED", "Committed source contains sensitive material"
                        )
                    _make_safe_directories(root, relative.parent)
                    destination = _safe_destination(root, relative)
                    destination.write_bytes(content)
                    executable = bool(member.mode & 0o111)
                    destination.chmod(0o755 if executable else 0o644)
                    files[path_string] = (destination, 0o755 if executable else 0o644)
        except SourceSnapshotError:
            raise
        except Exception as exc:
            raise SourceSnapshotError(
                "SOURCE_SCAN_UNAVAILABLE", "Committed source archive could not be assessed safely"
            ) from exc

        for relative_name, linkname in symlinks:
            relative = PurePosixPath(relative_name)
            _make_safe_directories(root, relative.parent)
            destination = _safe_destination(root, relative)
            try:
                os.symlink(linkname, destination)
            except (OSError, NotImplementedError) as exc:
                raise SourceSnapshotError(
                    "SOURCE_SYMLINK_UNAVAILABLE", "Committed source symlink could not be materialized"
                ) from exc
        root_real = root.resolve(strict=True)
        for relative_name, _ in symlinks:
            link_path = root / Path(*PurePosixPath(relative_name).parts)
            try:
                resolved = link_path.resolve(strict=True)
                resolved.relative_to(root_real)
            except (OSError, RuntimeError, ValueError) as exc:
                raise SourceSnapshotError(
                    "UNSAFE_SOURCE_SYMLINK", "Committed source contains an escaping or dangling symlink"
                ) from exc
        for relative_name, _ in files.values():
            try:
                relative_name.resolve(strict=True).relative_to(root_real)
            except (OSError, RuntimeError, ValueError) as exc:
                raise SourceSnapshotError(
                    "UNSAFE_SOURCE_PATH", "Committed source path escaped the snapshot"
                ) from exc


def resolver_from_settings(settings) -> SourceSnapshotResolver:
    """Build the resolver from operator-only settings; caller input is not used."""
    repository_path = settings.validation_source_repository_path
    refs = tuple(
        ref.strip()
        for ref in settings.validation_source_allowlisted_refs.split(",")
        if ref.strip()
    )
    if not repository_path:
        raise SourceSnapshotError(
            "SOURCE_REPOSITORY_UNAVAILABLE", "Trusted source repository is not configured"
        )
    return SourceSnapshotResolver(
        repository_path,
        allowlisted_refs=refs,
        snapshot_parent=settings.validation_source_snapshot_parent or None,
    )


def _safe_member_path(name: str, *, is_directory: bool = False) -> PurePosixPath | None:
    if not name or "\x00" in name or "\\" in name or name.startswith("/"):
        return None
    normalized = name[:-1] if is_directory and name.endswith("/") else name
    parts = normalized.split("/")
    if not parts or any(part in ("", ".", "..") for part in parts):
        return None
    if re.fullmatch(r"[A-Za-z]:.*", parts[0]):
        return None
    return PurePosixPath(*parts)


def _safe_symlink_target(link_path: PurePosixPath, target: str) -> bool:
    if not target or "\x00" in target or "\\" in target or target.startswith("/"):
        return False
    if re.fullmatch(r"[A-Za-z]:.*", target):
        return False
    stack = list(link_path.parent.parts)
    for part in target.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if not stack:
                return False
            stack.pop()
        else:
            stack.append(part)
    return True


def _is_excluded(path: PurePosixPath) -> bool:
    parts = tuple(part.lower() for part in path.parts)
    excluded_directories = {
        ".git", ".aws", ".ssh", ".venv", "venv", "env", ".tox", "node_modules",
        ".npm", ".pip", ".uv", ".yarn", ".gradle", ".terraform", "bower_components",
        ".next", ".vite", ".turbo", ".parcel-cache", "__pypackages__", "pip-cache",
        "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache",
        "site-packages", "dist", "build", "coverage", "htmlcov", "logs", "log",
        "tmp", "temp", "test-results", "artifacts", "generated",
    }
    credential_names = {
        "credentials", ".netrc", ".npmrc", ".pypirc", "secrets", "secret", "keys",
        "private_keys", "key_material",
    }
    for part in parts:
        if part in excluded_directories or part in credential_names:
            return True
        if part == ".env" or part.startswith(".env.") or part == ".envrc":
            return True
        if "credential" in part or (
            "secret" in part and part.endswith((".json", ".yaml", ".yml"))
        ):
            return True
    basename = parts[-1]
    if basename.endswith((
        ".pem", ".key", ".p8", ".p12", ".pfx", ".jks", ".keystore", ".secret", ".token",
        ".log", ".tmp", ".temp", ".bak", ".orig", ".db", ".sqlite", ".sqlite3",
        ".sqlite-wal", ".sqlite-shm", ".pyc", ".pyo", ".tsbuildinfo", ".out", ".err",
    )):
        return True
    if basename == ".coverage" or basename.startswith(".coverage.") or basename == "coverage.xml":
        return True
    if any(marker in basename for marker in ("api_key", "apikey", "access_token", "_credentials")):
        return True
    return False


def _safe_destination(root: Path, relative: PurePosixPath) -> Path:
    destination = root.joinpath(*relative.parts)
    parent = destination.parent.resolve(strict=True)
    root_real = root.resolve(strict=True)
    try:
        parent.relative_to(root_real)
    except ValueError as exc:
        raise SourceSnapshotError(
            "UNSAFE_SOURCE_PATH", "Committed source path escaped the snapshot"
        ) from exc
    return destination


def _make_safe_directories(root: Path, relative: PurePosixPath) -> None:
    current = root
    for part in relative.parts:
        current = current / part
        if current.exists() and (current.is_symlink() or not current.is_dir()):
            raise SourceSnapshotError(
                "UNSAFE_SOURCE_PATH", "Committed source path conflicts with an existing entry"
            )
        current.mkdir(exist_ok=True)


def _snapshot_digest(root: Path) -> str:
    entries: list[tuple[str, str, int, bytes | Path]] = []
    for current, directories, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        directories.sort()
        filenames.sort()
        # Symlinked directories are manifest entries, not traversal points.
        for name in list(directories):
            candidate = current_path / name
            if candidate.is_symlink():
                directories.remove(name)
                rel = candidate.relative_to(root).as_posix()
                entries.append((rel, "symlink", 0, os.readlink(candidate).encode("utf-8")))
        for name in filenames:
            candidate = current_path / name
            rel = candidate.relative_to(root).as_posix()
            if candidate.is_symlink():
                entries.append((rel, "symlink", 0, os.readlink(candidate).encode("utf-8")))
            elif candidate.is_file():
                mode = 0o755 if candidate.stat().st_mode & stat.S_IXUSR else 0o644
                entries.append((rel, "file", mode, candidate))
            else:
                raise SourceSnapshotError(
                    "SOURCE_SCAN_UNAVAILABLE", "Snapshot contains an unsupported filesystem entry"
                )
    digest = hashlib.sha256()
    for name, kind, mode, value in sorted(entries, key=lambda entry: entry[0]):
        path_bytes = name.encode("utf-8")
        digest.update(kind.encode("ascii") + b"\0")
        digest.update(len(path_bytes).to_bytes(8, "big") + path_bytes)
        digest.update(mode.to_bytes(4, "big"))
        if isinstance(value, Path):
            size = value.stat().st_size
            digest.update(size.to_bytes(8, "big"))
            with value.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
        else:
            digest.update(len(value).to_bytes(8, "big") + value)
    return digest.hexdigest()


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _cleanup_on_error(temporary: tempfile.TemporaryDirectory[str]) -> None:
    try:
        temporary.cleanup()
    except Exception as exc:
        raise SourceSnapshotError(
            "SNAPSHOT_CLEANUP_FAILED", "Temporary source snapshot could not be removed"
        ) from exc
