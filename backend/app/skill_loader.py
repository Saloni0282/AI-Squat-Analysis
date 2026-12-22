from __future__ import annotations
from typing import Any, Dict, Tuple
import yaml
from .config import SKILL_YAML_PATH, SKILL_MD_PATH


def load_skill_yaml() -> Dict[str, Any]:
    """Always read live from disk so edits take effect immediately without restart."""
    with open(SKILL_YAML_PATH, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict) or "rules" not in data:
        raise ValueError("Invalid skill YAML: missing top-level 'rules' list.")
    return data


def load_skill_raw() -> Tuple[str, str]:
    yaml_text = SKILL_YAML_PATH.read_text(encoding="utf-8")
    md_text = SKILL_MD_PATH.read_text(encoding="utf-8") if SKILL_MD_PATH.exists() else ""
    return yaml_text, md_text


def save_skill_yaml(raw_yaml: str) -> Dict[str, Any]:
    """Validate before saving so a typo never corrupts the live skill file."""
    parsed = yaml.safe_load(raw_yaml)
    if not isinstance(parsed, dict):
        raise ValueError("Skill YAML must be a mapping object.")
    if "rules" not in parsed or not isinstance(parsed["rules"], list):
        raise ValueError("Skill YAML must contain a 'rules' list.")
    for idx, rule in enumerate(parsed["rules"]):
        if not isinstance(rule, dict) or not rule.get("id") or not rule.get("name"):
            raise ValueError(f"Rule at index {idx} must define 'id' and 'name'.")
        if "source" not in rule or not rule["source"].get("reference_pages"):
            raise ValueError(f"Rule '{rule.get('id')}' must cite source.reference_pages.")
    SKILL_YAML_PATH.write_text(raw_yaml, encoding="utf-8")
    return parsed
