"""
Package the project as email-agent-handoff.zip on the user's Desktop.
Excludes build artifacts, venvs, .env, .db, and other local-only files.

Usage:  python -m scripts.package_handoff
"""

import os
import pathlib
import zipfile

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DESKTOP = pathlib.Path.home() / "Desktop"
OUT = DESKTOP / "email-agent-handoff.zip"

SKIP_DIRS = {
    ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", "node_modules", ".next", "dist", "build", ".git",
    "email_agent.egg-info",
}
SKIP_EXTS = {".pyc", ".pyo", ".db", ".sqlite", ".log"}
SKIP_NAMES = {".env", ".env.local"}


def should_skip(rel_path: pathlib.PurePosixPath) -> bool:
    parts = set(rel_path.parts)
    if parts & SKIP_DIRS:
        return True
    if rel_path.name in SKIP_NAMES:
        return True
    if rel_path.suffix.lower() in SKIP_EXTS:
        return True
    return False


def main() -> None:
    DESKTOP.mkdir(parents=True, exist_ok=True)
    if OUT.exists():
        OUT.unlink()

    n_files = 0
    total_bytes = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, dirs, files in os.walk(PROJECT_ROOT):
            # Prune skipped dirs in-place so os.walk doesn't descend
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in files:
                abs_path = pathlib.Path(root) / name
                rel = pathlib.PurePosixPath(abs_path.relative_to(PROJECT_ROOT).as_posix())
                if should_skip(rel):
                    continue
                # Top-level folder in archive = "email-agent/"
                arcname = pathlib.PurePosixPath("email-agent") / rel
                zf.write(abs_path, str(arcname))
                n_files += 1
                total_bytes += abs_path.stat().st_size

    out_size_kb = OUT.stat().st_size / 1024
    print(f"OK packaged {n_files} files ({total_bytes/1024:.1f} KB raw)")
    print(f"   -> {OUT} ({out_size_kb:.1f} KB compressed)")


if __name__ == "__main__":
    main()
