#!/usr/bin/env python3
"""tax-atlas を、使っているエージェントのスキル置き場へコピーする。

利用者が調べて記録した値は ~/.tax-atlas にあり、ここでは触らない。
"""
import argparse
import shutil
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "skills" / "tax-atlas"

# 名前: (ホームからの置き場, それを読むエージェント)
TARGETS = {
    "claude": (Path(".claude") / "skills", "Claude Code"),
    "agents": (Path(".agents") / "skills", "Codex / Grok"),
    "antigravity": (Path(".gemini") / "config" / "skills", "Antigravity"),
}


def is_tax_atlas(folder):
    skill = folder / "SKILL.md"
    if not skill.is_file():
        return False
    head = skill.read_text(encoding="utf-8", errors="replace").splitlines()[:10]
    return "name: tax-atlas" in head


def install(root, label, force, dry_run):
    """入れたら True。何もしなかったら False。"""
    dest = root / "tax-atlas"
    if dest.is_symlink():
        print(f"中止: {dest} はリンクです。中身を確かめて、自分で外してから実行してください。")
        return False
    if dest.exists():
        if not is_tax_atlas(dest):
            print(f"中止: {dest} には tax-atlas ではないものがあります。上書きしません。")
            return False
        if not force:
            print(f"入っています: {dest}（{label}）。新しい版に置き換えるには --force を付けます。")
            return False
    if dry_run:
        print(f"入れる予定: {dest}（{label}）")
        return True
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(SOURCE, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    print(f"入れました: {dest}（{label}）")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="tax-atlas をエージェントに入れる")
    parser.add_argument("--target", choices=[*TARGETS, "all"], default="all")
    parser.add_argument("--dest", type=Path, help="置き場を直接指定する（この下に tax-atlas を作る）")
    parser.add_argument("--force", action="store_true", help="入っている版を置き換える")
    parser.add_argument("--dry-run", action="store_true", help="何も書かずに、入れる場所を表示する")
    args = parser.parse_args(argv)

    if args.dest:
        plan = [(args.dest.expanduser(), "指定した場所")]
    else:
        names = list(TARGETS) if args.target == "all" else [args.target]
        plan = [(Path.home() / TARGETS[n][0], TARGETS[n][1]) for n in names]

    done = [install(root, label, args.force, args.dry_run) for root, label in plan]
    if any(done) and not args.dry_run:
        print("エージェントを開き直してから、「由利本荘市の法人の税を調べて」のように聞いてください。")
    return 0 if all(done) else 1


if __name__ == "__main__":
    sys.exit(main())
