# 読み上げ台本

[雛形](templates/script.md)を `scripts/` にコピーし、話者と発話を記入します。`scripts/` 以下の記入例を使って、リポジトリルートで検証と抽出を試せます。次のコマンドのパスは、実際の台本に合わせてください。CLI の実行には Python 3.11 以上と uv が必要です。

```sh
uv run tools/script.py validate scripts
uv run tools/script.py extract "scripts/台本のファイル名.md"
```

コレクションを運用する場合は、設定 YAML の `collections` にコレクションIDをキーとして登録します。台本に `collection_id` を書き、`scripts/<collection-id>/` 以下へ保存します。

```sh
uv run tools/script.py validate scripts --config collections.yaml --root scripts
```

## 就寝前の個人用ポッドキャスト

このフォルダをコピーし、コピー先のルートから実行します。シリーズの設定は [podcast.yaml](podcast.yaml)、作成手順は [AGENTS.md](AGENTS.md) にあります。

- [Where the Container Abstraction Leaks](scripts/linux-internals/2026/2026-11-24-container-internals-edge-cases.md) — Docker の内部をカーネルの部品とエッジケースまでたどる、英語の先生と生徒の対話。

```sh
uv run tools/script.py validate scripts --config podcast.yaml --root scripts
uv run tools/script.py extract scripts/linux-internals/2026/2026-11-24-container-internals-edge-cases.md
```

### シリーズを追加する

`collections` に新しいIDをキーとして登録します。`name` は表示名、`scope` は扱う題材と観点です。ID は小文字の英数字をハイフンで区切った形を使い、表示名を変えるときも維持します。以下の追加設定は `collections` の直下に置きます。

```yaml
walking-notes:
  name: 散歩の記憶
  scope: 夕方の散歩で出会う街角や音を一つずつたどる
```

| 項目                             | 使い方                                                                                                  |
| -------------------------------- | ------------------------------------------------------------------------------------------------------- |
| `default_collection`             | シリーズ指定が省略されたときに使う登録済みID。省略時は、登録が1件ならそのシリーズ、複数なら利用者に確認 |
| `target_minutes`                 | 目標の分数。全体の初期値は10                                                                            |
| `format`                         | `monologue` は独り語り、`dialogue` は掛け合い                                                           |
| `tone`                           | 文体・話し方の指示                                                                                      |
| `defaults.characters_per_minute` | 空白を除いた発話の文字数を分数に換算する速度。初期値は300                                               |

尺・形式・文体は、依頼の指定、シリーズ内の設定、`defaults` の順に使います。たとえばエージェントに「散歩の記憶で、日暮れの小さな橋を題材に、6分くらいの穏やかな独り語りを書いて」と依頼できます。初回の保存時に `scripts/walking-notes/YYYY/` を作り、台本に `collection_id: walking-notes` を記入します。シリーズ内の題材や全シリーズのタグは、例えば `rg -n '^(topic|tags):' scripts` で探せます。

### 発話を azspeech に渡す

以下は二人の台本を選び、抽出した話者IDを合成音声へ割り当てる例です。変換には Python の標準ライブラリを使います。JSON は対話台本パーサーが受け取れる YAML の部分集合です。作成したファイルは一時ディレクトリに置きます。

```sh
episode=scripts/linux-internals/2026/2026-11-24-container-internals-edge-cases.md
workdir="$(mktemp -d)"

uv run tools/script.py extract "$episode" > "$workdir/episode.json" &&
python3 - "$workdir/episode.json" "$workdir/dialogue.yaml" <<'PY'
import json
import sys
from pathlib import Path

episode = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
voices = {"teacher": "en-US-AndrewMultilingualNeural", "student": "en-US-AvaMultilingualNeural"}
dialogue = {
    "cast": {speaker["id"]: voices[speaker["id"]] for speaker in episode["speakers"]},
    "lines": [
        {"speaker": line["speaker"], "text": line["text"]}
        for line in episode["utterances"]
    ],
}
Path(sys.argv[2]).write_text(
    json.dumps(dialogue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
PY
```

`azspeech` を利用できる環境では、`azspeech dialogue "$workdir/dialogue.yaml" --dry-run` で読み込みと概算を確認できます。設定済みの環境では声の一覧を取得します。音声化する場合は、Azure Speech の設定を用意して `azspeech dialogue "$workdir/dialogue.yaml" -o "$workdir/episode.mp3"` を実行します。読み上げる正本は各話の Markdown です。
