"""
Filesystem Sandboxing and Path Jailing for Windows Environments.
"""
import os
from pathlib import Path
from typing import List, Optional, Union
from config.settings import settings

class PathJailViolation(Exception):
    pass

class PathJail:
    def __init__(self, allowed_roots: Optional[List[Path]] = None, forbidden_dirs: Optional[List[str]] = None):
        self.allowed_roots = [r.resolve() for r in (allowed_roots or settings.allowed_workspace_roots)]
        self.forbidden_dirs = [os.path.normcase(os.path.abspath(f)) for f in (forbidden_dirs or settings.forbidden_directories)]

    @staticmethod
    def _is_within(child_norm: str, parent_norm: str) -> bool:
        try:
            return os.path.commonpath([child_norm, parent_norm]) == parent_norm
        except ValueError:
            return False

    @staticmethod
    def _check_sensitive_components(resolved: Path) -> Optional[str]:
        for part in resolved.parts[1:]:
            low = part.lower()
            if (
                low == ".git"
                or low == ".env"
                or low.startswith(".env.")
                or low.endswith(".env")
                or low.endswith(".key")
                or low.endswith(".pem")
                or low in {".ssh", ".aws", ".gnupg", ".npmrc", ".jarvis_backup", ".trash", "07_memory_index"}
                or low in {"memory.db", "memory.db-wal", "memory.db-shm"}
                or low.startswith("id_rsa")
            ):
                return part
        return None

    def validate_path(self, target_path: Union[str, Path], allow_parent_must_exist: bool = True) -> Path:
        """
        Validates that a path:
        1. Contains no NUL bytes and resolves safely without directory traversal escapes.
        2. Is strictly within one of the allowed workspace roots via commonpath containment.
        3. Does not reside inside any system-critical forbidden directories or sensitive stores.
        """
        if target_path is None or str(target_path) == "":
            raise PathJailViolation("Invalid empty path.")
        if "\x00" in str(target_path):
            raise PathJailViolation("Path contains forbidden NUL byte.")

        raw_path = Path(target_path)

        # If path doesn't exist yet (e.g. creating a new file), resolve parent
        try:
            if raw_path.exists():
                resolved = raw_path.resolve()
            else:
                # Check parent existence
                parent = raw_path.parent.resolve()
                resolved = parent / raw_path.name
        except Exception as e:
            raise PathJailViolation(f"Invalid path structure '{target_path}': {e}")

        norm_resolved = os.path.normcase(os.path.abspath(str(resolved)))

        # Check forbidden directories first using commonpath containment
        for forbidden in self.forbidden_dirs:
            if self._is_within(norm_resolved, forbidden):
                raise PathJailViolation(
                    f"Access Denied: Path '{resolved}' falls within protected system directory '{forbidden}'."
                )

        # Check containment within at least one allowed root using commonpath
        is_contained = False
        for root in self.allowed_roots:
            norm_root = os.path.normcase(os.path.abspath(str(root)))
            if self._is_within(norm_resolved, norm_root):
                is_contained = True
                break

        if not is_contained:
            raise PathJailViolation(
                f"Sandbox Boundary Violation: Path '{resolved}' is outside allowed workspaces: "
                f"{[str(r) for r in self.allowed_roots]}"
            )

        sensitive_part = self._check_sensitive_components(resolved)
        if sensitive_part is not None:
            raise PathJailViolation(
                f"Access Denied: Path '{resolved}' targets sensitive file or directory '{sensitive_part}'."
            )

        return resolved

# Type alias helper
from typing import Union
Union_Path = Union[str, Path]

# Global instance
path_jail = PathJail()
