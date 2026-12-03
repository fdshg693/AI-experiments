# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Markdown の読み上げ台本を検証し、発話を JSON に抽出する。"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path

import yaml
from yaml.constructor import ConstructorError

ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*)|$)")
FENCE = re.compile(r" {0,3}(`{3,}(?!`)[^`]*|~{3,}[^\n]*)")
FENCE_MARKER = re.compile(r"`+|~+")


class ScriptError(ValueError):
    """台本または所属設定が書式に合っていない。"""


class UniqueKeyLoader(yaml.SafeLoader):
    """YAML の同じキーに対する上書きを検証エラーにする。"""

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            seen = set()
            for key_node, _ in node.value:
                key = self.construct_object(key_node, deep=deep)
                if key in seen:
                    raise ConstructorError(
                        None, None, f"YAML キー {key!r} が重複しています", key_node.start_mark
                    )
                seen.add(key)
        return mapping


def load_mapping(text: str, where: str, line: int = 1) -> dict:
    try:
        data = yaml.load(text, Loader=UniqueKeyLoader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = line + mark.line if mark is not None else line
        problem = getattr(exc, "problem", None) or "YAML を読み込めません"
        raise ScriptError(f"{where}:{location}: {problem}") from exc
    except (ValueError, OverflowError, RecursionError) as exc:
        raise ScriptError(f"{where}:{line}: YAML を読み込めません（{exc}）") from exc
    if not isinstance(data, dict) or any(not isinstance(key, str) for key in data):
        raise ScriptError(f"{where}:{line}: 文字列キーのマッピングを書いてください")
    return data


def text_field(data: dict, key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ScriptError(f"{where}.{key}: 空でない文字列を書いてください")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ScriptError(f"{where}.{key}: UTF-8 で表せる文字を書いてください") from exc
    return value.strip()


def checked_id(value: object, where: str) -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ScriptError(f"{where}: ID は小文字英数字をハイフンで区切って指定してください")
    return value


def parse_metadata(data: dict, path: Path) -> dict:
    where = f"{path}:frontmatter"
    version = data.get("version")
    if type(version) is not int or version != 1:
        raise ScriptError(f"{where}.version: 対応するバージョンは整数の 1 です")
    metadata = {
        "version": version,
        "title": text_field(data, "title", where),
        "language": text_field(data, "language", where),
    }
    if "collection_id" in data:
        metadata["collection_id"] = checked_id(data["collection_id"], f"{where}.collection_id")
    raw_speakers = data.get("speakers")
    if not isinstance(raw_speakers, list) or not raw_speakers:
        raise ScriptError(f"{where}.speakers: 話者を1人以上リストで指定してください")

    speakers = []
    ids = set()
    for number, item in enumerate(raw_speakers, 1):
        location = f"{where}.speakers[{number}]"
        if not isinstance(item, dict):
            raise ScriptError(f"{location}: id と name を持つマッピングを書いてください")
        speaker_id = checked_id(item.get("id"), f"{location}.id")
        if speaker_id in ids:
            raise ScriptError(f"{location}.id: 話者ID {speaker_id!r} が重複しています")
        ids.add(speaker_id)
        speaker = {"id": speaker_id, "name": text_field(item, "name", location)}
        if "role" in item:
            speaker["role"] = text_field(item, "role", location)
        speakers.append(speaker)
    metadata["speakers"] = speakers
    return metadata


def finish_utterance(path: Path, utterance: tuple[str, int, list[str]], output: list[dict]) -> None:
    speaker, line, body = utterance
    text = "\n".join(body).strip()
    if not text:
        raise ScriptError(f"{path}:{line}: 話者 {speaker!r} の発話が空です")
    output.append({"speaker": speaker, "text": text})


def parse_utterances(
    path: Path, body: list[str], first_line: int, speakers: set[str]
) -> list[dict]:
    output = []
    script_line = None
    inside = False
    fence = None
    utterance = None

    for number, line in enumerate(body, first_line):
        location = f"{path}:{number}"
        if fence is not None:
            if re.fullmatch(rf" {{0,3}}{fence[0]}{{{len(fence)},}}[ \t]*", line):
                fence = None
            continue
        if opening := FENCE.fullmatch(line):
            if inside:
                raise ScriptError(f"{location}: Script 区間にコードフェンスがあります")
            fence = FENCE_MARKER.match(opening[1])[0]
            continue

        heading = HEADING.fullmatch(line)
        if heading and heading[1] == "##":
            if utterance is not None:
                finish_utterance(path, utterance, output)
                utterance = None
            inside = heading_text(heading[2]) == "Script"
            if inside:
                if script_line is not None:
                    raise ScriptError(
                        f"{location}: ## Script が重複しています（初出: {script_line}行目）"
                    )
                script_line = number
            continue
        if not inside:
            continue
        if heading:
            if heading[1] != "###":
                raise ScriptError(
                    f"{location}: Script 区間の見出しは ### <話者ID> で書いてください"
                )
            if utterance is not None:
                finish_utterance(path, utterance, output)
            speaker = heading_text(heading[2])
            if speaker not in speakers:
                raise ScriptError(
                    f"{location}: 話者 {speaker!r} が frontmatter.speakers にありません"
                )
            utterance = (speaker, number, [])
        elif utterance is not None:
            utterance[2].append(line)
        elif line.strip():
            raise ScriptError(f"{location}: 発話の前に ### <話者ID> が必要です")

    if utterance is not None:
        finish_utterance(path, utterance, output)
    if script_line is None:
        raise ScriptError(f"{path}:本文: ## Script がありません")
    if not output:
        raise ScriptError(f"{path}:{script_line}: ## Script に発話がありません")
    return output


def heading_text(content: str | None) -> str:
    return re.sub(r"(?:^|[ \t]+)#+[ \t]*$", "", content or "").strip()


def read_script(path: Path) -> dict:
    if not path.is_file():
        raise ScriptError(f"{path}: 台本ファイルを指定してください")
    lines = path.read_text(encoding="utf-8").split("\n")
    if lines[0] != "---":
        raise ScriptError(f"{path}:1: YAML frontmatter を --- で始めてください")
    try:
        end = lines.index("---", 1)
    except ValueError as exc:
        raise ScriptError(f"{path}:1: YAML frontmatter を閉じる --- がありません") from exc
    metadata = parse_metadata(load_mapping("\n".join(lines[1:end]), str(path), line=2), path)
    speakers = {speaker["id"] for speaker in metadata["speakers"]}
    metadata["utterances"] = parse_utterances(path, lines[end + 1 :], end + 2, speakers)
    return metadata


def load_collections(path: Path) -> set[str]:
    if not path.is_file():
        raise ScriptError(f"{path}: コレクション設定ファイルを指定してください")
    data = load_mapping(path.read_text(encoding="utf-8"), str(path))
    collections = data.get("collections")
    if not isinstance(collections, dict) or not collections:
        raise ScriptError(f"{path}:collections: ID をキーにしたマッピングを1件以上書いてください")
    ids = {checked_id(key, f"{path}:collections[{key!r}]") for key in collections}
    if "default_collection" in data:
        default = checked_id(data["default_collection"], f"{path}:default_collection")
        if default not in ids:
            raise ScriptError(f"{path}:default_collection: {default!r} は collections にありません")
    return ids


def check_membership(path: Path, script: dict, root: Path, collections: set[str]) -> None:
    where = f"{path}:frontmatter.collection_id"
    collection_id = script.get("collection_id")
    if collection_id is None:
        raise ScriptError(f"{where}: 所属IDが必要です")
    if collection_id not in collections:
        raise ScriptError(f"{where}: {collection_id!r} は collections にありません")
    relative = path.resolve().relative_to(root)
    if len(relative.parts) < 2 or relative.parts[0] != collection_id:
        raise ScriptError(f"{where}: {root / collection_id} の下に配置してください")


def raise_walk_error(error: OSError) -> None:
    raise error


def script_files(target: Path) -> Iterator[Path]:
    if not target.is_dir() or target.is_symlink():
        yield target
        return
    for directory, subdirs, files in os.walk(target, onerror=raise_walk_error):
        subdirs[:] = sorted(name for name in subdirs if not (Path(directory) / name).is_symlink())
        for name in sorted(files):
            path = Path(directory) / name
            if path.suffix.lower() == ".md" and not path.is_symlink():
                yield path


def validate(target: Path, root: Path | None, config: Path | None) -> int:
    collections = None
    if config is not None:
        root = root.resolve()
        if not root.is_dir():
            raise ScriptError(f"{root}: 台本ルートのディレクトリがありません")
        if not target.resolve().is_relative_to(root):
            raise ScriptError(f"{target}: 検証対象は台本ルート {root} の配下に置いてください")
        collections = load_collections(config)

    failed = False
    count = 0
    for path in script_files(target):
        count += 1
        try:
            script = read_script(path)
            if collections is not None:
                check_membership(path, script, root, collections)
        except (OSError, UnicodeError, ScriptError) as exc:
            print(f"{path}: {exc}" if isinstance(exc, UnicodeError) else exc, file=sys.stderr)
            failed = True
    if not failed:
        print(f"{count} 件の台本を検証しました", file=sys.stderr)
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    validation = commands.add_parser("validate", help="台本ファイルまたはディレクトリを検証する")
    validation.add_argument("target", type=Path)
    validation.add_argument("--config", type=Path, help="コレクション設定 YAML")
    validation.add_argument("--root", type=Path, help="コレクション別ディレクトリを置く台本ルート")
    extraction = commands.add_parser("extract", help="台本ファイル1件から発話を JSON に抽出する")
    extraction.add_argument("file", type=Path)
    args = parser.parse_args()

    if args.command == "validate":
        if (args.config is None) != (args.root is None):
            validation.error("--config と --root は一緒に指定してください")
        path = args.config or args.target
    else:
        path = args.file
    try:
        if args.command == "validate":
            return validate(args.target, args.root, args.config)
        output = json.dumps(read_script(path), ensure_ascii=False, indent=2) + "\n"
        sys.stdout.buffer.write(output.encode("utf-8"))
    except UnicodeError as exc:
        print(f"{path}: {exc}", file=sys.stderr)
        return 1
    except (OSError, ScriptError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
