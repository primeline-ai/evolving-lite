"""Four password forms whose END cannot be found reliably.

From the point where such a value starts, the rest of the line is dropped. The
lines after it stay, because notes are stored through the same function.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "hooks" / "scripts"
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS / "lib")]

from common import clean_for_disk  # noqa: E402

WORD = "pass" + "word"
VALUE = "hunter" + "Two22value"
TAIL = "tail99long"

HIDDEN = {
    "escaped space": f"login --{WORD} {VALUE}\\ {TAIL}",
    "escaped space, equals sign": f"login --{WORD}={VALUE}\\ {TAIL}",
    "two escaped spaces": f"login --{WORD} {VALUE}\\ mid\\ {TAIL}",
    "at sign in an address": f"psql postgres://bob:p@{VALUE}@db.example.com/x",
    "two at signs in an address": f"psql postgres://bob:p@{VALUE}@{TAIL}@db.example.com/x",
    "sshpass, value after a space": f"sshpass -p {VALUE} ssh host",
    "sshpass, value attached": f"sshpass -p{VALUE} ssh host",
    "sshpass, quoted": f"sshpass -p '{VALUE} {TAIL}' ssh host",
    "sshpass after another option": f"sshpass -v -p {VALUE} ssh host",
    "sshpass with a path": f"/usr/bin/sshpass -p {VALUE} ssh host",
    "mysql, value attached": f"mysql -u root -p{VALUE} db",
    "mysql, quoted": f"mysql -u root -p'{VALUE} {TAIL}' db",
    "mysqldump": f"mysqldump -h db.example.com -p{VALUE} shop",
    "mariadb": f"mariadb -p{VALUE}",
    "mysql, option on the next line": f"mysql -u root \\\n  -p{VALUE} db",
    "sshpass, option on the next line": f"sshpass \\\n  -p {VALUE} ssh host",
    "mysqlimport": f"mysqlimport -p{VALUE} db",
    "mariadb-dump": f"mariadb-dump -p{VALUE} db",
    "mysql on Windows": f"mysql.exe -p{VALUE} db",
    "separator inside quotes": f"mysql -u 'a;b' -p{VALUE} db",
    "quoted path of the program": f'"C:\\Program Files\\MySQL\\bin\\mysql.exe" -u root -p{VALUE} db',
    "quoted path of sshpass": f"'/usr/bin/sshpass' -p {VALUE} ssh host",
    "sshpass, value on the next line": f"sshpass -p \\\n  {VALUE} ssh host",
    "quoted option": f'mysql -u root "-p{VALUE}" db',
    "quoted option of sshpass": f'sshpass "-p{VALUE}" ssh host',
    "escaped sign before the escaped space": f"login --{WORD} ab\\&cd\\ {VALUE}",
    "address without a user": f"open redis://:p@{VALUE}@host/0",
    "statement over two lines": f"mysql -u root -e 'select 1;\nselect 2' -p{VALUE} db",
    "redirection before the option": f"mysql -u root 2>&1 -p{VALUE}",
    "mariadb-check": f"mariadb-check -p{VALUE} db",
    "mysqlslap": f"mysqlslap -p{VALUE}",
    "mysql_upgrade": f"mysql_upgrade -p{VALUE}",
    "second command on the line": f"cd app && mysql -u root -p{VALUE} db",
}


@pytest.mark.parametrize("name", HIDDEN)
def test_value_is_gone(name):
    cleaned = clean_for_disk(HIDDEN[name])
    assert VALUE not in cleaned and TAIL not in cleaned, cleaned
    assert cleaned.split()[0] == HIDDEN[name].split()[0], "the command itself must stay readable"


@pytest.mark.parametrize("name", HIDDEN)
def test_next_line_stays(name):
    cleaned = clean_for_disk(HIDDEN[name] + "\nThe root cause was a missing index.")
    assert VALUE not in cleaned and TAIL not in cleaned
    assert cleaned.endswith("\nThe root cause was a missing index.")


READABLE = [
    "mysql -u root -p shop",
    "mysql -h 127.0.0.1 -P3306 -u root shop",
    "mysql -h 127.0.0.1 -P 3306 -u root shop",
    "mkdir -p build/output && ls",
    "ssh -p 2222 host",
    "docker run -p 8080:80 nginx",
    "mysql -u root shop; mkdir -p build/output",
    "sshpass is not installed here, so I used ssh -p 2222",
    "git clone https://github.com/primeline-ai/evolving-lite",
    "git clone git@github.com:primeline-ai/evolving-lite.git",
    "Write to robin@example.com about https://example.com/a@b",
    "npm install @scope/name --save-dev",
    f"The --{WORD} option is missing in the help text",
    f"Never pass --{WORD} on the command line",
    "cp My\\ File.txt backup/",
    "sshpass -e scp -p notes.txt host:",
    "sshpass -e rsync -a -p notes host:",
    "mysql -u root shop; docker run -p 8080:80 nginx",
    "redis://localhost:6379/0",
]


@pytest.mark.parametrize("text", READABLE)
def test_ordinary_text_is_unchanged(text):
    assert clean_for_disk(text) == text


@pytest.mark.parametrize("piece", [
    "mysql ", "sshpass ", "mysql -u ", "a://b:", "a://b:c@", f"--{WORD} ", f"--{WORD} x\\ ", "\\ ", "-p ", "@",
])
def test_long_input_stays_fast(piece):
    text = piece * (100_000 // len(piece))
    start = time.perf_counter()
    clean_for_disk(text)
    assert time.perf_counter() - start < 2.0
