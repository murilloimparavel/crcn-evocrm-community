#!/usr/bin/env python3
"""Guard critical CRM capabilities before a release candidate is staged."""
import argparse
from pathlib import Path
import re
import sys


CONTRACTS = {
    "knowledge entry publishing": {
        "controllers/api/v1/knowledge_entries_controller.rb": r"def publish\b",
        "controllers/api/v1/knowledge_entries_controller.rb#update": r"def update\b",
    },
    "knowledge graph capabilities": {
        "services/knowledge/graph_indexer.rb": r"class GraphIndexer\b",
        "services/knowledge_runtime/graph_retrieval.rb": r"class GraphRetrieval\b",
        "jobs/knowledge/graph_index_job.rb": r"class Knowledge::GraphIndexJob\b",
    },
    "assignments claim route and action": {
        "controllers/api/v1/conversations/assignments_controller.rb": r"def claim\b",
        "controllers/api/v1/conversations/assignments_controller.rb#permission": r"claim:\s*'conversations\.update'",
        "@routes": r"post\s+['\"]assignments/claim['\"]\s*,\s*to:\s*['\"]conversations/assignments#claim['\"]",
    },
    "Instagram token expiry preservation": {
        "services/evolution_hub/channel_connected_handler.rb": r"channel\.expires_at\s*=\s*parsed_expires_at\s+if\s+parsed_expires_at",
        "services/evolution_hub/channel_connected_handler.rb#source": r"meta\['token_expires_at'\].*ig_connection\['token_expires_at'\]",
    },
}


def verify(app_root, routes_path=None):
    failures = []
    for capability, checks in CONTRACTS.items():
        for label, pattern in checks.items():
            relative_path, _, description = label.partition("#")
            if relative_path == "@routes":
                path = routes_path or app_root.parent / "config/routes.rb"
            else:
                path = app_root / relative_path
            if not path.is_file():
                failures.append(f"{capability}: missing {path}")
                continue
            content = path.read_text(encoding="utf-8")
            if not re.search(pattern, content):
                detail = f" ({description})" if description else ""
                failures.append(f"{capability}: contract missing in {path}{detail}")
    controller = app_root / "controllers/api/v1/knowledge_entries_controller.rb"
    if controller.is_file():
        content = controller.read_text(encoding="utf-8")
        for action in ("publish", "update"):
            method = re.search(rf"^\s*def {action}\b(.*?)(?=^\s*def\s+\w+|\Z)", content,
                               re.MULTILINE | re.DOTALL)
            if method and "legacy_default?" in method.group(1):
                failures.append(f"knowledge entry publishing: {action} restricts publication to legacy_default?")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crm_app", type=Path, help="CRM app directory to inspect")
    parser.add_argument("--routes", type=Path, help="CRM routes.rb path, defaults beside app/")
    args = parser.parse_args()
    failures = verify(args.crm_app, args.routes)
    if failures:
        print("CRM capability gate failed:", file=sys.stderr)
        print("\n".join(f"- {failure}" for failure in failures), file=sys.stderr)
        return 1
    print("CRM capability gate passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
