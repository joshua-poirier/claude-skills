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
