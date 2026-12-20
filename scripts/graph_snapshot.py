"""Offline snapshot/export/restore. Output is always a NEW directory."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

NAME = "ops-v2.sqlite3"


def snapshot(source: Path, output: Path, export=False):
    database = source.resolve(strict=True)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as src:
        if src.execute("PRAGMA user_version").fetchone() != (2,) or src.execute(
            "PRAGMA integrity_check"
        ).fetchone() != ("ok",):
            raise ValueError("不是有效的运维图谱 v2 快照")
        output.mkdir(exist_ok=False, parents=True)
        with closing(sqlite3.connect(output / NAME)) as dest:
            src.backup(dest)
            if dest.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise RuntimeError("恢复后完整性校验失败")
            if export:
                with (output / "facts.jsonl").open("x", encoding="utf8") as out:
                    for ref, facts in dest.execute("SELECT ref,facts FROM chunks ORDER BY uid"):
                        for fact in json.loads(facts):
                            print(json.dumps(dict(reference=json.loads(ref), fact=fact), ensure_ascii=False), file=out)
                nodes, edges = json.loads(dest.execute("SELECT payload FROM legacy").fetchone()[0])
                for filename, rows in [
                    ("nodes.jsonl", (dict(attrs, id=n) for n, attrs in nodes)),
                    ("edges.jsonl", (dict(attrs, source_id=a, target_id=b) for a, b, attrs in edges)),
                ]:
                    with (output / filename).open("x", encoding="utf8") as out:
                        for row in rows:
                            print(json.dumps(row, ensure_ascii=False), file=out)
            return dest.execute("SELECT count(*) FROM chunks").fetchone()[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "restore", "export"])
    parser.add_argument("source", type=Path, help="SQLite 文件或含该文件的快照目录")
    parser.add_argument("output", type=Path, help="全新目录")
    args = parser.parse_args()
    file = args.source / NAME if args.source.is_dir() else args.source
    count = snapshot(file, args.output, args.action == "export")
    print(f"已验证 {count} 个分块，输出到 {args.output}。原文件未覆盖。")
