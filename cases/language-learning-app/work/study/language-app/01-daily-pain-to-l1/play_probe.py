# /// script
# requires-python = ">=3.11"
# dependencies = ["google-play-scraper"]
# ///
"""Google Play（日本）の検索上位アプリの数値とレビューを取る。

  uv run play_probe.py scan queries.txt [out.json] [lang] [country]  # 検索語ごとに上位6件の★・評価数・インストール数・最終更新日
  uv run play_probe.py reviews <appId>... [lang=en country=us]  # 新しいレビュー150件の★分布と★2以下の本文（既定は ja/jp）

scan は out.json（既定 result.json）に全件を書く。更新日が取れないアプリは、評価0・インストール100未満の新しいアプリが多い。
"""

import collections
import datetime
import json
import statistics
import sys
import time

from google_play_scraper import Sort, app, reviews, search


def installs(s):
    return int((s or "0").replace(",", "").replace("+", "") or 0)


def scan(path, outpath="result.json", lang="ja", country="jp"):
    today = datetime.date.today()
    out = {}
    for q in [line.strip() for line in open(path, encoding="utf-8") if line.strip()]:
        rows = []
        for r in search(q, lang=lang, country=country, n_hits=6):
            try:
                d = app(r["appId"], lang=lang, country=country)
            except Exception:
                continue
            upd = datetime.date.fromtimestamp(d["updated"]) if d.get("updated") else None
            rows.append(
                dict(
                    id=d["appId"],
                    title=d["title"],
                    score=d.get("score") or 0,
                    ratings=d.get("ratings") or 0,
                    installs=installs(d.get("installs")),
                    updated=str(upd) if upd else None,
                    age_days=(today - upd).days if upd else None,
                    ads=d.get("containsAds"),
                )
            )
            time.sleep(0.3)
        out[q] = rows
        big = [x for x in rows if x["installs"] >= 100_000]
        weak = sum(1 for x in big if x["score"] < 4.0 or (x["age_days"] or 0) > 365)
        rated = [x["score"] for x in rows if x["ratings"] >= 20]
        print(
            f"{q}\t最大 {max([x['installs'] for x in rows] or [0]):,}"
            f"\t10万+ {len(big)}(弱 {weak})"
            f"\t1年超 {sum(1 for x in rows if (x['age_days'] or 0) > 365)}"
            f"\t日付なし {sum(1 for x in rows if x['updated'] is None)}"
            f"\t★中央 {statistics.median(rated) if rated else 0:.1f}"
        )
    json.dump(out, open(outpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def show_reviews(args):
    opts = dict(a.split("=", 1) for a in args if "=" in a)
    lang, country = opts.get("lang", "ja"), opts.get("country", "jp")
    for aid in [a for a in args if "=" not in a]:
        rs, _ = reviews(aid, lang=lang, country=country, sort=Sort.NEWEST, count=150)
        if not rs:
            print(f"\n## {aid} 0件（{lang}/{country}）")
            continue
        dist = dict(sorted(collections.Counter(r["score"] for r in rs).items()))
        print(
            f"\n## {aid} {len(rs)}件 ★分布 {dist} 期間 {rs[-1]['at'].date()}〜{rs[0]['at'].date()}"
        )
        for r in [r for r in rs if r["score"] <= 2][:25]:
            print("-", r["at"].date(), r["score"], r["content"].replace("\n", " ")[:140])


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    scan(*args) if cmd == "scan" else show_reviews(args)
