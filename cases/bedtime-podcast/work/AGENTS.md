# 読み上げ台本の作成手順

1. 題材と話者を決め、[雛形](templates/script.md)を `scripts/` に新しい名前でコピーする。台本は1本につき1ファイルとし、既存のファイルを上書きしない。
2. Frontmatter のタイトル、言語、話者一覧を埋める。各発話は `## Script` 内の `### <話者ID>` の下に平文で書く。話者IDは frontmatter に登録したものを使い、同じ人の発話でも区切りたい箇所には新しい見出しを置く。
3. 出典や執筆メモは別の H2 見出しの下に置く。`scripts/` 以下の記入例を参照できる。
4. コレクション設定がある場合は、登録済みIDを `collection_id` に書き、`scripts/<collection-id>/` 以下へ保存する。
5. 保存先を `uv run tools/script.py validate <台本ファイル>` で検証する。コレクションを使う場合は `--config <設定YAML> --root scripts` も指定する。音声化工程へ渡すときは `uv run tools/script.py extract <台本ファイル>` で発話を取り出す。

## 就寝前のポッドキャストを作る

1. [podcast.yaml](podcast.yaml) を読む。シリーズは利用者の指定、`default_collection`、唯一の登録シリーズの順に選ぶ。指定されたシリーズが見つからない場合や、複数あり既定がない場合は保存先を決める前に確認する。新シリーズは `collections` に未使用の ID、表示名、題材の範囲を登録し、初回保存時にフォルダを作る。表示名を変えても ID は維持する。
2. `scripts/<series-id>/` 以下を検索して既出の題材を確認する。テーマの指定がなければ、シリーズの題材の範囲から未収録の観点を選ぶ。再訪する題材は新しい観点を `topic` と台本冒頭で伝える。尺と話し方は利用者の指定、シリーズ別の設定、全体の `defaults` の順で決める。
3. 画面を見ずに聴けるよう、身近な場面から一つずつ話をつなぐ。略語や用語は初出で短く説明し、最後に短く振り返る。通常の目安は5〜20分。事実を確認した出典は `## 出典・メモ` に、何を確認したかと一緒に残す。
4. `scripts/<series-id>/YYYY/YYYY-MM-DD-<slug>.md` に保存する。保存前に新しいパスであることを確かめ、同名なら別のスラッグを使う。雛形の frontmatter にシリーズIDの `collection_id`、今回の題材の `topic`、必要に応じて検索用の `tags` を追加する。保存日と年ディレクトリを合わせる。
5. `uv run tools/script.py validate scripts --config podcast.yaml --root scripts` で検証し、新しい台本を抽出する。抽出した全発話の `text` から空白を除いた文字数を数え、`defaults.characters_per_minute` で割る。目標、文字数、速度、見積もりを `## 出典・メモ` に記録する。声速や間の影響は音声化後に確認する。
