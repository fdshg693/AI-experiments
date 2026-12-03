"""台本の検証・抽出を再利用し、複数のエピソードを MP3 にする。"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic


WORK = Path(__file__).resolve().parents[1]
SCRIPTS = WORK / "scripts"
AUDIO = WORK.parent / "private" / "audio"
SCRIPT = ["uv", "run", str(WORK / "tools" / "script.py")]
VOICES = {
    "narrator": {"voice": "ja-JP-ShioriNeural", "rate": "-12%"},
    "host": {"voice": "ja-JP-ShioriNeural", "rate": "-10%"},
    "guest": {"voice": "ja-JP-DaichiNeural", "rate": "-10%"},
    "teacher": {"voice": "en-US-AndrewMultilingualNeural", "rate": "-5%"},
    "student": {"voice": "en-US-AvaMultilingualNeural", "rate": "-5%"},
}


def render(source: Path, output: Path, dry_run: bool) -> None:
    subprocess.run(
        [*SCRIPT, "validate", str(source), "--config", "podcast.yaml", "--root", "scripts"],
        cwd=WORK,
        check=True,
    )
    episode = json.loads(subprocess.check_output([*SCRIPT, "extract", str(source)], cwd=WORK))
    lines = episode["utterances"]
    cast = {line["speaker"]: VOICES[line["speaker"]] for line in lines}
    characters = sum(len("".join(line["text"].split())) for line in lines)
    print(f"{episode['title']} / {characters}字", flush=True)

    # 長い独り語りも、対話と同じ経路で発話の境界から分割できる。
    if len(cast) == 1 and characters <= 1500:
        voice = next(iter(cast.values()))
        arguments = ["azspeech", "say", "--voice", voice["voice"], f"--rate={voice['rate']}"]
        body = "\n\n".join(line["text"] for line in lines)
        preview = "--print-ssml"
    else:
        arguments = ["azspeech", "dialogue", "-"]
        body = json.dumps(
            {
                "cast": cast,
                "defaults": {"pause": "850ms" if len(cast) == 1 else "400ms"},
                "lines": [{"speaker": line["speaker"], "text": line["text"]} for line in lines],
            },
            ensure_ascii=False,
        )
        preview = "--dry-run"

    if dry_run:
        subprocess.run([*arguments, preview], input=body, encoding="utf-8", cwd=WORK, check=True)
        return

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as directory:
        temporary = Path(directory) / output.name
        subprocess.run(
            [*arguments, "-o", str(temporary)],
            input=body,
            encoding="utf-8",
            cwd=WORK,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        if temporary.stat().st_size == 0:
            raise ValueError("合成したファイルが空です")
        try:
            output.hardlink_to(temporary)
        except FileExistsError:
            print(f"既存の音声を保持: {output}", flush=True)
            return
    print(output, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episodes", nargs="+", type=Path, help="scripts/ 以下の台本ファイル")
    parser.add_argument("--dry-run", action="store_true", help="合成せずに SSML と概算を表示")
    args = parser.parse_args()
    if shutil.which("azspeech") is None:
        parser.error("azspeech が PATH に見つかりません")

    batch_start = monotonic()
    failed = False
    for source in args.episodes:
        started = monotonic()
        try:
            source = source.resolve()
            if source.suffix.lower() != ".md" or not source.is_file():
                raise ValueError("台本には Markdown ファイルを指定してください")
            output = AUDIO / source.relative_to(SCRIPTS).with_suffix(".mp3")
            if output.exists() and not args.dry_run:
                print(f"作成済み: {output}", flush=True)
                continue
            render(source, output, args.dry_run)
            print(f"{source.stem}: {monotonic() - started:.2f}秒", flush=True)
        except KeyError as exc:
            print(f"{source}: 話者 {exc} の音声割り当てを確認してください", file=sys.stderr)
            failed = True
        except (ValueError, OSError, subprocess.CalledProcessError) as exc:
            print(f"{source}: {exc}", file=sys.stderr)
            failed = True
    print(f"合計: {monotonic() - batch_start:.2f}秒", flush=True)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
