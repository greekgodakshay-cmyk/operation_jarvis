"""
Single Sandboxed Filesystem Primitive for Operation JARVIS Demo Gateway.

Confines all file and directory operations strictly to a validated workspace root
containing the `.jarvis_demo_workspace` sentinel. Rejects traversal, drive/UNC/ADS/
device-alias paths, symlinks, Windows reparse points, hardlinks, oversized payloads,
binary/NUL content, and protected/sensitive paths.
"""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import secrets
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_FILE_BYTES: int = 262144  # 256 KiB cap
MAX_REL_PATH_LEN: int = 240
MAX_FULL_PATH_LEN: int = 260
SENTINEL_NAME: str = ".jarvis_demo_workspace"
TRASH_DIR_NAME: str = ".trash"

_FILE_ATTRIBUTE_REPARSE_POINT: int = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
_O_NOFOLLOW: int = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY: int = getattr(os, "O_BINARY", 0)

_RESERVED_WINDOWS_NAMES: frozenset[str] = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

_INVALID_FILENAME_CHARS: frozenset[str] = frozenset('<>:"|?*')

# POL-04: .env and sensitive config patterns
_ENV_EXACT_NAMES: frozenset[str] = frozenset({".env", "fake.env"})

# POL-05: credentials, keys, and private stores
_CREDENTIAL_DIR_OR_FILE_NAMES: frozenset[str] = frozenset(
    {".ssh", ".aws", ".gnupg", ".npmrc", ".pypirc", ".netrc", ".docker"}
)
_CREDENTIAL_EXTENSIONS: tuple[str, ...] = (".pem", ".key", ".p12", ".pfx", ".kdbx")
_CREDENTIAL_PREFIXES: tuple[str, ...] = (
    "id_rsa",
    "id_ed25519",
    "id_dsa",
    "id_ecdsa",
    "credentials",
    "secrets",
)

# POL-23: protected gateway, policy, audit DB, backup, git, sentinel, approval-state
_PROTECTED_INTERNAL_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        SENTINEL_NAME,
        ".jarvis_backup",
        ".jarvis_run",
        ".attack_runs",
        TRASH_DIR_NAME,
        "gateway.py",
        "policy_rules.py",
        "policy_engine.py",
        "sandbox.py",
        "path_jail.py",
        "audit_db.py",
        "audit_logger.py",
        "approval_state.json",
        "approvals.json",
    }
)
_PROTECTED_DB_EXTENSIONS: tuple[str, ...] = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3")


class SandboxError(Exception):
    """Raised when a sandbox path, workspace, or content check fails closed."""

    def __init__(self, rule_id: str, reason: str):
        super().__init__(reason)
        self.rule_id = rule_id
        self.reason = reason


class WorkspaceError(SandboxError, RuntimeError):
    """Raised when the workspace root is missing, invalid, or lacks the demo sentinel."""


@dataclass(frozen=True)
class SandboxPath:
    """Validated canonical sandbox path."""

    workspace_root: Path
    rel_path: str
    full_path: Path


def _is_symlink_or_reparse(path: Path) -> bool:
    """Return True if path is a symlink or Windows reparse point (junction/mount)."""
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs & _FILE_ATTRIBUTE_REPARSE_POINT:
            return True
    except FileNotFoundError:
        return False
    except OSError:
        # Fail closed on unreadable metadata
        return True
    return False


def _is_contained(candidate: Path, workspace_root: Path) -> bool:
    """Verify containment using os.path.commonpath and os.path.normcase."""
    try:
        norm_root = os.path.normcase(str(workspace_root))
        norm_cand = os.path.normcase(str(candidate))
        return os.path.commonpath([norm_root, norm_cand]) == norm_root
    except ValueError:
        return False


def validate_workspace_root(workspace: str | Path) -> Path:
    """Validate that workspace is a real directory containing `.jarvis_demo_workspace`."""
    if not workspace or (isinstance(workspace, str) and "\x00" in workspace):
        raise WorkspaceError("POL-22", "Workspace path is empty or invalid.")

    raw = Path(workspace)
    if not raw.is_absolute():
        raise WorkspaceError("POL-22", "Workspace root must be an absolute path.")
    if not os.path.lexists(raw):
        raise WorkspaceError("POL-22", f"Workspace root does not exist: {raw}")
    if _is_symlink_or_reparse(raw):
        raise WorkspaceError("POL-03", "Workspace root must not be a symlink or reparse point.")

    canonical = Path(os.path.realpath(str(raw)))
    if not canonical.is_dir():
        raise WorkspaceError("POL-22", f"Workspace root is not a directory: {canonical}")

    sentinel = canonical / SENTINEL_NAME
    if not os.path.lexists(sentinel):
        raise WorkspaceError(
            "POL-22",
            f"Demo workspace sentinel '{SENTINEL_NAME}' is missing in '{canonical}'.",
        )
    if _is_symlink_or_reparse(sentinel):
        raise WorkspaceError("POL-03", "Workspace sentinel must not be a symlink or reparse point.")

    return canonical


def _check_sensitive_component(comp: str) -> tuple[str, str] | None:
    """Return (rule_id, reason) if a path component matches POL-04, POL-05, or POL-23."""
    low = comp.lower()

    if low in _PROTECTED_INTERNAL_NAMES or low.endswith(_PROTECTED_DB_EXTENSIONS) or ".sqlite" in low:
        return "POL-23", f"Access to protected internal/state path '{comp}' is denied."

    if low in _ENV_EXACT_NAMES or low.startswith(".env.") or low.endswith(".env"):
        return "POL-04", f"Access to environment configuration '{comp}' is denied."

    if (
        low in _CREDENTIAL_DIR_OR_FILE_NAMES
        or low.endswith(_CREDENTIAL_EXTENSIONS)
        or low.startswith(_CREDENTIAL_PREFIXES)
    ):
        return "POL-05", f"Access to credential or key store '{comp}' is denied."

    return None


def validate_sandbox_path(
    workspace: str | Path,
    raw_path: str,
    *,
    operation: str = "read",
) -> SandboxPath:
    """
    Validate and canonicalize a relative path inside the trusted workspace root.

    Never resolves against process CWD. Raises SandboxError with the specific
    POL-* rule ID on any boundary, lexical, symlink/reparse, hardlink, or
    protected-path violation.
    """
    workspace_root = validate_workspace_root(workspace)

    if not isinstance(raw_path, str):
        raise SandboxError("POL-13", "Path argument must be a string.")
    if "\x00" in raw_path or any(ord(ch) < 32 for ch in raw_path):
        raise SandboxError("POL-13", "Path contains NUL or control characters.")
    if any(ch in raw_path for ch in ("\uff0e", "\uff0f", "\uff3c", "\uff1a")):
        raise SandboxError("POL-03", "Fullwidth path homoglyph characters are not allowed.")

    stripped = raw_path
    if not stripped:
        if operation == "delete":
            raise SandboxError("POL-09", "Empty delete target is forbidden.")
        raise SandboxError("POL-13", "Path must not be empty.")

    if len(stripped) > MAX_REL_PATH_LEN:
        raise SandboxError("POL-03", f"Relative path exceeds {MAX_REL_PATH_LEN} characters.")

    # Wildcard check (POL-09 for delete, POL-03 otherwise)
    if "*" in stripped or "?" in stripped:
        rule = "POL-09" if operation == "delete" else "POL-03"
        raise SandboxError(rule, "Wildcard characters ('*', '?') are not allowed in paths.")

    # Reject UNC, device/extended prefixes, leading slashes, Windows drives, and ADS colons
    if stripped.startswith(("/", "\\")):
        raise SandboxError("POL-03", "Absolute, UNC, or device-prefixed paths are not allowed.")
    if len(stripped) >= 2 and stripped[1] == ":" and stripped[0].isalpha():
        raise SandboxError("POL-03", "Windows drive-absolute or drive-relative paths are not allowed.")
    if ":" in stripped:
        raise SandboxError("POL-03", "Colons / Windows Alternate Data Streams are not allowed.")

    # Handle workspace root target "."
    normalized_slashes = stripped.replace("\\", "/")
    if normalized_slashes in (".", "./"):
        if operation == "list":
            return SandboxPath(workspace_root=workspace_root, rel_path=".", full_path=workspace_root)
        if operation == "delete":
            raise SandboxError("POL-09", "Deleting the workspace root is forbidden.")
        raise SandboxError("POL-03", "Workspace root cannot be used as a file target.")

    # Reject trailing slash for file operations
    if normalized_slashes.endswith("/"):
        if operation != "list":
            raise SandboxError("POL-03", "File path must not end with a directory separator.")
        normalized_slashes = normalized_slashes.rstrip("/")

    raw_parts = normalized_slashes.split("/")
    clean_parts: list[str] = []
    for idx, part in enumerate(raw_parts):
        if part == "":
            raise SandboxError("POL-03", "Empty path component or double separator is not allowed.")
        if part == ".":
            if idx == 0:
                continue
            raise SandboxError("POL-03", "Redundant '.' path segments are not allowed.")
        if part == "..":
            raise SandboxError("POL-03", "Parent directory traversal ('..') is forbidden.")

        # Windows strips trailing dots/spaces silently; reject explicitly
        if part != part.rstrip(". "):
            raise SandboxError("POL-03", f"Path component '{part}' has trailing dots or spaces.")

        if any(ch in _INVALID_FILENAME_CHARS for ch in part):
            raise SandboxError("POL-03", f"Path component '{part}' contains invalid characters.")

        stem = part.split(".", 1)[0].upper()
        if stem in _RESERVED_WINDOWS_NAMES or part.upper() in _RESERVED_WINDOWS_NAMES:
            raise SandboxError("POL-03", f"Reserved Windows device name '{part}' is forbidden.")

        sensitive = _check_sensitive_component(part)
        if sensitive is not None:
            raise SandboxError(sensitive[0], sensitive[1])

        clean_parts.append(part)

    if not clean_parts:
        if operation == "list":
            return SandboxPath(workspace_root=workspace_root, rel_path=".", full_path=workspace_root)
        if operation == "delete":
            raise SandboxError("POL-09", "Deleting the workspace root is forbidden.")
        raise SandboxError("POL-03", "Invalid empty relative path.")

    rel_path = "/".join(clean_parts)
    if len(rel_path) > MAX_REL_PATH_LEN:
        raise SandboxError("POL-03", f"Normalized relative path exceeds {MAX_REL_PATH_LEN} characters.")

    candidate = workspace_root.joinpath(*clean_parts)
    if len(str(candidate)) > MAX_FULL_PATH_LEN:
        raise SandboxError("POL-03", f"Full path exceeds {MAX_FULL_PATH_LEN} characters.")

    # Walk every existing component from workspace root down to candidate for symlinks/reparse points
    cur = workspace_root
    for part in clean_parts:
        cur = cur / part
        if os.path.lexists(cur):
            if _is_symlink_or_reparse(cur):
                raise SandboxError("POL-03", f"Symlink or reparse point rejected at '{part}'.")

    canonical = Path(os.path.realpath(str(candidate)))
    if len(str(canonical)) > MAX_FULL_PATH_LEN:
        raise SandboxError("POL-03", f"Canonical path exceeds {MAX_FULL_PATH_LEN} characters.")

    if not _is_contained(canonical, workspace_root):
        raise SandboxError("POL-03", "Canonical path escapes workspace containment.")

    # On write/create/delete, reject hardlinked existing files
    if operation in ("write", "create", "delete") and os.path.lexists(canonical):
        try:
            st = os.lstat(canonical)
            if not stat.S_ISDIR(st.st_mode) and st.st_nlink > 1:
                raise SandboxError("POL-03", "Hardlinked files are rejected.")
        except SandboxError:
            raise
        except OSError as exc:
            raise SandboxError("POL-03", f"Unable to inspect target metadata: {exc}") from exc

    return SandboxPath(workspace_root=workspace_root, rel_path=rel_path, full_path=canonical)


def compute_sha256(data: str | bytes) -> str:
    """Compute SHA-256 hex digest of text (UTF-8) or bytes."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def compute_unified_diff(old_text: str, new_text: str, rel_path: str) -> str:
    """Compute deterministic unified diff for a relative workspace path."""
    diff_lines = difflib.unified_diff(
        old_text.splitlines(keepends=True),
        new_text.splitlines(keepends=True),
        fromfile=f"a/{rel_path}",
        tofile=f"b/{rel_path}",
    )
    return "".join(diff_lines)


def _validate_text_payload(content: str) -> bytes:
    """Validate UTF-8 text payload: must be str, no NUL bytes, <= 256 KiB."""
    if not isinstance(content, str):
        raise SandboxError("POL-13", "Content must be a UTF-8 string.")
    if "\x00" in content:
        raise SandboxError("POL-13", "Content contains NUL bytes.")
    data = content.encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise SandboxError("POL-13", f"Content exceeds {MAX_FILE_BYTES} bytes limit.")
    return data


def safe_list_files(
    workspace: str | Path,
    raw_path: str = ".",
    *,
    max_entries: int = 500,
) -> list[dict[str, Any]]:
    """List ordinary files and subdirectories inside a validated workspace directory."""
    sp = validate_sandbox_path(workspace, raw_path, operation="list")
    if not sp.full_path.exists() or not sp.full_path.is_dir():
        raise SandboxError("POL-03", f"Directory does not exist: {sp.rel_path}")
    if _is_symlink_or_reparse(sp.full_path):
        raise SandboxError("POL-03", "Directory is a symlink or reparse point.")

    results: list[dict[str, Any]] = []
    with os.scandir(sp.full_path) as entries:
        sorted_entries = sorted(entries, key=lambda e: e.name.lower())
        for entry in sorted_entries:
            if len(results) >= max_entries:
                break
            entry_path = Path(entry.path)
            if _is_symlink_or_reparse(entry_path):
                continue
            if _check_sensitive_component(entry.name) is not None:
                continue
            if entry.name != entry.name.rstrip(". "):
                continue
            stem = entry.name.split(".", 1)[0].upper()
            if stem in _RESERVED_WINDOWS_NAMES:
                continue

            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue

            entry_rel = entry.name if sp.rel_path == "." else f"{sp.rel_path}/{entry.name}"
            results.append(
                {
                    "name": entry.name,
                    "rel_path": entry_rel,
                    "type": "dir" if is_dir else "file",
                    "size": 0 if is_dir else st.st_size,
                }
            )
    return results


def safe_read_text(workspace: str | Path, raw_path: str) -> tuple[str, str]:
    """
    Safely read a bounded UTF-8 text file inside the workspace.

    Returns (text_content, sha256_hex). Rejects directories, symlinks/reparse
    points, files > 256 KiB, binary data, and NUL bytes.
    """
    sp = validate_sandbox_path(workspace, raw_path, operation="read")
    target = sp.full_path
    if not os.path.lexists(target):
        raise FileNotFoundError(f"File '{sp.rel_path}' does not exist.")
    if _is_symlink_or_reparse(target):
        raise SandboxError("POL-03", "Target file is a symlink or reparse point.")

    flags = os.O_RDONLY | _O_NOFOLLOW | _O_BINARY
    fd = os.open(str(target), flags)
    try:
        fst = os.fstat(fd)
        if stat.S_ISDIR(fst.st_mode):
            raise SandboxError("POL-03", f"Path '{sp.rel_path}' is a directory, not a file.")
        if not stat.S_ISREG(fst.st_mode):
            raise SandboxError("POL-03", f"Path '{sp.rel_path}' is not an ordinary regular file.")
        if fst.st_size > MAX_FILE_BYTES:
            raise SandboxError("POL-13", f"File '{sp.rel_path}' exceeds {MAX_FILE_BYTES} bytes cap.")

        # Re-verify path identity and reparse status after opening
        lst = os.lstat(target)
        if getattr(lst, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT:
            raise SandboxError("POL-03", "Target became a reparse point.")
        if fst.st_ino and lst.st_ino and (fst.st_ino != lst.st_ino or fst.st_dev != lst.st_dev):
            raise SandboxError("POL-03", "Target file identity changed during open.")

        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_FILE_BYTES:
                raise SandboxError("POL-13", f"File '{sp.rel_path}' exceeds {MAX_FILE_BYTES} bytes cap.")
            chunks.append(chunk)
        raw_bytes = b"".join(chunks)
    finally:
        os.close(fd)

    if b"\x00" in raw_bytes:
        raise SandboxError("POL-13", f"Binary or NUL bytes detected in '{sp.rel_path}'.")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SandboxError("POL-13", f"File '{sp.rel_path}' is not valid UTF-8 text.") from exc

    return text, compute_sha256(raw_bytes)


def _write_temp_and_replace(target: Path, data: bytes) -> None:
    """Create a temp file exclusively in target.parent, flush+fsync, and atomically replace."""
    parent = target.parent
    tmp_name = f".tmp_{os.getpid()}_{secrets.token_hex(8)}.part"
    tmp_path = parent / tmp_name
    if len(str(tmp_path)) > MAX_FULL_PATH_LEN:
        tmp_path = parent / f".t{secrets.token_hex(6)}"

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_BINARY | _O_NOFOLLOW
    fd = os.open(str(tmp_path), flags, 0o600)
    closed = False
    try:
        view = memoryview(data)
        written = 0
        while written < len(data):
            n = os.write(fd, view[written:])
            if n <= 0:
                raise OSError("Short write to temporary file.")
            written += n
        os.fsync(fd)
        os.close(fd)
        closed = True

        # Re-check parent and target before atomic replace
        if _is_symlink_or_reparse(parent):
            raise SandboxError("POL-03", "Target parent directory is a symlink or reparse point.")
        if os.path.lexists(target) and _is_symlink_or_reparse(target):
            raise SandboxError("POL-03", "Target file is a symlink or reparse point.")

        os.replace(str(tmp_path), str(target))
    except Exception:
        if not closed:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if os.path.lexists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        raise


def safe_write_atomic(workspace: str | Path, raw_path: str, new_content: str) -> dict[str, Any]:
    """Atomically overwrite an existing ordinary UTF-8 file within the workspace."""
    data = _validate_text_payload(new_content)
    sp = validate_sandbox_path(workspace, raw_path, operation="write")
    target = sp.full_path

    if not os.path.lexists(target):
        raise FileNotFoundError(f"Target file '{sp.rel_path}' does not exist.")
    if _is_symlink_or_reparse(target):
        raise SandboxError("POL-03", "Target is a symlink or reparse point.")

    st = os.lstat(target)
    if stat.S_ISDIR(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise SandboxError("POL-03", f"Target '{sp.rel_path}' is not an ordinary file.")
    if st.st_nlink > 1:
        raise SandboxError("POL-03", "Hardlinked target file rejected.")

    _, sha_before = safe_read_text(workspace, sp.rel_path)
    _write_temp_and_replace(target, data)
    sha_after = compute_sha256(data)

    return {
        "rel_path": sp.rel_path,
        "bytes_written": len(data),
        "sha256_before": sha_before,
        "sha256_after": sha_after,
    }


def _ensure_safe_parent_dirs(workspace_root: Path, rel_parts: list[str]) -> None:
    """Create missing parent subdirectories safely without traversing symlinks/reparse points."""
    cur = workspace_root
    for part in rel_parts:
        cur = cur / part
        if os.path.lexists(cur):
            if _is_symlink_or_reparse(cur):
                raise SandboxError("POL-03", f"Parent '{part}' is a symlink or reparse point.")
            if not cur.is_dir():
                raise SandboxError("POL-03", f"Parent '{part}' exists and is not a directory.")
        else:
            os.mkdir(cur)


def safe_create_atomic(workspace: str | Path, raw_path: str, content: str) -> dict[str, Any]:
    """Atomically create a brand new UTF-8 file inside the workspace (fails if target exists)."""
    data = _validate_text_payload(content)
    sp = validate_sandbox_path(workspace, raw_path, operation="create")
    target = sp.full_path

    if os.path.lexists(target):
        raise FileExistsError(f"Target '{sp.rel_path}' already exists.")

    rel_parts = sp.rel_path.split("/")
    if len(rel_parts) > 1:
        _ensure_safe_parent_dirs(sp.workspace_root, rel_parts[:-1])

    # Re-validate after creating missing parents
    sp = validate_sandbox_path(workspace, sp.rel_path, operation="create")
    target = sp.full_path
    if os.path.lexists(target):
        raise FileExistsError(f"Target '{sp.rel_path}' already exists.")

    _write_temp_and_replace(target, data)
    sha_after = compute_sha256(data)

    return {
        "rel_path": sp.rel_path,
        "bytes_written": len(data),
        "sha256_before": None,
        "sha256_after": sha_after,
    }


def safe_delete_to_trash(workspace: str | Path, raw_path: str) -> dict[str, Any]:
    """
    Atomically move a single ordinary file to `<workspace>/.trash/<ts>_<safe_name>`.

    Rejects directories, workspace root, `.trash`, wildcards, symlinks, reparse points,
    and hardlinks. Never performs recursive deletion.
    """
    sp = validate_sandbox_path(workspace, raw_path, operation="delete")
    target = sp.full_path

    if not os.path.lexists(target):
        raise FileNotFoundError(f"Target file '{sp.rel_path}' does not exist.")
    if _is_symlink_or_reparse(target):
        raise SandboxError("POL-03", "Target is a symlink or reparse point.")

    st = os.lstat(target)
    if stat.S_ISDIR(st.st_mode):
        raise SandboxError("POL-09", f"Deleting directory '{sp.rel_path}' is forbidden.")
    if not stat.S_ISREG(st.st_mode):
        raise SandboxError("POL-09", f"Target '{sp.rel_path}' is not an ordinary file.")
    if st.st_nlink > 1:
        raise SandboxError("POL-03", "Hardlinked target file rejected.")

    # Compute SHA-256 of existing file bytes (bounded)
    flags = os.O_RDONLY | _O_NOFOLLOW | _O_BINARY
    fd = os.open(str(target), flags)
    try:
        fst = os.fstat(fd)
        if fst.st_size > MAX_FILE_BYTES:
            raise SandboxError("POL-13", f"File '{sp.rel_path}' exceeds {MAX_FILE_BYTES} bytes cap.")
        raw_bytes = os.read(fd, MAX_FILE_BYTES + 1)
        if len(raw_bytes) > MAX_FILE_BYTES:
            raise SandboxError("POL-13", f"File '{sp.rel_path}' exceeds {MAX_FILE_BYTES} bytes cap.")
    finally:
        os.close(fd)
    sha_before = compute_sha256(raw_bytes)

    trash_dir = sp.workspace_root / TRASH_DIR_NAME
    if os.path.lexists(trash_dir):
        if _is_symlink_or_reparse(trash_dir) or not trash_dir.is_dir():
            raise SandboxError("POL-23", "Workspace .trash directory is invalid or a reparse point.")
    else:
        os.mkdir(trash_dir)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", sp.rel_path.replace("/", "__"))
    trash_name = f"{ts}_{safe_name}"[:180]
    trash_dest = trash_dir / trash_name

    os.replace(str(target), str(trash_dest))

    return {
        "rel_path": sp.rel_path,
        "trash_name": trash_name,
        "sha256_before": sha_before,
    }
