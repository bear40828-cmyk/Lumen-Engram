"""Work Mode fallback. Read local Lumen clues without changing native hook state."""
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import echo
from router import route
from salience import register
from store.store import search


def lookup(text, db=ROOT / "engram.db"):
    decision = route(text)
    if not decision.should_recall or not decision.queries:
        return "skip", []
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)) as con:
        con.row_factory = sqlite3.Row
        register(con)
        pool = {}
        for term in dict.fromkeys(decision.queries[:6]):
            for row in search(con, term, subject=decision.who, limit=6):
                item = pool.setdefault(row["ext_id"], row)
                item["matches"] = item.get("matches", 0) + 1
        hits = sorted(pool.values(), key=lambda h: (h["matches"], h["score"]), reverse=True)
        echo.annotate(con, hits)
        echo.annotate_origin(con, hits)
        echo.demote_say(hits)
        clues = [dict(id=h["ext_id"], subject=h["subject"], status=h["status"],
                      source=echo.tag(h), text=h["content"][:200]) for h in hits[:3]]
        return ("hit" if clues else "miss"), clues


if __name__ == "__main__":
    try:
        status, clues = lookup(sys.stdin.readline(701).strip()[:700])
    except (sqlite3.Error, OSError) as exc:
        status, clues = type(exc).__name__, []
    print(json.dumps(dict(status=status, clues=clues), ensure_ascii=False))
    try:
        folder = ROOT / ".lumen-hooks"
        folder.mkdir(exist_ok=True)
        with (folder / "work-recall.log").open("a", encoding="utf-8") as out:
            print(datetime.now().astimezone().isoformat(timespec="seconds"), status, len(clues), file=out)
    except OSError:
        pass
