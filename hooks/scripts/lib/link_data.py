"""Keep marketplace memory in the plugin data directory across updates."""

import errno
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


MARKER = ".data-home"
MANIFEST = ".shipped-files.json"
PENDING = ".shipped-file-pending.json"
DOCTOR = ".doctor-bootstrapped"
BACKUP = "_memory.before-link"


def native_path(value):
    value = value.rstrip("\r")
    # Git Bash normally converts arguments. Accept /c/... from the environment too.
    if os.name == "nt" and len(value) >= 3 and value[0] == "/" and value[2] == "/":
        if value[1].isascii() and value[1].isalpha():
            value = value[1] + ":" + value[2:]
    return Path(value)


def try_lock(file):
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def data_lock(path):
    deadline = time.monotonic() + 5
    # Closing the file releases the lock, including after process termination.
    with path.open("ab") as file:
        while True:
            try:
                try_lock(file)
                break
            except OSError as error:
                if error.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError("timed out waiting for the data link lock") from error
                time.sleep(0.05)
        yield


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


def plain_file(path):
    return path.is_file() and not is_link(path)


def copy_experience(source, target):
    content = source.read_bytes()
    if plain_file(target) and target.read_bytes() == content:
        return

    prefix = target.stem + "-"
    used = set()
    for sibling in target.parent.iterdir():
        if sibling.suffix != ".json" or not sibling.stem.startswith(prefix):
            continue
        suffix = sibling.stem[len(prefix):]
        if suffix.isascii() and suffix.isdecimal():
            used.add(suffix)
            if plain_file(sibling) and sibling.read_bytes() == content:
                return

    number = 1
    while str(number) in used:
        number += 1
    atomic_write(target.with_name(f"{prefix}{number}.json"), lambda temp: temp.write(content))


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(128 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json(path, value):
    atomic_write(path, lambda temp: temp.write(json.dumps(value, indent=2).encode("utf-8")),
                 replace=True)


def recover_manifest(destination):
    known = read_json(destination / MANIFEST)
    if not isinstance(known, dict):
        known = {}
    pending = read_json(destination / PENDING)
    if isinstance(pending, dict):
        for name, digest in pending.items():
            target = destination / name
            if target.resolve().is_relative_to(destination) and plain_file(target):
                if file_hash(target) == digest:
                    known[name] = digest
                    write_json(destination / MANIFEST, known)
    return known


def copy_link(entry, target, source, destination):
    link = Path(os.path.abspath(entry.parent / os.readlink(entry)))
    if link.is_relative_to(source):
        link = destination / link.relative_to(source)
    if entry.is_symlink():
        target.symlink_to(link, target_is_directory=entry.is_dir())
    else:
        create_link(target, link)


def copy_memory(source, destination, known, upgrade, relative=Path()):
    for entry in (source / relative).iterdir():
        path = relative / entry.name
        name = path.as_posix()
        if name in {MARKER, MANIFEST, PENDING, DOCTOR}:
            continue
        target = destination / path
        exists = os.path.lexists(target)
        if is_link(entry):
            if not exists and name not in known:
                try:
                    copy_link(entry, target, source, destination)
                except OSError as error:
                    print(f"Evolving Lite data link: skipped link {name}: {error}", file=sys.stderr)
        elif entry.is_dir():
            if not exists or (not is_link(target) and target.is_dir()):
                target.mkdir(exist_ok=True)
                copy_memory(source, destination, known, upgrade, path)
        elif not entry.is_file():
            print(f"Evolving Lite data link: skipped unexpected entry: {name}", file=sys.stderr)
        elif exists and relative == Path("experiences") and entry.match("exp-*.json"):
            copy_experience(entry, target)
        else:
            previous = known.get(name)
            unchanged = upgrade and previous and plain_file(target) and file_hash(target) == previous
            if unchanged or (not exists and name not in known):
                digest = file_hash(entry)
                if digest == previous:
                    continue
                # Recover the new baseline if killed between the two replacements.
                write_json(destination / PENDING, {name: digest})
                with entry.open("rb") as original:
                    atomic_write(target, lambda temp: shutil.copyfileobj(original, temp),
                                 replace=bool(unchanged))
                known[name] = digest
                write_json(destination / MANIFEST, known)
                (destination / PENDING).unlink()


def create_link(memory, destination):
    if os.name == "nt":
        from _winapi import CreateJunction

        CreateJunction(str(destination), str(memory))
    else:
        target = os.path.relpath(destination, start=memory.parent.resolve())
        os.symlink(target, memory, target_is_directory=True)


def remove_link(path):
    if os.name == "nt" and not path.is_symlink():
        path.rmdir()
    else:
        path.unlink()


def right_link(memory, destination):
    try:
        return is_link(memory) and memory.is_dir() and memory.resolve(strict=True) == destination
    except (OSError, RuntimeError):
        return False


def migrate(memory, destination, marker):
    first = not marker.is_file()
    linked = right_link(memory, destination)
    real_memory = os.path.lexists(memory) and not is_link(memory)
    if first or real_memory or not (destination / MANIFEST).is_file():
        destination.mkdir(exist_ok=True)
        known = recover_manifest(destination)
        backups = sorted(memory.parent.glob(f"{BACKUP}*"), key=lambda path: (len(path.name), path.name))
        for backup in backups:
            if backup.is_dir() and not is_link(backup):
                copy_memory(backup, destination, known, first and backup.name == BACKUP)
        if real_memory:
            if not memory.is_dir():
                raise ValueError("memory is not a directory")
            backup = memory.with_name(BACKUP)
            copy_memory(memory, destination, known, first and not os.path.lexists(backup))
            number = 2
            while os.path.lexists(backup):
                backup = memory.with_name(f"{BACKUP}-{number}")
                number += 1
            memory.rename(backup)

        write_json(destination / MANIFEST, known)
        (destination / PENDING).unlink(missing_ok=True)

    if not linked:
        if os.path.lexists(memory):
            remove_link(memory)
        create_link(memory, destination)
    if not right_link(memory, destination):
        raise ValueError("memory link did not resolve to the data directory")
    if first:
        (destination / DOCTOR).unlink(missing_ok=True)
        atomic_write(marker, lambda temp: temp.write(b"ready\n"))


def main():
    data = os.environ.get("CLAUDE_PLUGIN_DATA", "").rstrip("\r")
    if not data:
        return
    root = native_path(sys.argv[1]).resolve()
    if len(root.parents) < 3 or root.parents[2].name != "cache":
        return

    memory = root / "_memory"
    marker = root / MARKER
    data = native_path(data).resolve()
    destination = (data / "_memory").resolve()
    if destination.is_relative_to(root):
        subtree = destination.relative_to(root).parts
        if not subtree or subtree[0] == memory.name or subtree[0].startswith(BACKUP):
            raise ValueError("the data directory is inside the memory being moved")
    if marker.is_file() and right_link(memory, destination) and (destination / MANIFEST).is_file():
        return
    probe = root / f".link-data-probe-{uuid.uuid4().hex}"
    try:
        create_link(probe, destination)
    finally:
        if os.path.lexists(probe) and is_link(probe):
            remove_link(probe)
    data.mkdir(parents=True, exist_ok=True)
    with data_lock(data / ".link-data.lock"):
        migrate(memory, destination, marker)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Evolving Lite data link: {error}", file=sys.stderr)
