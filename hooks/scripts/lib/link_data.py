"""Keep marketplace memory in the plugin data directory across updates."""

import json
import os
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path


MARKER = ".data-home"
MANIFEST = ".shipped-files.json"


def native_path(value):
    value = value.rstrip("\r")
    # Git Bash normally converts arguments. Accept /c/... from the environment too.
    if os.name == "nt" and len(value) >= 3 and value[0] == "/" and value[2] == "/":
        if value[1].isascii() and value[1].isalpha():
            value = value[1] + ":" + value[2:]
    return Path(value)


def acquire_lock(lock, marker):
    deadline = time.monotonic() + 5
    while not marker.is_file():
        try:
            os.mkdir(lock)
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise TimeoutError("timed out waiting for the data link lock")
            try:
                observed = lock.stat()
                if time.time() - observed.st_mtime > 30 and lock.stat() == observed:
                    lock.rmdir()
                    continue
            except FileNotFoundError:
                continue
            time.sleep(0.05)
        else:
            return lock.stat()
    return None


def atomic_write(path, write, *, replace=False):
    temp = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".link-data-", delete=False)
    temporary = Path(temp.name)
    try:
        with temp:
            write(temp)
        if replace or not os.path.lexists(path):
            os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def is_link(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or (
        os.name == "nt" and info.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    )


def copy_experience(source, target):
    content = source.read_bytes()
    if target.read_bytes() == content:
        return

    prefix = target.stem + "-"
    used = set()
    for sibling in target.parent.iterdir():
        if sibling.suffix != ".json" or not sibling.stem.startswith(prefix):
            continue
        suffix = sibling.stem[len(prefix):]
        if suffix.isascii() and suffix.isdecimal():
            used.add(suffix)
            if sibling.read_bytes() == content:
                return

    number = 1
    while str(number) in used:
        number += 1
    atomic_write(target.with_name(f"{prefix}{number}.json"), lambda temp: temp.write(content))


def copy_memory(source, destination, known, seen, relative=Path()):
    for entry in (source / relative).iterdir():
        path = relative / entry.name
        name = path.as_posix()
        if name in {MARKER, MANIFEST}:
            continue
        target = destination / path
        if is_link(entry):
            raise ValueError(f"unexpected link in memory: {name}")
        if entry.is_dir():
            target.mkdir(exist_ok=True)
            copy_memory(source, destination, known, seen, path)
            continue
        if not entry.is_file():
            raise ValueError(f"unexpected entry in memory: {name}")
        if not os.path.lexists(target):
            if name not in known:
                with entry.open("rb") as original:
                    atomic_write(target, lambda temp: shutil.copyfileobj(original, temp))
        elif relative == Path("experiences") and entry.match("exp-*.json"):
            copy_experience(entry, target)
        seen.add(name)


def create_link(memory, destination):
    if os.name == "nt":
        from _winapi import CreateJunction

        CreateJunction(str(destination), str(memory))
    else:
        os.symlink(destination, memory, target_is_directory=True)


def record_shipped_files(manifest, known, seen):
    if seen - known:
        paths = json.dumps(sorted(known | seen), indent=2) + "\n"
        atomic_write(manifest, lambda temp: temp.write(paths.encode("utf-8")), replace=True)


def migrate(memory, backup, destination):
    destination.mkdir(exist_ok=True)
    marker = destination / MARKER
    manifest = destination / MANIFEST
    known = set(json.loads(manifest.read_text(encoding="utf-8"))) if manifest.exists() else set()
    seen = set()
    linked = os.path.lexists(memory) and is_link(memory)

    if linked and memory.resolve(strict=True) != destination:
        raise ValueError("memory points to a different location")
    if backup.exists() and not linked and memory.exists():
        copy_memory(backup, destination, known, seen)
        # Record backup-only paths before removing their source so a retry
        # still knows about them if it starts after cleanup.
        record_shipped_files(manifest, known, seen)
        known.update(seen)
        shutil.rmtree(backup)

    if not linked and memory.exists():
        copy_memory(memory, destination, known, seen)
        memory.rename(backup)

    try:
        if backup.exists():
            copy_memory(backup, destination, known, seen)
        record_shipped_files(manifest, known, seen)

        if not linked:
            # A previous version's marker would become visible as soon as the
            # link was made, before this version's backup had been cleaned up.
            marker.unlink(missing_ok=True)
            create_link(memory, destination)
            if memory.resolve(strict=True) != destination:
                raise ValueError("memory link did not resolve to the data directory")
    except Exception:
        if not linked:
            if os.path.lexists(memory) and is_link(memory):
                if os.name == "nt":
                    memory.rmdir()
                else:
                    memory.unlink()
            if backup.exists():
                backup.rename(memory)
        raise

    if backup.exists():
        shutil.rmtree(backup)
    atomic_write(marker, lambda temp: temp.write(b"ready\n"))


def main():
    data = os.environ.get("CLAUDE_PLUGIN_DATA", "").rstrip("\r")
    if not data:
        return
    root = native_path(sys.argv[1]).resolve()
    if len(root.parents) < 3 or root.parents[2].name != "cache":
        return

    memory = root / "_memory"
    marker = memory / MARKER
    if marker.is_file():
        return

    backup = root / "_memory.before-link"
    data = native_path(data).resolve()
    destination = (data / "_memory").resolve()
    if any(destination.is_relative_to(path) for path in (memory, backup)):
        raise ValueError("the data directory is inside the memory being moved")
    data.mkdir(parents=True, exist_ok=True)
    lock = data / ".link-lock"
    owner = acquire_lock(lock, marker)
    if owner is None:
        return
    try:
        if not marker.is_file():
            migrate(memory, backup, destination)
    finally:
        try:
            if lock.stat() == owner:
                lock.rmdir()
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Evolving Lite data link: {error}", file=sys.stderr)
