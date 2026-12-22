"""Turn recorded voice lines into the game's voice files (.fuz = lip sync + audio).

Uses the tools that came with the Creation Kit, in <game>\\Tools\\LipGen\\LipGenerator:
  ffmpeg        makes the recording mono, 44.1 kHz, 16-bit (what LipGenerator needs)
  LipGenerator  makes the .lip (mouth movement) from the audio and the spoken text
  xWMAEncode    makes the compressed game audio (.xwm)
The .fuz is then written here: "FUZE", version 1, the .lip's size, the .lip, the .xwm.
(Checked byte for byte against a vanilla voice file and the CK's fuz_extractor.)

Every tool runs in a new scratch folder, never in the mod or the recordings folder:
LipGenerator leaves a temporary file in the folder it runs in.
"""
import csv
import os
import re
import shutil
import struct
import subprocess
import tempfile

from . import plugin as plugin_file
from dataclasses import dataclass

LIPGEN = os.path.join("Tools", "LipGen", "LipGenerator")
TOOLS = {"ffmpeg": "ffmpeg.exe", "lipgen": "LipGenerator.exe", "xwma": "xWMAEncode.exe"}
BITRATES = (20000, 32000, 48000, 64000, 96000, 160000, 192000)
_SAFE = re.compile(r"^[A-Za-z0-9_\-. ]+$")


@dataclass
class Line:
    voicetype: str
    file: str       # the file name the Creation Kit gives the line, without extension
    text: str       # what is said (LipGenerator shapes the mouth from it)


def fuz_pack(lip: bytes, xwm: bytes) -> bytes:
    return b"FUZE" + struct.pack("<II", 1, len(lip)) + lip + xwm


def fuz_unpack(data: bytes):
    if len(data) < 12 or data[:4] != b"FUZE":
        raise ValueError("not a .fuz voice file")
    (size,) = struct.unpack_from("<I", data, 8)
    return data[12:12 + size], data[12 + size:]


def read_lines(path: str, wordless: list = None) -> list:
    """lines.csv with the columns voicetype, file, text (Excel's CSV works too). A row with no text is a line
    without words (MPM_MQ_UlpiusGo, C6): it needs no voice file, so it is left out, and its file name goes into
    `wordless` when that is given."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = {"voicetype", "file", "text"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"lines.csv needs the columns voicetype, file, text (missing: {', '.join(sorted(missing))})")
        lines, seen = [], set()
        for n, row in enumerate(reader, start=2):
            line = Line(row["voicetype"].strip(), row["file"].strip(), (row["text"] or "").strip())
            for field_name in ("voicetype", "file"):
                value = getattr(line, field_name)
                if not value or not _SAFE.match(value) or ".." in value:
                    raise ValueError(f"lines.csv row {n}: '{value}' is not a plain {field_name} name")
            if not line.text:
                if wordless is not None:
                    wordless.append(line.file)
                continue
            key = (line.voicetype.lower(), line.file.lower())
            if key in seen:
                raise ValueError(f"lines.csv row {n}: {line.voicetype}/{line.file} is listed twice")
            seen.add(key)
            lines.append(line)
    return lines


def tool_paths(game_dir: str) -> dict:
    folder = os.path.join(game_dir, LIPGEN)
    paths = {key: os.path.join(folder, exe) for key, exe in TOOLS.items()}
    missing = [p for p in paths.values() if not os.path.isfile(p)]
    if missing:
        raise FileNotFoundError("the Creation Kit's LipGen tools are missing: " + ", ".join(missing))
    return paths


def _run(cmd: list, cwd: str, what: str) -> None:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()[-1:] or ["no message"]
        raise RuntimeError(f"{what} failed: {detail[0]}")


def still_to_make(lines: list, recordings: str, out_mod: str, plugin: str) -> list:
    """The lines with no .fuz yet, or with one made from another recording (a stand-in spoken again, or a real
    recording in its place). make() gives a .fuz its recording's date, so another date, newer or older, is another
    recording. (Two seconds of play: some drives keep dates no finer.)"""
    left = []
    for line in lines:
        fuz = os.path.join(out_mod, "Sound", "Voice", plugin, line.voicetype, line.file + ".fuz")
        wav = os.path.join(recordings, line.voicetype, line.file + ".wav")
        if not os.path.isfile(fuz) or os.path.isfile(wav) and abs(os.path.getmtime(wav) - os.path.getmtime(fuz)) > 2:
            left.append(line)
    return left


def make(lines: list, recordings: str, out_mod: str, plugin: str, game_dir: str,
         force: bool = False, bitrate: int = 48000, language: str = "USEnglish",
         keep_wav_lip: bool = False, backup_dir: str = "") -> list:
    """Make <out_mod>/Sound/Voice/<plugin>/<voicetype>/<file>.fuz for every line, each with its recording's date.
    A .fuz it replaces is copied to backup_dir first, when that is given. Returns the .fuz paths."""
    if not plugin.lower().endswith(plugin_file.ENDINGS):
        raise ValueError(f"'{plugin}' is not a plugin file name (.esp, .esm or .esl)")
    if bitrate not in BITRATES:
        raise ValueError(f"bitrate must be one of {', '.join(map(str, BITRATES))}")
    tools = tool_paths(game_dir)
    plan = []
    for line in lines:
        wav = os.path.join(recordings, line.voicetype, line.file + ".wav")
        if not os.path.isfile(wav):
            raise FileNotFoundError(f"no recording for {line.voicetype}/{line.file}: {wav}")
        folder = os.path.join(out_mod, "Sound", "Voice", plugin, line.voicetype)
        plan.append((line, wav, folder, os.path.join(folder, line.file + ".fuz")))
    endings = (".fuz", ".wav", ".lip") if keep_wav_lip else (".fuz",)
    taken = [os.path.join(folder, line.file + e) for line, _, folder, _ in plan for e in endings
             if os.path.exists(os.path.join(folder, line.file + e))]
    if taken and not force:
        raise FileExistsError(f"{len(taken)} file(s) already there (use --force to replace), e.g. {taken[0]}")
    made = []
    scratch = tempfile.mkdtemp(prefix="mpm-voice-")
    try:
        for line, wav, folder, fuz in plan:
            work_wav = os.path.join(scratch, line.file + ".wav")
            work_lip = os.path.join(scratch, line.file + ".lip")
            work_xwm = os.path.join(scratch, line.file + ".xwm")
            _run([tools["ffmpeg"], "-hide_banner", "-loglevel", "error", "-y", "-i", wav,
                  "-ac", "1", "-ar", "44100", "-sample_fmt", "s16", work_wav], scratch, f"ffmpeg ({line.file})")
            _run([tools["lipgen"], work_wav, line.text, f"-Language:{language}"], scratch, f"LipGenerator ({line.file})")
            if not os.path.isfile(work_lip):
                raise RuntimeError(f"LipGenerator made no .lip for {line.file}")
            _run([tools["xwma"], "-b", str(bitrate), work_wav, work_xwm], scratch, f"xWMAEncode ({line.file})")
            with open(work_lip, "rb") as f:
                lip = f.read()
            with open(work_xwm, "rb") as f:
                xwm = f.read()
            os.makedirs(folder, exist_ok=True)
            if backup_dir and os.path.isfile(fuz):
                keep = os.path.join(backup_dir, line.voicetype, line.file + ".fuz")
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                shutil.copy2(fuz, keep)
            with open(fuz, "wb") as f:
                f.write(fuz_pack(lip, xwm))
            date = os.path.getmtime(wav)
            os.utime(fuz, (date, date))
            if keep_wav_lip:
                shutil.copyfile(work_wav, os.path.join(folder, line.file + ".wav"))
                shutil.copyfile(work_lip, os.path.join(folder, line.file + ".lip"))
            made.append(fuz)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return made
