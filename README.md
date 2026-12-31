# Evolving Lite

A free Claude Code plugin that stores your corrections and can bring them back before a later tool call. For people who keep telling Claude the same thing. How it works: [primeline.cc/products/evolving-lite](https://primeline.cc/products/evolving-lite)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-1.1.5-green.svg)](CHANGELOG.md)
[![Works with Claude Code](https://img.shields.io/badge/works%20with-Claude%20Code-orange.svg)](https://docs.anthropic.com/en/docs/claude-code)


![evolving-lite](assets/hero.png)

https://github.com/user-attachments/assets/d7a5847f-c76e-423d-ad96-13b8e1bd382a

**Claude Code that learns from you.** Install once. Work normally. When you tell Claude it keeps making the same mistake, the system stores that correction, and can feed it back as context before a later tool call.

> **Example:** you tell Claude "You keep forgetting to check tsconfig first". The plugin stores that. Later, when Claude is about to run something similar, it can put your correction back in front of Claude.

## Self-Star Doctor (`/health`)

Evolving Lite ships its own install-time health assistant. The **Self-Star Doctor**
runs a synthetic pulse through every junction of the self-improving loop and prints a
green/yellow/red board:

```
 ✓ delegation       GREEN  synthetic prompt -> valid delegation decision row
 ✓ fitness          GREEN  event -> bounded cognitive-fitness score, read back
 ✓ autoevolve       GREEN  optimizer present, kill-switches OK, one scored cycle
 ✓ steward          GREEN  zero false findings on a clean repo
 ✓ verifier-spine   GREEN  EPT spine resolves; markerless claim blocked
 ✓ security         GREEN  tier-check classifies + scanner flags a planted secret
 ✓ kairn-link       GREEN  Kairn installed + reachable
```

It runs **once automatically** on your first session and is re-runnable any time with
`/health`. It heals conservatively (creates only missing empty scaffolding, asks before
touching `settings.json`, never overwrites or deletes) and runs its pulse in an isolated
scratch copy, so it never touches your real data.

## What Makes This Different

Most Claude Code tools add features. Evolving Lite adds **feedback loops**.

**It learns from corrections.** From session 3, say "You keep forgetting to check tsconfig first" and the detector recognises the repeat signal and stores it as an experience. From session 10, before Claude runs a Write, Edit, Bash or Task call, the system compares that call's input against your stored experiences and can add up to two matching ones to Claude's context. Matching needs at least two shared keywords, so it is a real filter, not a guarantee. The store lives with the plugin install or in its marketplace data folder, so projects sharing that install share it.

**It activates progressively.** Session 1: safety net only. Session 3: learning kicks in. Session 10: deep memory. You're never overwhelmed, and each tier earns trust before the next one activates.

**Hook health.** To check hook health, run the `health-monitor` agent or `/health` to inspect hook sentinel files.

**Session summaries get archived.** The archival hook moves session summaries older than 30 days. It also archives experiences older than 90 days with fewer than two uses and age-decayed relevance below 30. User corrections and preferences are retained.

## Self-Evolution is ON

Evolving Lite **self-tunes its own delegation config from your sessions** out of the
box. AutoEvolve watches the outcomes of delegation decisions and adjusts the routing
config when it sees a real, repeated signal. This is the headline feature - and it is
on by default - so here is exactly how it is kept safe and how to turn it off.

**Guardrails that ship with it (so a fresh install never tunes on noise):**
- It holds fire on thin data: no config mutation happens for a task type until it has
  crossed a minimum sample threshold (N=8 real outcomes). A day-1 install mutates nothing.
- An asymmetric trust model (lose-trust-fast) plus a floor prevents a single bad batch
  from swinging the config.
- A **no-regression guard**: a proposed mutation only persists if it scores at least as
  well as the current static baseline. Anything below baseline is automatically reverted
  and logged.
- It is **per-target**: only targets that empirically improve self-tune; the rest stay off.

**Turn it off in one step.** Set this in `_graph/cache/delegation-config.json`:

```json
"mutation_rules": { "v2_tuning_enabled": false }
```

That halts all config self-tuning immediately.

**Inspect / revert what it changed.** Every reverted mutation is recorded in
`_autoevolve/rejected/`. Applied changes live in `_graph/cache/detection-index.json`
and `_graph/cache/context-router.json`. Diff both files against git to see what changed and revert any line by hand.

> This switch controls only AutoEvolve's config self-tuning, while the separate autonomy layer
> (an autonomy lease and the stop gate) has enforcement off by default.
> With an autonomy lease and `STOP_GATE_ENFORCE_NARROWED=1`, the stop gate blocks any completion claim missing `[EPT-TRIGGER]`, `[EPT-EFFECT]` or `[EPT-CONSUMER]`.
> This applies even when the claim cites files or test counts.
> Otherwise, the gate only logs these claims.

## Honest Scope

Evolving Lite is a **reference implementation** of a complete self-improving agent loop -
it is heavy by design (delegation + fitness + autoevolve + steward + an EPT verifier-spine
+ a security tier system + a graph/memory substrate). **[Kairn](https://github.com/primeline-ai/kairn) is optional.**
The recall hook always matches by shared keywords. Kairn is optional and never changes the overall status.
If you want lightweight session memory only, the
[Starter System](https://github.com/primeline-ai/claude-code-starter-system) is the smaller
entry point. See [docs/JUNCTIONS.md](docs/JUNCTIONS.md) for the file-level map of all 7 junctions.

One honesty note on the fitness signal: delegation outcomes are scored from what the loop can actually observe - dispatching a subagent counts as *neutral*, not positive (an action is not a success), and only the quality heuristic or a missed delegation moves a score. The signal measures routing discipline, not work quality.

## Quick Install

```bash
# 1. Clone into your skills directory - this is what makes it load
mkdir -p ~/.claude/skills
git clone https://github.com/primeline-ai/evolving-lite ~/.claude/skills/evolving-lite

# 2. Run setup (checks the hook setup)
bash ~/.claude/skills/evolving-lite/setup.sh

# 3. Start Claude Code
claude
```

Three steps, no API key, no build step. Confirm it loaded with `claude plugin list`:

```
evolving-lite@skills-dir   Status: ✔ loaded
```

If `~/.claude/skills/` did not exist before step 1, restart Claude Code once so it
starts watching the new directory. If it already existed, the plugin is picked up in
the session you are in.

On first start:

```
Evolving Lite v1.1.5 | Session 1 | Tier 1 (Safety) | 20 experiences
```

### If you installed it from a plugin marketplace

Stored corrections and the session count live in `~/.claude/plugins/data/` and
survive updates. Self-tuned routing settings in `_graph/cache` start again from
the shipped values with each new version. `claude plugin uninstall` deletes your
stored data unless you add `--keep-data`.

### Requirements

- Claude Code 2.1.69+
- Python 3.10+ (Kairn itself needs 3.11+)
- Bash 3.2+ (macOS stock bash works)
- **On Windows: concurrent-write safety is not guaranteed.** `locked_json_rmw`
  uses `fcntl`, which is POSIX-only; on Windows it degrades to a lock-free
  fallback, so two hooks writing the same JSON file at the same moment can lose
  one of the writes. This is about concurrent *processes*, not about how many
  people or sessions are involved - a single Claude Code session fires many
  hooks as separate processes, so one session is enough to hit it. Sequential
  single-writer use is fine. A CI run did demonstrate the loss (49 of 50
  appends survived); that test is now skipped on Windows rather than passing by
  luck, so CI no longer checks this - the limitation stands until the module
  implements real Windows locking.
- **On Windows: Git Bash.** Every hook is registered in shell form starting with
  `bash`, and Claude Code only routes shell-form hooks through Git Bash when Git
  Bash is installed - otherwise it falls back to PowerShell, where `bash ...` is
  not a command and no hook runs. Git Bash ships with
  [Git for Windows](https://git-scm.com/download/win). Not verified on a Windows
  machine; the behaviour is taken from the Claude Code hooks documentation.

## What to Expect

**Day 1** - You install it and work normally. The context hook estimates usage from transcript tokens. It warns at 70% and prompts for a handoff at 93%. The hook assumes a 1M window (200k for Haiku) unless `EVOLVING_CONTEXT_WINDOW` is set, and a valid status-line percentage file takes precedence. Dangerous bash commands get blocked. 20 pre-warmed experiences ship with the install, ready for recall once it reaches session 10. You barely notice it's there.

**Week 1 (Session 3+)** - The learning tier activates. When you tell Claude it keeps making the same mistake, the system captures the correction. Exploration tasks start routing to cheaper models automatically. Each session ends with an auto-generated summary of what happened and what's next.

**Month 1 (Session 10+)** - Deep memory kicks in. While Claude thinks, the system searches your stored experiences and can inject a matching one before you ask. Old data gets archived automatically. Before compaction, the PreCompact hook saves up to five sentences that state a root cause, a decision with a reason, or a lesson. It feels less like a tool and more like a colleague who keeps notes.

## How It Works

### 4 Feedback Loops

The system runs on 4 loops that operate in the background. You don't invoke them - they fire on Claude Code events (session start, tool use, prompt submit, session end).

```
LEARN    You correct Claude → correction stored → can surface as context later
CONTEXT  Session transcript token usage or status-line percentage file if present → warning at 70%, handoff prompt at 93%
HEAL     Check hook sentinel files with the health-monitor agent or /health
EVOLVE   Usage tracked → stale data archived → routes refined → system stays lean
```

| Loop | Hooks | What changes |
|------|-------|-------------|
| **Learn** | correction-detector, thinking-recall | Your corrections come back to Claude as context |
| **Context** | context-warning, precompact-extract | The hook assumes a 1M window (200k for Haiku) unless `EVOLVING_CONTEXT_WINDOW` is set, and a valid status-line percentage file takes precedence. It warns at 70% and prompts for a handoff at 93%. Before compaction, the PreCompact hook saves up to five sentences that state a root cause, a decision with a reason, or a lesson. |
| **Heal** | health-monitor agent, /health | Flags missing sentinel files, for hooks that write one |
| **Evolve** | usage-tracker, auto-archival | The system prunes itself and stays fast |

### Tiered Activation

The table shows which hooks wait for a tier. Every other registered hook runs from session 1.

| Tier | Sessions | What activates | Purpose |
|------|----------|----------------|---------|
| **1 - Safety** | 1+ | Every hook without a tier check, for example context-warning, security-tier-check, health-sentinel, usage-tracker | Monitoring and protection |
| **2 - Learning** | 3+ | correction-detector, delegation-enforcer, session-summary | Learn from you, delegate smartly |
| **3 - Deep** | 10+ | thinking-recall, auto-archival, precompact-extract | Proactive memory, self-maintenance |

### Pre-warmed Experiences

Ships with 20 battle-tested experiences from real Claude Code workflows: debugging patterns, context management, session continuity, delegation strategies, and common gotchas. The store is populated on install rather than empty, so deep recall has something to match against as soon as it activates.

## Commands

All commands are optional. The system works fully automatically without using any of them.

| Command | What it does |
|---------|-------------|
| `/health` | Run the Self-Star Doctor - green/yellow/red board across all 7 junctions |
| `/debug` | 4-phase structured debugging (observe → hypothesize → test → fix) |
| `/plan-new` | Plan complex work with discovery phase and kill criteria |
| `/remember` | Explicitly save a learning, decision, or pattern to memory |
| `/whats-next` | Current project status and suggested next step |
| `/context-stats` | Context window usage with visual indicator |
| `/sparring` | Adversarial brainstorming - Claude takes the opposing position |
| `/think` | Apply thinking frameworks (80/20, First Principles, Inversion, SWOT) |
| `/evolution` | See what the system learned, archived, and optimized recently |
| `/evolving-update` | Check for updates and install them |
| `/review` | Structured code review with severity categorization |
| `/create-command` | Scaffold a new custom slash command |
| `/create-hook` | Scaffold a new automation hook |
| `/haiku` `/sonnet` `/opus` | Switch model tier |

## What's Inside

```
evolving-lite/
├── .claude-plugin/plugin.json      # Plugin manifest
├── commands/              (16)     # Slash commands
├── agents/                (6)      # Specialized sub-agents
│   ├── integrity-checker           # Cross-reference validation
│   ├── integrity-fixer             # Auto-repair inconsistencies
│   ├── health-monitor              # System diagnostics
│   ├── whats-next                  # Status and next steps
│   ├── planner                     # Plan review and hardening
│   └── autoevolve-optimizer        # Proposes and scores config mutations
├── skills/                (2)      # Auto-activating skills
│   ├── system-boot                 # Session startup context loading
│   └── evolution-guide             # System evolution transparency
├── hooks/
│   ├── hooks.json                  # All hook registrations
│   ├── scripts/           (17)     # Hook scripts, run-py launcher, sanitizer
│   ├── scripts/lib/common.py       # Shared foundation (logging, sentinel, rate limiting)
│   └── security-tiers.json         # 10-tier bash command classification
├── knowledge/
│   ├── rules/             (5)      # Behavioral rules
│   └── patterns/          (12)     # Reusable reasoning patterns
├── _memory/                        # Your data (grows through usage)
│   ├── experiences/                # Learned patterns and solutions
│   │   └── _prewarmed/   (20)     # Starter experiences
│   ├── sessions/                   # Session summaries
│   ├── projects/                   # Project state
│   └── analytics/                  # Usage counters + evolution log
└── _graph/cache/                   # Routing and scoring configs
```

## The Ecosystem

Evolving Lite is the foundation. Each layer above is optional, free, and strengthens the one below.

```
                    Quantum Lens
                   (Deep Analysis)
                         │
                  PrimeLine Skills
               (Workflow Improvement)
                         │
            Universal Planning Framework
                  (Better Plans)
                         │
                       Kairn
               (Semantic Memory)
                         │
    ══════════ EVOLVING LITE ══════════
          (Self-Evolving Foundation)
```

| Tool | What it adds | Install |
|------|-------------|---------|
| [**Kairn**](https://github.com/primeline-ai/kairn) | Semantic memory search - "How did I solve the auth problem?" works even when you used different words | `pip install kairn-ai` (Python 3.11+) |
| [**PrimeLine Skills**](https://github.com/primeline-ai/primeline-skills) | 5 workflow skills: debugging (ACH method), delegation scoring, TDD planning, code review, config architecture | `git clone` into `~/.claude/skills/` |
| [**UPF**](https://github.com/primeline-ai/universal-planning-framework) | Multi-stage planning with adversarial hardening - 21 anti-patterns, 6 adversarial perspectives, kill criteria | `git clone` or `curl` one-liner |
| [**Quantum Lens**](https://github.com/primeline-ai/quantum-lens) | 7 cognitive lenses with anti-convergence - analysis that structurally can't groupthink | See its README |

The recall hook always matches by shared keywords. Kairn is a separate MCP server Claude can query for semantic search over what you store in it.

Start without extras. Add what you need when you need it.

## Security & Privacy

- **All data stays local.** No network calls from any hook. Zero telemetry.
- **No settings.json modification.** Standard Claude Code plugin system - nothing injected.
- **10-tier bash security.** From blocking `rm -rf /` and reverse shells to logging `npm install -g`.
- **Sentinel verification.** Some hooks write a sentinel file as proof they ran. The health-monitor agent flags missing sentinel files.
- **Known credential formats are redacted before text is written.** Every hook that stores your prompts, commands, addresses or parts of the chat runs that text through one shared pattern set first, then shortens it: cloud access keys, whole private-key blocks, JWTs, bearer and basic auth, connection strings with an inline password, vendor tokens (GitHub, Slack, Google, Stripe, Twilio, GitLab, npm, DigitalOcean, SendGrid, Shopify) and `api_key=` / `password=` / `token=` / `AccountKey=` style assignments, also in JSON or as an option (`--token VALUE`). Passwords given to `sshpass -p` and `mysql -p` are recognised too. For those two, for an option value with an escaped space and for an address whose password contains an `@`, the rest of the line is dropped. Harmless text can go with it, for example a later `-p` option of another command. **Known gaps:** only these forms are recognised, a credential written in any other way is stored as it is. A bare high-entropy string with no keyword and no vendor prefix - a naked hex or base64 key on its own - is not matched, because catching it needs entropy guessing that would also flag ordinary text. A value under 12 characters after a keyword is not matched either. Treat `_memory/` as you would any other local file.
- **Full transparency.** Run `/evolution` anytime. Read `_memory/` - it's all JSON and markdown.

## FAQ

<details>
<summary><strong>Does this slow down Claude Code?</strong></summary>

Every hook has a timeout - 10 seconds for most, 15 for the heavier session-start checks. If a hook takes longer, it's skipped rather than blocking you. Most complete in 20-50ms.
</details>

<details>
<summary><strong>What if Claude Code updates and breaks something?</strong></summary>

To check hook health, run the `health-monitor` agent or `/health` to inspect hook sentinel files. Run `/evolving-update` to get the latest fixes.
</details>

<details>
<summary><strong>Can I use this alongside other plugins?</strong></summary>

Yes. Evolving Lite uses the standard plugin system. It doesn't interfere with other plugins or custom hooks - they run in parallel.
</details>

<details>
<summary><strong>What if the system learns something wrong?</strong></summary>

Delete the file from `_memory/experiences/` by hand. The archival hook moves experiences older than 90 days with fewer than two uses and age-decayed relevance below 30.
</details>

<details>
<summary><strong>Does this work with Cursor or Windsurf?</strong></summary>

Evolving Lite is built for Claude Code (CLI). The hooks use Claude Code's plugin system. For other editors, look at [Kairn](https://github.com/primeline-ai/kairn) as a standalone MCP server - it works with any MCP-compatible client.
</details>

<details>
<summary><strong>How big does the data get?</strong></summary>

The archival hook moves session summaries older than 30 days. It also archives experiences older than 90 days with fewer than two uses and age-decayed relevance below 30. User corrections and preferences are retained.
</details>

<details>
<summary><strong>Can I go back to vanilla Claude Code?</strong></summary>

Anytime. For a marketplace install, use `claude plugin uninstall` with `--keep-data` to keep your experiences. For a git clone, delete `~/.claude/skills/evolving-lite`. Your experiences stay as JSON files inside that folder, so copy them out first if you want to keep them - keep them for later or delete the folder for clean removal.
</details>

## Upgrading from Starter System

If you're using [claude-code-starter-system](https://github.com/primeline-ai/claude-code-starter-system), Evolving Lite is the next step. Starter System gives you session memory and handoffs. Evolving Lite adds automated learning, self-healing, progressive activation, delegation, security, and 23 hook registrations.

Your existing memory files are compatible - clone Evolving Lite into `~/.claude/skills/` and remove the Starter System folder.

## Uninstall

For a marketplace install, use `claude plugin uninstall` and add `--keep-data` to save your memory data. For a git clone, delete `~/.claude/skills/evolving-lite`. Your memory data lives inside that folder, so move it elsewhere first if you might come back.

## License

MIT - free to use, modify, and distribute.

## Credits

Built by [PrimeLine AI](https://primeline.cc). Extracted from [Evolving](https://primeline.cc/blog/knowledge-architecture), a production AI orchestration system with 130+ sessions and 6 months of daily use.

---

## Part of the PrimeLine Ecosystem

| Tool | What It Does | Deep Dive |
|------|-------------|-----------|
| [**Evolving Lite**](https://github.com/primeline-ai/evolving-lite) | Self-improving Claude Code plugin - memory, delegation, self-correction | [Blog](https://primeline.cc/blog/knowledge-architecture) |
| [**Kairn**](https://github.com/primeline-ai/kairn) | Persistent knowledge graph with context routing for AI | [Blog](https://primeline.cc/blog/knowledge-architecture) |
| [**tmux Orchestration**](https://github.com/primeline-ai/claude-tmux-orchestration) | Parallel Claude Code sessions with heartbeat monitoring | [Blog](https://primeline.cc/blog/tmux-orchestration) |
| [**UPF**](https://github.com/primeline-ai/universal-planning-framework) | Multi-stage planning with adversarial hardening | [Blog](https://primeline.cc/blog/planning-framework-dsv-reasoning) |
| [**Quantum Lens**](https://github.com/primeline-ai/quantum-lens) | 7 cognitive lenses for multi-perspective analysis | [Blog](https://primeline.cc/blog/quantum-lens-multi-agent-analysis) |
| [**PrimeLine Skills**](https://github.com/primeline-ai/primeline-skills) | 5 production-grade workflow skills for Claude Code | [Blog](https://primeline.cc/blog/score-based-auto-delegation) |
| [**Starter System**](https://github.com/primeline-ai/claude-code-starter-system) | Lightweight session memory and handoffs | [Blog](https://primeline.cc/blog/session-management) |

**[@PrimeLineAI](https://x.com/PrimeLineAI)** · [primeline.cc](https://primeline.cc) · [Free Guide](https://primeline.cc/guide)
