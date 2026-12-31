# Changelog

## v1.1.5 (2027-01-01)

Notes that the recall hook gives to Claude now stand between two markers. A line
above them says that they are stored data and not instructions. The markers
change with every call, so a stored note does not know how to close them. Line breaks and
control characters inside a note become a space.

The session id is cleaned before it becomes part of a file name. Before, an id
with `../` in it could make a hook write its small status file outside the temp
folder. The ids that Claude Code gives out never look like that, their files
keep their names.

Both points were named by the maintainer of buildwithclaude. Thank you.

## v1.1.4 (2026-12-29)

Four ways to write a password were not recognised, so the whole password or a
part of it could be written to disk: an option value with an escaped space, an
address whose password contains an `@`, `sshpass -p` and `mysql -p` with the
password attached. The files stay on your own computer.

The end of such a password can not be found reliably. From its start on, the
rest of that line is now dropped. The lines after it stay. Harmless text can go
with it: after a `mysql` command the next `-p` with something attached counts as
a password, even when it belongs to another command. A few rare spellings are
still not recognised, for example a value given through the `SSHPASS` variable.

Older entries are not changed. The places to look through are listed under
v1.1.2.

## v1.1.3 (2026-12-29)

No hook script started when the path of the plugin folder contained a space, for
example under a Windows user name such as `Jane Doe`. The plugin looked
installed, but it stored and checked nothing. The hook commands now quote the
path. The same goes for the shell lines of
`/evolving-update`.

## v1.1.2 (2026-12-28)

Before 1.1.2, some hooks wrote text to disk without redacting it first: the
command log (for example `npm install -g` with a token in the command), the log
of blocked commands, sentences saved before a chat is compacted, the excerpt of
the last answer in the stop-gate log and the address in the page-scan log. The
files stay on your own computer. The first heading of a new handoff or plan and
the text of a reminder were also copied into other files as they were. All of
these now redact known credential formats before the text is shortened and
written. If redaction is not available, the text is left out.

More formats are recognised: `token=` and `secret=`, options such as
`--token VALUE`, keys inside JSON, `curl --user name:password` and private keys
longer than 4,000 characters.

The scan of fetched web pages never saw the page text of Claude Code's own
WebFetch tool, because it read a field that this tool does not send. It now
reads the right one, so warnings about hidden instructions can appear for the
first time.

Older entries are not changed. If you typed keys into commands, look through
`_memory/analytics/evolution-log.jsonl`, `_memory/security/`,
`_memory/experiences/`, `_ledgers/`, `_inbox/` and `_graph/`.

## v1.1.1 (2026-12-28)

Marketplace updates used to lose stored corrections and the session count when
Claude Code replaced the plugin folder. Starting with 1.1.1, these are kept in
the plugin data directory and survive updates. Git clone installs were never
affected.
To carry over data from a marketplace install of 1.1.0 or older, copy its
`_memory` folder into the plugin data directory by hand.

## v1.1.0 (2026-06-13) - Self-* organism

The complete self-improving loop, ported and genericized from the production Evolving
system. Cold data: every ledger starts empty and builds from your own sessions.

### Added
- **Self-Star Doctor** (`scripts/doctor.py`, `/health`): install-time health assistant
  with a green/yellow/red board across 7 junctions (delegation, fitness, autoevolve,
  steward, verifier-spine, security, kairn-link). Conservative create-only heal
  (consent-gated on `settings.json`, never overwrites/deletes). Runs its synthetic pulse
  in an isolated scratch copy - never touches your real data. Dual trigger: a guarded
  once-per-install SessionStart check + the re-runnable `/health`.
- **Self-* loop**: cognitive-fitness scoring, AutoEvolve config self-tuning (on by
  default with sparse-data guards + a no-regression auto-revert; one-step off-switch
  documented in the README), a steward maintenance engine, and an EPT verifier-spine
  with an opt-in autonomy layer (off by default).
- **Security apparatus**: a content-scanner (prompt-injection + planted-secret detection
  on fetched content), an agent-output sanitizer, and an injection-attempt ledger + a
  user-merge allowlist on the existing 10-tier bash classifier.
- **Substrate**: graph-compute pipeline, artifact registration, concurrency-safe
  telemetry writers.
- `docs/JUNCTIONS.md`: file-level inventory of all 7 junctions.

### Requires
- [Kairn](https://github.com/primeline-ai/kairn) (`pip install kairn-ai`) as a prerequisite
  for the memory layer. The Doctor detects and guides if it is absent.

## v1.0.0 (2026-03-17)

Initial release.

### Features
- 4 feedback loops: LEARN, HEAL, EVOLVE, CONTEXT
- 3-tier progressive activation (Safety -> Learning -> Deep)
- 15 slash commands
- 5 specialized agents
- 2 auto-activating skills (system-boot, evolution-guide)
- 10 hook scripts (4 Tier 1, 3 Tier 2, 3 Tier 3)
- 10-tier bash security system
- Hook health sentinel with per-hook verification
- 20 pre-warmed experiences
- 25 context routes
- 12 curated patterns
- 5 behavioral rules
- Session counter with double-increment guard
- Evolution changelog (/evolution command)
- Version check (/evolving-update command)

### Architecture
- Claude Code plugin (hooks/hooks.json, no settings.json modification)
- Portable paths via setup.sh (replaces ${CLAUDE_PLUGIN_ROOT} placeholders with absolute paths)
- common.py shared utilities (sentinel, session counter, safe JSON, experience creation)
- Fail-open hooks (never block tool execution)
- Bash 3.2 compatible shell scripts
- Python 3.10+ stdlib only (no pip dependencies)
