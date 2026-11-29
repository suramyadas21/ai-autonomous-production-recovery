"""Safety and lifecycle tests for committed Greenfield source snapshots."""

from __future__ import annotations

import io
import inspect
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

import pytest

from patch_validation.validation.source_snapshot import (
    PatternSecretScanner,
    SourceSnapshotError,
    SourceSnapshotResolver,
    TRUSTED_REPOSITORY_ID,
    _contains_private_key_block,
    _safe_member_path,
    _safe_symlink_target,
)
import patch_validation.validation.source_snapshot as source_snapshot_module


def test_approved_aws_fixture_exception_is_exactly_path_and_fingerprint_scoped():
    scanner = PatternSecretScanner()
    approved_path = "tests/unit/ai_investigation/test_evidence_redaction.py"
    value = b"AKIA" + b"TEST" * 4
    modified_value = value[:-1] + bytes((value[-1] ^ 1,))

    assert scanner.scan(approved_path, value) == []
    assert scanner.scan("tests/elsewhere/test_fixture.py", value) == ["aws_access_key"]
    assert scanner.scan(approved_path, modified_value) == ["aws_access_key"]


def test_dynamically_constructed_aws_credential_is_detected():
    scanner = PatternSecretScanner()
    value = b"ASIA" + b"DEMO" * 4

    assert scanner.scan("tests/example.py", value) == ["aws_access_key"]


def test_credential_assignment_detection_rejects_new_values_and_ignores_short_sentinels():
    scanner = PatternSecretScanner()
    credential_assignment = b"api" + b"_key=" + b"NEW_CREDENTIAL_" + b"VALUE_123"

    assert scanner.scan("tests/example.py", credential_assignment) == [
        "credential_assignment"
    ]
    assert scanner.scan(
        "tests/example.py",
        b"api_key=KEY_SENTINEL password=PASS_SENTINEL client_secret=PROV_SENTINEL",
    ) == []


def test_complete_synthetic_pem_private_key_block_is_detected():
    header = b"-----" + b"BEGIN " + b"PRIVATE" + b" KEY" + b"-----"
    footer = b"-----" + b"END " + b"PRIVATE" + b" KEY" + b"-----"
    body = b"QUJD" * 20
    pem_block = header + b"\n" + body + b"\n" + footer + b"\n"

    assert _contains_private_key_block(pem_block)
    assert PatternSecretScanner().scan("tests/example.pem", pem_block) == ["private_key"]
    assert not _contains_private_key_block(
        header + b"\n" + b"%%%=" + b"\n" + footer + b"\n"
    )
    assert not _contains_private_key_block(
        header + b"\n" + body + b"\n" + footer.replace(b"PRIVATE", b"PUBLIC") + b"\n"
    )


def test_scanner_pattern_definitions_do_not_look_like_private_key_material():
    scanner_source = inspect.getsource(source_snapshot_module).encode("utf-8")

    assert PatternSecretScanner().scan(
        "services/patch-validation/src/patch_validation/validation/source_snapshot.py",
        scanner_source,
    ) == []


class NoSecretsScanner:
    def scan(self, path: str, content: bytes) -> list[str]:
        return []


def _git(path: Path, *args: str, input_bytes: bytes | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return result.stdout.decode("utf-8").strip()


@pytest.fixture
def source_repo(tmp_path: Path) -> tuple[Path, str, Path]:
    repository = tmp_path / "trusted-repo"
    repository.mkdir()
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(repository)], check=True)
    _git(repository, "config", "user.email", "snapshot-test@example.invalid")
    _git(repository, "config", "user.name", "Snapshot Test")
    files = {
        "src/app.py": b"print('committed')\n",
        ".env": b"API_TOKEN=not-a-secret-placeholder\n",
        ".env.example": b"API_TOKEN=replace-me\n",
        "config/credentials.json": b"{\"user\": \"demo\"}\n",
        "src/private.pem": b"private material\n",
        ".venv/lib/module.py": b"generated environment\n",
        "node_modules/example/index.js": b"generated dependency\n",
        "build/generated.py": b"generated output\n",
        "logs/service.log": b"log output\n",
        "data/state.sqlite3": b"database bytes\n",
        "docs/readme.txt": b"retained documentation\n",
    }
    for name, content in files.items():
        target = repository / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    _git(repository, "add", "--all")
    _git(repository, "commit", "--quiet", "-m", "source snapshot fixture")
    commit = _git(repository, "rev-parse", "HEAD")
    return repository, commit, tmp_path / "snapshots"


def _resolver(repository: Path, snapshot_parent: Path, *, scanner=None) -> SourceSnapshotResolver:
    return SourceSnapshotResolver(
        repository,
        allowlisted_refs=("refs/heads/main",),
        snapshot_parent=snapshot_parent,
        secret_scanner=scanner,
    )


def _resolve(resolver: SourceSnapshotResolver, commit: str, *, identity=TRUSTED_REPOSITORY_ID):
    return resolver.resolve(
        repository_identity=identity,
        requested_revision=commit,
        investigation_source_revision=commit,
    )


def test_resolves_full_commit_into_filtered_disposable_snapshot(source_repo):
    repository, commit, parent = source_repo
    resolver = _resolver(repository, parent)

    snapshot = _resolve(resolver, commit)
    try:
        assert snapshot.repository_identity == "greenfield-demo"
        assert snapshot.commit_sha == commit
        assert snapshot.source_revision == commit
        assert len(snapshot.digest) == 64
        assert snapshot.exclusion_policy_version
        assert snapshot.path.is_dir()
        assert snapshot.path != repository
        assert (snapshot.path / "src/app.py").read_bytes() == b"print('committed')\n"
        assert (snapshot.path / "docs/readme.txt").exists()
        assert not (snapshot.path / ".env").exists()
        assert not (snapshot.path / ".env.example").exists()
        assert not (snapshot.path / "config/credentials.json").exists()
        assert not (snapshot.path / "src/private.pem").exists()
        assert not (snapshot.path / ".venv").exists()
        assert not (snapshot.path / "node_modules").exists()
        assert not (snapshot.path / "build").exists()
        assert not (snapshot.path / "logs").exists()
        assert not (snapshot.path / "data/state.sqlite3").exists()
        assert not (snapshot.path / ".git").exists()
    finally:
        snapshot.cleanup()
    assert not snapshot.path.exists()


def test_unknown_repository_identity_is_rejected(source_repo):
    repository, commit, parent = source_repo
    with pytest.raises(SourceSnapshotError, match="not trusted") as error:
        _resolve(_resolver(repository, parent), commit, identity="other-repo")
    assert error.value.category == "UNKNOWN_REPOSITORY"


@pytest.mark.parametrize("revision", ["", "abc123", "0" * 40 + "0", "z" * 40])
def test_invalid_or_incomplete_commit_sha_is_rejected(source_repo, revision):
    repository, _, parent = source_repo
    with pytest.raises(SourceSnapshotError):
        _resolver(repository, parent).resolve(
            repository_identity=TRUSTED_REPOSITORY_ID,
            requested_revision=revision,
            investigation_source_revision=revision,
        )


def test_investigation_revision_mismatch_is_rejected_before_git_access(source_repo):
    repository, commit, parent = source_repo
    with pytest.raises(SourceSnapshotError) as error:
        _resolver(repository, parent).resolve(
            repository_identity=TRUSTED_REPOSITORY_ID,
            requested_revision=commit,
            investigation_source_revision="1" * 40,
        )
    assert error.value.category == "SOURCE_REVISION_MISMATCH"


def test_missing_full_commit_is_rejected(source_repo):
    repository, _, parent = source_repo
    missing = "f" * 40
    with pytest.raises(SourceSnapshotError) as error:
        _resolve(_resolver(repository, parent), missing)
    assert error.value.category == "SOURCE_COMMIT_NOT_FOUND"


def test_revision_must_be_reachable_from_operator_allowlisted_ref(source_repo):
    repository, commit, parent = source_repo
    resolver = SourceSnapshotResolver(
        repository,
        allowlisted_refs=("refs/heads/not-configured",),
        snapshot_parent=parent,
        secret_scanner=NoSecretsScanner(),
    )
    with pytest.raises(SourceSnapshotError) as error:
        _resolve(resolver, commit)
    assert error.value.category == "SOURCE_REVISION_NOT_ALLOWLISTED"


def test_secret_detection_blocks_and_cleans_snapshot(source_repo):
    repository, _, parent = source_repo
    secret = b"OPENAI_API_KEY=sk-proj-" + b"A" * 48 + b"\n"
    (repository / "src/exposed.py").write_bytes(secret)
    _git(repository, "add", "src/exposed.py")
    _git(repository, "commit", "--quiet", "-m", "add synthetic secret")
    commit = _git(repository, "rev-parse", "HEAD")

    with pytest.raises(SourceSnapshotError) as error:
        _resolve(_resolver(repository, parent), commit)
    assert error.value.category == "SOURCE_SECRET_DETECTED"
    assert not parent.exists() or list(parent.iterdir()) == []


def test_secret_scanner_failure_fails_closed_and_cleans_snapshot(source_repo):
    repository, commit, parent = source_repo

    class BrokenScanner:
        def scan(self, path: str, content: bytes) -> list[str]:
            raise RuntimeError("scanner details must not escape")

    with pytest.raises(SourceSnapshotError) as error:
        _resolve(_resolver(repository, parent, scanner=BrokenScanner()), commit)
    assert error.value.category == "SECRET_SCAN_UNAVAILABLE"
    assert "scanner details" not in str(error.value)
    assert not parent.exists() or list(parent.iterdir()) == []


@pytest.mark.parametrize(
    "name",
    ["../escape", "/absolute", "C:/drive", "a\\..\\escape", "a/./b", "a//b"],
)
def test_unsafe_archive_paths_are_rejected(name):
    assert _safe_member_path(name) is None


def test_escaping_symlink_is_rejected_in_commit_and_tar_path_helper(source_repo):
    repository, _, parent = source_repo
    blob = _git(repository, "hash-object", "-w", "--stdin", input_bytes=b"../../outside")
    _git(repository, "update-index", "--add", "--cacheinfo", f"120000,{blob},src/escape-link")
    _git(repository, "commit", "--quiet", "-m", "add escaping symlink")
    commit = _git(repository, "rev-parse", "HEAD")

    with pytest.raises(SourceSnapshotError) as error:
        _resolve(_resolver(repository, parent, scanner=NoSecretsScanner()), commit)
    assert error.value.category == "UNSAFE_SOURCE_SYMLINK"
    assert not parent.exists() or list(parent.iterdir()) == []
    assert not _safe_symlink_target(PurePosixPath("src/link"), "../../outside")
    assert _safe_symlink_target(PurePosixPath("src/link"), "app.py")


def test_tar_traversal_member_is_rejected(source_repo):
    repository, _, parent = source_repo
    resolver = _resolver(repository, parent, scanner=NoSecretsScanner())
    root = parent / "manual-root"
    root.mkdir(parents=True)
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        member = tarfile.TarInfo("../escape")
        member.size = 1
        archive.addfile(member, io.BytesIO(b"x"))
    with pytest.raises(SourceSnapshotError) as error:
        resolver._extract_filtered_archive(io.BytesIO(data.getvalue()), root)
    assert error.value.category == "UNSAFE_SOURCE_PATH"
    assert not (parent / "escape").exists()


def test_digest_is_stable_and_working_tree_is_never_exported(source_repo):
    repository, commit, parent = source_repo
    working_only = repository / "working-only.txt"
    working_only.write_text("not part of commit", encoding="utf-8")
    before = _git(repository, "status", "--porcelain=v1", "--untracked-files=all")
    resolver = _resolver(repository, parent, scanner=NoSecretsScanner())

    first = _resolve(resolver, commit)
    first_digest = first.digest
    first_path = first.path
    with first:
        assert not (first.path / "working-only.txt").exists()
    second = _resolve(resolver, commit)
    try:
        assert second.digest == first_digest
        assert not first_path.exists()
    finally:
        second.cleanup()
    after = _git(repository, "status", "--porcelain=v1", "--untracked-files=all")
    assert after == before


def test_failure_after_snapshot_creation_cleans_temporary_directory(source_repo, monkeypatch):
    repository, commit, parent = source_repo
    resolver = _resolver(repository, parent, scanner=NoSecretsScanner())

    def malformed_archive(_commit: str) -> bytes:
        return b"not a tar archive"

    monkeypatch.setattr(resolver, "_read_archive", malformed_archive)
    with pytest.raises(SourceSnapshotError):
        _resolve(resolver, commit)
    assert not parent.exists() or list(parent.iterdir()) == []


def test_symlink_target_absolute_and_windows_paths_are_rejected():
    link = PurePosixPath("folder/link")
    assert not _safe_symlink_target(link, "/outside")
    assert not _safe_symlink_target(link, "C:/outside")
    assert not _safe_symlink_target(link, "..\\outside")
