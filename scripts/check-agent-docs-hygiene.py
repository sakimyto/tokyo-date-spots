#!/usr/bin/env python3
"""公開する開発文書の量、参照先、スキルの同期を検査する。"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
MAX_DOCS_MD = 3
FEATURE_MAP = "docs/FEATURE_MAP.md"
HOME_PREFIX = "/" + "Users" + "/"
BAD_RE = re.compile(
    r"^docs/(?:superpowers|plans|execution-notes|drafts|proposals|reports)/"
    r"|(?:^|[/._-])(?:meetings?|minutes|mtg|議事録|transcript|conversation-history)(?:[._/-]|$)", re.I
)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$", re.M | re.S)
LINK = re.compile(r"(?:\]\(|^ {0,3}\[[^\]\n]+\]:)[ \t]*(?:<([^>\n]+)>|([^\s)]+))", re.M)


def local_links(root: Path, name: str, prose: str, errors: list[str]) -> set[str]:
    links = set()
    for angle, plain in LINK.findall(re.sub(r"(`+)[^\n]+?\1", "", prose)):
        dest = angle or plain
        if dest.startswith(("#", "https://", "http://", "mailto:")):
            continue
        url = urlsplit(dest)
        path = Path(unquote(url.path))
        target = (root / name).parent / path
        if (url.scheme or url.netloc or path.is_absolute() or not url.path
                or not target.resolve().is_relative_to(root) or not target.exists()):
            errors.append(f"{name}: invalid local link {dest}")
        else:
            links.add(target.resolve().relative_to(root).as_posix())
    return links


def skill_files(folder: Path) -> dict[Path, bytes] | None:
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError(f"unexpected skill symlink: {folder.parent.name}/skills")
    if not folder.exists():
        return None
    if not folder.is_dir():
        raise ValueError("skills must be a directory")
    files = {}
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"unexpected skill symlink: {path.relative_to(folder)}")
        if path.is_file():
            files[path.relative_to(folder)] = path.read_bytes()
    return files


def check(root: Path) -> list[str]:
    errors = []
    agents, claude = root / "AGENTS.md", root / "CLAUDE.md"
    if claude.is_file() and claude.stat().st_size > 450:
        errors.append("CLAUDE.md exceeds 450B pointer budget")
    if agents.is_file() and agents.stat().st_size > 2400:
        errors.append("AGENTS.md exceeds 2400B")
    docs = [p for p in (root / "docs").rglob("*") if p.is_file() and p.suffix.lower() == ".md"]
    if len(docs) > MAX_DOCS_MD:
        errors.append(f"docs/**/*.md: {len(docs)} exceeds {MAX_DOCS_MD}")
    for md in sorted(docs):
        rel = md.relative_to(root).as_posix()
        if BAD_RE.search(rel):
            errors.append(f"disallowed throwaway/meeting markdown: {rel}")

    for name in ("AGENTS.md", FEATURE_MAP, "SECURITY.md"):
        file = root / name
        if not file.is_file() or file.is_symlink():
            errors.append(f"missing regular file: {name}")
            continue
        text = file.read_text(encoding="utf-8")
        if HOME_PREFIX in text:
            errors.append(f"{name}: local home path")
        prose = FENCE.sub("", text)
        links = local_links(root, name, prose, errors)
        if name == "AGENTS.md" and FEATURE_MAP not in links:
            errors.append(f"AGENTS.md must link to {FEATURE_MAP}")
        if name == FEATURE_MAP and not links:
            errors.append(f"{name} needs local links")
        if name == "SECURITY.md" and len(re.findall(r"^## \S", prose, re.M)) < 3:
            errors.append("SECURITY.md needs three sections")

    try:
        if skill_files(root / ".agents/skills") != skill_files(root / ".claude/skills"):
            errors.append("skill mirrors differ")
    except ValueError as error:
        errors.append(str(error))
    return errors


def self_check() -> None:
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        security = "## A\n## B\n## C\n[map](docs/FEATURE_MAP.md)"
        fixture = {
            "AGENTS.md": "[map](docs/FEATURE_MAP.md)",
            FEATURE_MAP: "[security](../SECURITY.md)",
            "SECURITY.md": security,
            ".agents/skills/example/SKILL.md": "same",
            ".claude/skills/example/SKILL.md": "same",
        }
        for name, content in fixture.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        if check(root):
            raise AssertionError("valid fixture rejected")
        cases = [
            ("AGENTS.md", "`[map](docs/FEATURE_MAP.md)`", "must link"),
            (FEATURE_MAP, "[ok](../SECURITY.md) [bad](missing.md)", "invalid local link"),
            (FEATURE_MAP, "[outside](../../)", "invalid local link"),
            ("SECURITY.md", "## A\n## B\n```\n## C\n```", "three sections"),
            ("SECURITY.md", security + HOME_PREFIX, "home path"),
            ("SECURITY.md", security + "\n[ref]: missing.md", "invalid local link"),
            (".claude/skills/example/SKILL.md", "different", "skill mirrors"),
        ]
        for name, content, expected in cases:
            path = root / name
            path.write_text(content, encoding="utf-8")
            if not any(expected in error for error in check(root)):
                raise AssertionError(f"{name}: missed {expected}")
            path.write_text(fixture[name], encoding="utf-8")
        (root / ".claude/skills").rename(root / ".claude/other")
        if check(root) != ["skill mirrors differ"]:
            raise AssertionError("missed absent skill mirror")
        nested = root / "docs/sub"
        nested.mkdir()
        for i in range(MAX_DOCS_MD):
            (nested / f"{i}.md").touch()
        if not any("exceeds" in error for error in check(root)):
            raise AssertionError("missed nested docs over budget")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-check", action="store_true", help="反例の検出も確認する")
    args = parser.parse_args()
    if args.self_check:
        self_check()
    errors = check(ROOT)
    for error in errors:
        print(f"FAIL: {error}", file=sys.stderr)
    if errors:
        return 1
    print(f"{ROOT.name}: agent docs hygiene OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
