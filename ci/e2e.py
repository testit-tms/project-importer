#!/usr/bin/env python3
"""E2E helpers for project-importer against a Test IT stand."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

EXPECTED_SECTIONS = {"E2E Root", "E2E Nested"}
EXPECTED_WORK_ITEMS = {
    "Shared Login": "SharedSteps",
    "Case With Shared Step": "TestCases",
    "Simple Case": "TestCases",
}


def env(name: str, required: bool = True) -> str:
    value = os.environ.get(name, "").strip()
    if required and not value:
        raise SystemExit(f"{name} is required")
    return value


def base_url() -> str:
    return env("TMS_URL").rstrip("/")


def request(method: str, path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    last_error: Exception | None = None
    for attempt in range(1, 5):
        req = urllib.request.Request(
            f"{base_url()}{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"PrivateToken {env('TMS_PRIVATE_TOKEN')}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as ex:
            if ex.code == 404:
                return None
            if ex.code >= 500 and attempt < 4:
                print(f"WARN: {method} {path} -> {ex.code}, retry {attempt}", file=sys.stderr)
                time.sleep(attempt)
                continue
            detail = ex.read().decode(errors="replace")
            raise SystemExit(f"{method} {path} -> {ex.code}: {detail}") from ex
        except OSError as ex:
            last_error = ex
            if attempt == 4:
                break
            print(f"WARN: {method} {path} failed: {ex}, retry {attempt}", file=sys.stderr)
            time.sleep(attempt)
    raise SystemExit(f"{method} {path} failed after retries: {last_error}")


def search_projects(name: str | None = None) -> list[dict]:
    found: list[dict] = []
    skip = 0
    while True:
        page = request(
            "POST",
            f"/adapters/projects/search?Skip={skip}&Take=100",
            {"name": name, "isDeleted": False} if name else {"isDeleted": False},
        ) or []
        found.extend(page)
        if len(page) < 100:
            return found
        skip += 100


def find_project(name: str) -> dict | None:
    for project in search_projects(name):
        if project.get("name") == name:
            return project
    return None


def archive_project(project_id: str) -> None:
    request("DELETE", f"/api/v2/projects/{project_id}")
    print(f"Archived project {project_id}")


def archive_by_name(name: str) -> None:
    project = find_project(name)
    if project is None:
        print(f"Project not found (no-op): {name}")
        return
    archive_project(project["id"])


def archive_matching(prefix: str, suffix: str) -> None:
    matched = [
        p for p in search_projects()
        if str(p.get("name", "")).startswith(prefix) and (not suffix or str(p.get("name", "")).endswith(suffix))
    ]
    for project in matched:
        archive_project(project["id"])
    print(f"Archived {len(matched)} project(s) matching {prefix}*{suffix}")


def collect_section_names(sections: list[dict]) -> set[str]:
    names: set[str] = set()
    for section in sections:
        if section.get("name"):
            names.add(section["name"])
        names |= collect_section_names(section.get("children") or section.get("sections") or [])
    return names


def validate(project_name: str) -> None:
    project = find_project(project_name)
    if project is None:
        raise SystemExit(f"Imported project not found: {project_name}")

    project_id = project["id"]
    sections = request("GET", f"/adapters/projects/{project_id}/sections") or []
    section_names = collect_section_names(sections)
    missing_sections = EXPECTED_SECTIONS - section_names
    if missing_sections:
        raise SystemExit(f"Missing sections: {sorted(missing_sections)}; got {sorted(section_names)}")

    items = request(
        "POST",
        "/adapters/workItems/search?Take=100",
        {"filter": {"projectIds": [project_id], "isDeleted": False}},
    ) or []
    by_name = {item.get("name"): item for item in items}
    missing_items = [name for name in EXPECTED_WORK_ITEMS if name not in by_name]
    if missing_items:
        raise SystemExit(f"Missing work items: {missing_items}; got {sorted(by_name)}")

    for name, entity_type in EXPECTED_WORK_ITEMS.items():
        actual = by_name[name].get("entityTypeName")
        if actual != entity_type:
            raise SystemExit(f"{name}: expected {entity_type}, got {actual}")

    detailed = request("GET", f"/adapters/workItems/{by_name['Case With Shared Step']['id']}")
    tags = {t.get("name") for t in (detailed.get("tags") or [])}
    if not {"e2e", "importer"} <= tags:
        raise SystemExit(f"Case With Shared Step tags mismatch: {sorted(tags)}")
    if not detailed.get("attachments"):
        raise SystemExit("Case With Shared Step has no attachments")
    steps = detailed.get("steps") or []
    if not any(step.get("workItem") or step.get("workItemId") for step in steps):
        raise SystemExit("Case With Shared Step is missing shared step reference")

    print(f"Validated project {project_name} ({project_id})")


def main(argv: list[str]) -> None:
    if len(argv) < 2:
        raise SystemExit("usage: e2e.py prepare|validate|cleanup-name|cleanup-pr")
    cmd = argv[1]
    if cmd == "prepare":
        archive_by_name(env("TMS_CI_PROJECT_NAME"))
    elif cmd == "validate":
        validate(env("TMS_CI_PROJECT_NAME"))
    elif cmd == "cleanup-name":
        archive_by_name(env("TMS_CI_PROJECT_NAME"))
    elif cmd == "cleanup-pr":
        archive_matching(env("TMS_CI_NAME_PREFIX"), env("TMS_CI_NAME_SUFFIX", required=False))
    else:
        raise SystemExit(f"unknown command: {cmd}")


if __name__ == "__main__":
    main(sys.argv)
