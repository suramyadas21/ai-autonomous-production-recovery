"""Structural and path validation for provider-generated unified diffs."""

from __future__ import annotations

import re

from patch_validation.patch_generation.schemas import (
    PatchGenerationOutput,
    PatchGenerationRequest,
    validate_relative_file_path,
)

_DIFF_HEADER = re.compile(r"^diff --git a/([^ \t]+) b/([^ \t]+)$")
_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$")
_INDEX_LINE = re.compile(r"^index [0-9a-fA-F]+\.\.[0-9a-fA-F]+(?: \d+)?$")


class InvalidPatchOutputError(ValueError):
    """Provider output violates the supported patch contract."""


def validate_patch_output(
    output: PatchGenerationOutput,
    request: PatchGenerationRequest,
    *,
    max_output_bytes: int,
) -> None:
    if output.source_revision != request.source_revision:
        raise InvalidPatchOutputError("Patch source revision does not match request")
    if len(output.patch_diff.encode("utf-8")) > max_output_bytes:
        raise InvalidPatchOutputError("Patch output exceeds configured size limit")
    validate_unified_diff(output.patch_diff, {item.path for item in request.source_context})


def validate_unified_diff(patch_diff: str, permitted_paths: set[str]) -> None:
    """Accept textual, modifying unified diffs limited to supplied source files."""

    if not patch_diff or "\x00" in patch_diff:
        raise InvalidPatchOutputError("Patch diff is empty or invalid")
    lines = patch_diff.splitlines()
    if any(line.startswith(("GIT binary patch", "Binary files ")) for line in lines):
        raise InvalidPatchOutputError("Binary patches are unsupported")

    index = 0
    file_count = 0
    while index < len(lines):
        match = _DIFF_HEADER.fullmatch(lines[index])
        if match is None:
            raise InvalidPatchOutputError("Patch diff header is malformed")
        old_path = _validate_diff_path(match.group(1))
        new_path = _validate_diff_path(match.group(2))
        if old_path != new_path or old_path not in permitted_paths:
            raise InvalidPatchOutputError("Patch references a file outside supplied source context")
        index += 1

        if index < len(lines) and _INDEX_LINE.fullmatch(lines[index]):
            index += 1
        if index >= len(lines) or lines[index] != f"--- a/{old_path}":
            raise InvalidPatchOutputError("Patch is missing its old-file header")
        index += 1
        if index >= len(lines) or lines[index] != f"+++ b/{new_path}":
            raise InvalidPatchOutputError("Patch is missing its new-file header")
        index += 1

        hunk_count = 0
        changed = False
        while index < len(lines) and lines[index].startswith("@@ "):
            hunk = _HUNK_HEADER.fullmatch(lines[index])
            if hunk is None:
                raise InvalidPatchOutputError("Patch hunk header is malformed")
            old_remaining = int(hunk.group(2) or "1")
            new_remaining = int(hunk.group(4) or "1")
            if old_remaining == 0 and new_remaining == 0:
                raise InvalidPatchOutputError("Empty patch hunks are unsupported")
            index += 1

            while old_remaining > 0 or new_remaining > 0:
                if index >= len(lines):
                    raise InvalidPatchOutputError("Patch hunk is incomplete")
                line = lines[index]
                if line.startswith(" "):
                    old_remaining -= 1
                    new_remaining -= 1
                elif line.startswith("-"):
                    old_remaining -= 1
                    changed = True
                elif line.startswith("+"):
                    new_remaining -= 1
                    changed = True
                else:
                    raise InvalidPatchOutputError("Patch hunk contains an invalid line")
                if old_remaining < 0 or new_remaining < 0:
                    raise InvalidPatchOutputError("Patch hunk line counts are inconsistent")
                index += 1

            while index < len(lines) and lines[index].startswith("\\ No newline at end of file"):
                index += 1
            hunk_count += 1

        if not hunk_count or not changed:
            raise InvalidPatchOutputError("Patch file has no supported changes")
        file_count += 1
        if index < len(lines) and not lines[index].startswith("diff --git "):
            raise InvalidPatchOutputError("Patch contains unsupported diff metadata")

    if file_count == 0:
        raise InvalidPatchOutputError("Patch contains no files")


def _validate_diff_path(path: str) -> str:
    try:
        return validate_relative_file_path(path)
    except ValueError as exc:
        raise InvalidPatchOutputError("Patch file path is unsafe") from exc
