# cognition

[![CI](https://github.com/Lubricate-AI/claude-skills/actions/workflows/pull-request.yml/badge.svg?event=pull_request)](https://github.com/Lubricate-AI/claude-skills/actions/workflows/pull-request.yml)
[![Plugin version](https://img.shields.io/badge/dynamic/json?url=https://raw.githubusercontent.com/Lubricate-AI/claude-skills/main/cognition/.claude-plugin/plugin.json&query=$.version&label=version&color=blue)](cognition/.claude-plugin/plugin.json)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Pyright](https://img.shields.io/badge/pyright-checked-informational)](https://github.com/microsoft/pyright)
[![Bandit](https://img.shields.io/badge/bandit-checked-yellow)](https://github.com/PyCQA/bandit)
[![yamllint](https://img.shields.io/badge/yamllint-checked-brightgreen)](https://github.com/adrienverge/yamllint)
[![semantic-release](https://img.shields.io/badge/semantic--release-angular-e10079?logo=semantic-release)](https://github.com/semantic-release/semantic-release)

A Claude skills plugin providing LLM research workflows, Wikipedia-style knowledge authoring, and cognitive tools.

## Installation

### Via the marketplace

Add this marketplace to your Claude Code project settings (`.claude/settings.json`):

```json
{
  "plugins": {
    "marketplace": "https://github.com/Lubricate-AI/claude-skills"
  }
}
```

Then install individual plugins by name:

```bash
/plugins install cognition
/plugins install adversarial-review
```

### Via direct plugin install

Clone this repo and point your `.claude/settings.json` at the plugin directory you want:

```bash
git clone https://github.com/Lubricate-AI/claude-skills.git ~/claude-skills
```

```json
{
  "plugins": [
    { "source": "/Users/you/claude-skills/cognition" },
    { "source": "/Users/you/claude-skills/adversarial-review" }
  ]
}
```

Available plugins:

| Plugin | Description |
|--------|-------------|
| `cognition` | LLM research workflows and Wikipedia-style knowledge authoring |
| `adversarial-review` | Multi-agent PR review with parallel reviewers and adversarial loop |

## Updating

### Marketplace install

Re-run the install command to pull the latest version of a plugin:

```bash
/plugins install cognition
/plugins install adversarial-review
```

### Direct plugin install

Pull the latest changes in the cloned repo:

```bash
cd ~/claude-skills && git pull
```

Plugin changes take effect the next time Claude Code loads (restart or reload the window).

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

---
© 2025 Lubricate-AI. All rights reserved.
