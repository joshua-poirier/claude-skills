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

---
© 2025 Lubricate-AI. All rights reserved.
