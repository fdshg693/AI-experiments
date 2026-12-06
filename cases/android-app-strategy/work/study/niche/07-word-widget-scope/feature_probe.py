# /// script
# requires-python = ">=3.11"
# dependencies = ["google-play-scraper"]
# ///
"""scan の結果（scan.json）の各アプリの説明文から、単語アプリの機能の有無を語で判定する。

  uv run feature_probe.py scan.json [out.json]

説明文に語があるかだけを見る。機能が本当に動くか・無料の範囲かは分からない。
"""

import json
import re
import sys
import time

from google_play_scraper import app

FEATURES = {
    "widget": r"ウィジェット|widget",
    "notify": r"通知",
    "lock": r"ロック画面|ロックスクリーン|画面をつけ|画面を開く(たび|ごと)",
    "own": r"自分で(作|登録|追加)|自作|オリジナル(の)?単語|単語を(追加|登録)|マイ単語",
    "import": r"CSV|csv|インポート|取り込|Excel|エクセル|スプレッドシート",
    "bundled": r"収録|\d[\d,]*\s*(語|単語)|TOEIC|英検|HSK|仏検",
    "srs": r"間隔反復|忘却曲線|エビングハウス|SRS|スペースド",
    "ad_word": r"広告",
}


def main(path, outpath="features.json"):
    scan = json.load(open(path, encoding="utf-8"))
    seen = {}
    for q, rows in scan.items():
        for r in rows:
            seen.setdefault(r["id"], {**r, "queries": []})["queries"].append(q)
    out = []
    for aid, r in seen.items():
        try:
            d = app(aid, lang="ja", country="jp")
        except Exception:
            continue
        text = (d.get("description") or "") + "\n" + (d.get("summary") or "")
        f = {k: bool(re.search(p, text, re.I)) for k, p in FEATURES.items()}
        out.append(
            dict(
                id=aid,
                title=r["title"],
                installs=r["installs"],
                score=round(r["score"], 1),
                ratings=r["ratings"],
                updated=r["updated"],
                ads=d.get("containsAds"),
                iap=d.get("offersIAP"),
                price=d.get("price"),
                genre=d.get("genre"),
                dev=d.get("developer"),
                queries=r["queries"],
                **f,
            )
        )
        time.sleep(0.3)
    out.sort(key=lambda x: -x["installs"])
    json.dump(out, open(outpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    keys = list(FEATURES)
    print("installs\t★\tads\tiap\t" + "\t".join(keys) + "\ttitle\tid")
    for x in out:
        print(
            f"{x['installs']:,}\t{x['score']}\t{int(bool(x['ads']))}\t{int(bool(x['iap']))}\t"
            + "\t".join(str(int(x[k])) for k in keys)
            + f"\t{x['title'][:30]}\t{x['id']}"
        )


if __name__ == "__main__":
    main(*sys.argv[1:])
