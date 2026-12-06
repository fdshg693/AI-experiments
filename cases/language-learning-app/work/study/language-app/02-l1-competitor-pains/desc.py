# /// script
# requires-python = ">=3.11"
# dependencies = ["google-play-scraper"]
# ///
"""アプリの説明文から、話題・AI・クイズ・言語に関わる行だけを抜き出す。 uv run desc.py <appId>..."""

import re, sys
from google_play_scraper import app

KEY = re.compile(
    r"topic|interest|any |own|generat|AI|quiz|level|story|stories|French|Chinese|話題|ジャンル|興味|生成|クイズ|レベル",
    re.I,
)
for aid in sys.argv[1:]:
    d = app(aid, lang="en", country="us")
    print(
        f"\n## {aid} {d['title']} {d.get('installs')} ★{(d.get('score') or 0):.1f} 課金 {d.get('inAppProductPrice')}"
    )
    lines = [l.strip() for l in d["description"].splitlines() if l.strip() and KEY.search(l)]
    for l in lines[:14]:
        print("-", l[:200])
