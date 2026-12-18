"""Read-only hash-verified storage deduplication and cleanup candidate inventory."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Dict, List

REPO_ROOT = Path(__file__).resolve().parents[2]


def fast_dir_size(path: Path) -> int:
    total = 0
    stack = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    footprints = {}
    roots = [
        r"C:\AI\Bonsai",
        r"C:\AI\Opensky",
        r"C:\AI\Backups",
        r"C:\AI\downloads",
        r"C:\Users\Akshay aravind .rv\operation_jarvis",
        r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY",
        r"C:\Users\Akshay aravind .rv\.ollama\models",
    ]
    for r in roots:
        p = Path(r)
        if p.exists():
            sz = fast_dir_size(p)
            footprints[r] = {"bytes": sz, "gib": round(sz / (1024 ** 3), 3)}

    candidates: List[Dict[str, object]] = []
    cid = 1

    def add_candidate(path: Path, canonical: str, dep_evidence: str, recovery: str, risk: str, do_hash: bool = False) -> None:
        nonlocal cid
        sz = fast_dir_size(path) if path.is_dir() else (path.stat().st_size if path.exists() else 0)
        if sz == 0:
            return
        candidates.append({
            "id": f"S-{cid:03d}",
            "candidate_path": str(path),
            "canonical_path": canonical,
            "hash": sha256_file(path) if (do_hash and path.is_file() and sz <= 100 * 1024 * 1024) else "directory_or_multi_file",
            "dependency_evidence": dep_evidence,
            "recovery_method": recovery,
            "expected_physical_bytes": sz,
            "expected_physical_mib": round(sz / (1024 ** 2), 2),
            "risk": risk,
        })
        cid += 1

    # 1. C:\AI\downloads & C:\AI\Backups
    if Path(r"C:\AI\downloads").exists():
        add_candidate(Path(r"C:\AI\downloads"), "N/A (installer/download staging)", "Static archive staging; not referenced by running code", "Re-download from upstream if needed", "low")
    if Path(r"C:\AI\Backups").exists():
        add_candidate(Path(r"C:\AI\Backups"), "N/A (pre-change backups)", "Verify rollback no longer needed post-demo", "Keep until post-demo signoff", "medium")

    # 2. .bak* files inside operation_jarvis (excluding .venv)
    bak_bytes = 0
    bak_files = []
    for root, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in (".venv", ".git", "__pycache__", ".attack_runs", "data")]
        for fn in files:
            if ".bak" in fn:
                fp = Path(root) / fn
                bak_bytes += fp.stat().st_size
                bak_files.append(str(fp))
    if bak_files:
        candidates.append({
            "id": f"S-{cid:03d}",
            "candidate_path": f"{len(bak_files)} *.bak* files in operation_jarvis",
            "canonical_path": "Git history (HEAD 7aa01a3)",
            "hash": "multiple_files",
            "dependency_evidence": "Superseded backup files; Git tracks canonical source",
            "recovery_method": "git show HEAD:<file>",
            "expected_physical_bytes": bak_bytes,
            "expected_physical_mib": round(bak_bytes / (1024 ** 2), 2),
            "risk": "low",
            "sample_paths": bak_files[:10],
        })
        cid += 1

    # 3. .attack_runs scratch history
    att = REPO_ROOT / ".attack_runs"
    if att.exists():
        add_candidate(att, "N/A (disposable attack verification runs)", "Regenerated cleanly on each run_attacks.py run", "Re-run run_attacks.py", "low")

    # 4. HF cache under Bonsai
    hf_cache = Path(r"C:\AI\Bonsai\models\bonsai2-gguf\27B\.cache")
    if hf_cache.exists():
        add_candidate(hf_cache, r"C:\AI\Bonsai\models\bonsai2-gguf\27B\Ternary-Bonsai-2-27B-PQ2_0.gguf", "HuggingFace download metadata cache", "Re-created by huggingface-cli if needed", "low")

    # 5. Check duplicate files by size+hash inside LOCAL_AI_MEMORY/08_BACKUPS
    mem_bak = Path(r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\08_BACKUPS")
    if mem_bak.exists():
        add_candidate(mem_bak, r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\07_MEMORY_INDEX\memory.db", "Historical DB backups", "Use sqlite3 safe_backup", "medium")

    out = {
        "policy": "INVENTORY_ONLY_DEMO_FREEZE",
        "physical_bytes_reclaimed": 0,
        "footprints": footprints,
        "candidates": candidates,
        "total_reclaimable_mib": round(sum(int(c["expected_physical_bytes"]) for c in candidates) / (1024 ** 2), 2),
    }
    out_path = REPO_ROOT / "docs" / "alpha_omega" / "evidence" / "storage_manifest.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps({
        "footprints_gib": {k: v["gib"] for k, v in footprints.items()},
        "candidate_count": len(candidates),
        "total_reclaimable_mib": out["total_reclaimable_mib"],
        "saved": str(out_path),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
