---
template: spoken-script
source: references
installed_at: .
extended: [AGENTS.md, README.md]
samples:
  [scripts/linux-internals/2026/2026-11-24-container-internals-edge-cases.md]
lint: uv run tools/script.py validate scripts --config podcast.yaml --root scripts
---

# スターター · spoken-script-personal-podcast

就寝前に聴く個人用ポッドキャストに、[読み上げ台本テンプレート](https://github.com/fdshg693/AI-templates/tree/46f70df8a8b9e621036d88a3958b8df8d25c6a32/core/spoken-script)を導入した例です。[podcast.yaml](podcast.yaml) で、英語の技術解説シリーズ `linux-internals` を運用しています。

- [Where the Container Abstraction Leaks](scripts/linux-internals/2026/2026-11-24-container-internals-edge-cases.md) は、既定シリーズ `linux-internals` の英語の掛け合いです。出典と尺の見積もりは読み上げ区間の後に置いています。二人の話者と発話順を抽出し、[音声化への受け渡し](README.md#発話を-azspeech-に渡す)を試せます。

このフォルダをテンプレート集の外にコピーし、[README](README.md) の手順で台本を検証・抽出します。その後、エージェントへの依頼で運用を試せます。

- 「シリーズはおまかせで、Linux のファイルディスクリプタを掘り下げて」 → 既定シリーズの既出テーマを確認し、新しい題材を選ぶ。
- 「linux-internals で、コンテナのネットワークを今度は Kubernetes の観点から」 → 既存回を参照し、新しい観点を明記して別ファイルに保存する。
- README の手順で「散歩の記憶」を登録し、「日暮れの小さな橋の話を6分で」とシリーズも指定する → 初回の保存先を作り、所属を検証して発話を抽出する。
