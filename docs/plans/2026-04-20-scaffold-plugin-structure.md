# Scaffold Plugin Structure Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Create the foundational directory structure and metadata files for the `cognition` Claude plugin marketplace.

**Architecture:** A root-level `.claude-plugin/marketplace.json` acts as the marketplace entry point, listing the `cognition` plugin at `./cognition`. Inside `cognition/`, a `.claude-plugin/plugin.json` describes the plugin itself. Stub directories (`skills/`, `agents/`, `references/page-templates/`, `scripts/`) scaffold the future content areas.

**Tech Stack:** JSON (no build tools), bash for validation via `jq`, git for commits.

---

### Task 1: Create root marketplace metadata

**Files:**
- Create: `.claude-plugin/marketplace.json`

**Step 1: Create the `.claude-plugin/` directory and write `marketplace.json`**

```bash
mkdir -p .claude-plugin
```

Write `.claude-plugin/marketplace.json`:

```json
{
  "name": "cognition",
  "description": "Marketplace for the cognition Claude skills plugin",
  "owner": {
    "name": "Lubricate-AI"
  },
  "plugins": [
    {
      "name": "cognition",
      "description": "Skills and agents for LLM research, Wikipedia-style knowledge authoring, and cognitive workflows",
      "source": "./cognition",
      "author": {
        "name": "Lubricate-AI"
      },
      "keywords": ["cognition", "llm", "research", "knowledge", "skills"]
    }
  ]
}
```

**Step 2: Validate JSON**

Run: `jq . .claude-plugin/marketplace.json`
Expected: Pretty-printed JSON with no errors.

**Step 3: Commit**

```bash
git add .claude-plugin/marketplace.json
git commit -m "feat: add root marketplace.json for cognition plugin"
```

---

### Task 2: Create plugin-level metadata

**Files:**
- Create: `cognition/.claude-plugin/plugin.json`

**Step 1: Create the plugin directory and metadata**

```bash
mkdir -p cognition/.claude-plugin
```

Write `cognition/.claude-plugin/plugin.json`:

```json
{
  "name": "cognition",
  "description": "Skills and agents for LLM research, Wikipedia-style knowledge authoring, and cognitive workflows",
  "version": "0.1.0",
  "author": {
    "name": "Lubricate-AI"
  },
  "homepage": "https://github.com/Lubricate-AI/claude-skills",
  "repository": "https://github.com/Lubricate-AI/claude-skills",
  "license": "MIT",
  "keywords": ["cognition", "llm", "research", "knowledge", "skills"],
  "skills": "./skills/",
  "agents": "./agents/"
}
```

**Step 2: Validate JSON**

Run: `jq . cognition/.claude-plugin/plugin.json`
Expected: Pretty-printed JSON with no errors.

**Step 3: Commit**

```bash
git add cognition/.claude-plugin/plugin.json
git commit -m "feat: add cognition plugin.json metadata"
```

---

### Task 3: Create stub directories

**Files:**
- Create: `cognition/skills/.gitkeep`
- Create: `cognition/agents/.gitkeep`
- Create: `cognition/references/page-templates/.gitkeep`
- Create: `cognition/scripts/.gitkeep`

**Step 1: Create stub directories with `.gitkeep` files**

Git does not track empty directories. Each stub directory needs a `.gitkeep` file so it gets committed.

```bash
mkdir -p cognition/skills
mkdir -p cognition/agents
mkdir -p cognition/references/page-templates
mkdir -p cognition/scripts
touch cognition/skills/.gitkeep
touch cognition/agents/.gitkeep
touch cognition/references/page-templates/.gitkeep
touch cognition/scripts/.gitkeep
```

**Step 2: Verify directories exist**

Run: `find cognition -type f | sort`
Expected output:
```
cognition/.claude-plugin/plugin.json
cognition/agents/.gitkeep
cognition/references/page-templates/.gitkeep
cognition/scripts/.gitkeep
cognition/skills/.gitkeep
```

**Step 3: Commit**

```bash
git add cognition/skills/.gitkeep cognition/agents/.gitkeep cognition/references/page-templates/.gitkeep cognition/scripts/.gitkeep
git commit -m "feat: add stub directories for cognition plugin content areas"
```

---

### Task 4: Check for and remove leftover llm-wiki artifacts

**Context:** A prior session may have created a `llm-wiki/` directory and an older `.claude-plugin/` layout. The current workspace is clean per `git status`, but verify explicitly before proceeding.

**Step 1: Check for artifacts**

Run: `ls -la`
Look for: `llm-wiki/` directory or any unexpected files/directories not in the plan.

**Step 2: Remove if present**

If `llm-wiki/` exists:
```bash
git rm -r llm-wiki/
git commit -m "chore: remove llm-wiki artifacts, plugin is named cognition"
```

If no artifacts exist, skip this step entirely.

---

### Task 5: Update README.md

**Files:**
- Modify: `README.md`

**Step 1: Read current README**

Run: `cat README.md`
Current content is minimal: just `# cognition\nPlugin for Claude skills`.

**Step 2: Rewrite README.md**

Replace the full content of `README.md` with:

```markdown
# cognition

A Claude skills plugin providing LLM research workflows, Wikipedia-style knowledge authoring, and cognitive tools.

## Installation

Add to your Claude Code project by referencing this marketplace in your plugin configuration:

```json
{
  "marketplace": "https://github.com/Lubricate-AI/claude-skills"
}
```

Or install locally by cloning this repo and pointing your `.claude/settings.json` at it:

```json
{
  "plugins": [
    { "source": "/path/to/claude-skills/cognition" }
  ]
}
```

## Plugin Overview

| Directory | Purpose |
|-----------|---------|
| `skills/` | Reusable skill definitions invokable via the `Skill` tool |
| `agents/` | Agent configuration files |
| `references/page-templates/` | Page template references for knowledge authoring |
| `scripts/` | Utility scripts |

## Metadata

- **Marketplace config:** `.claude-plugin/marketplace.json`
- **Plugin config:** `cognition/.claude-plugin/plugin.json`
```

**Step 3: Verify README renders correctly**

Run: `cat README.md`
Expected: Full content matching what you wrote above, no truncation.

**Step 4: Commit**

```bash
git add README.md
git commit -m "docs: update README with installation instructions and plugin overview"
```

---

### Task 6: Final verification

**Step 1: Verify full directory structure**

Run: `find . -not -path './.git/*' -not -path './.context/*' | sort`

Expected output (order may vary):
```
.
./README.md
./.claude-plugin
./.claude-plugin/marketplace.json
./cognition
./cognition/.claude-plugin
./cognition/.claude-plugin/plugin.json
./cognition/agents
./cognition/agents/.gitkeep
./cognition/references
./cognition/references/page-templates
./cognition/references/page-templates/.gitkeep
./cognition/scripts
./cognition/scripts/.gitkeep
./cognition/skills
./cognition/skills/.gitkeep
./docs
./docs/plans
./docs/plans/2026-04-20-scaffold-plugin-structure.md
```

**Step 2: Validate both JSON files**

```bash
jq . .claude-plugin/marketplace.json && echo "marketplace.json OK"
jq . cognition/.claude-plugin/plugin.json && echo "plugin.json OK"
```

Expected: Both print valid JSON followed by their OK message.

**Step 3: Confirm no llm-wiki artifacts**

Run: `ls | grep llm`
Expected: No output (empty).

**Step 4: Check git log**

Run: `git log --oneline`
Expected: Several commits corresponding to each task above, plus the initial commit.
