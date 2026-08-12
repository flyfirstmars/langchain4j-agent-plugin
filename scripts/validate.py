from __future__ import annotations

import json
import re
import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_NAME = "langchain4j"
PLUGIN_VERSION = "1.0.0"
EXPECTED_SKILLS = {
    "langchain4j-agent-design",
    "langchain4j-anthropic-sdk",
    "langchain4j-mcp-client",
    "langchain4j-mcp-server",
    "langchain4j-openai-sdk",
    "langchain4j-review",
    "langchain4j-scaffold",
}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_manifests() -> None:
    manifests = (
        load_json(PACKAGE_ROOT / "plugin.json"),
        load_json(PACKAGE_ROOT / ".claude-plugin/plugin.json"),
        load_json(PACKAGE_ROOT / ".codex-plugin/plugin.json"),
    )
    if {manifest.get("name") for manifest in manifests} != {PLUGIN_NAME}:
        raise ValueError(f"Manifests must share the {PLUGIN_NAME} identity.")
    if {manifest.get("version") for manifest in manifests} != {PLUGIN_VERSION}:
        raise ValueError(f"Manifests must share version {PLUGIN_VERSION}.")


def validate_skills() -> None:
    skills = sorted((PACKAGE_ROOT / "skills").glob("*/SKILL.md"))
    skill_names = {skill.parent.name for skill in skills}
    if skill_names != EXPECTED_SKILLS:
        raise ValueError(
            f"The package must expose {sorted(EXPECTED_SKILLS)}; found {sorted(skill_names)}."
        )

    for skill in skills:
        directory_name = skill.parent.name
        skill_text = skill.read_text(encoding="utf-8")
        if not re.search(rf"^name:\s*{re.escape(directory_name)}\s*$", skill_text, re.MULTILINE):
            raise ValueError(
                f"skills/{directory_name}/SKILL.md frontmatter name must match its directory."
            )


def main() -> int:
    validate_manifests()
    validate_skills()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from error
