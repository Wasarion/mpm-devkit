"""Stand-in voices: each dialogue line not recorded yet, spoken by Windows' own voice, so a quest can be
heard and tested in the game before anyone records it.

`mpm dialogue stand-in <mod>` puts them where the recordings go (<builds>/<mod>/voice/<voice type>/<file>.wav,
next to lines.csv), and `mpm voice` then makes the game's voice files from them as from any recording.
When the line is recorded, the recording replaces its stand-in.

    Windows' speech   System.Speech, run through PowerShell (it comes with Windows; nothing is installed and
                      nothing is played aloud). One run speaks all the lines, each into a .wav: mono, 44.1 kHz,
                      16-bit, what LipGenerator needs. It picks a man's or a woman's voice from the voice type
                      (MaleNord, FemaleOrc...).
    Lower for men     Windows often has only a woman's voice (Microsoft Zira). For a man's line it is then made
                      lower with ffmpeg (the one that comes with the Creation Kit, as `mpm voice` uses): pitch
                      x 0.7 at the same speed, about 180 Hz down to 125 Hz (measured 6 Dec).

stand-ins.json, in the same folder, lists each stand-in: its text, the voice, whether it was lowered, and the
file's SHA-256. So a real recording is never replaced: a .wav that isn't in the list, or whose bytes changed
since (recorded over the stand-in), is a recording. A stand-in whose line's text changed is spoken again.
"""
import base64
import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass

from . import programs

MADE = "stand-ins.json"
LOWER_FILTER = "asetrate=44100*0.7,aresample=44100,atempo=1.428571"   # pitch x 0.7, the speed kept
run_program = programs.run_without_window      # runs PowerShell and ffmpeg (the tests replace it with a fake)


class Failed(Exception):
    """Windows' speech or ffmpeg failed."""


@dataclass
class Made:
    line: object        # the dialogue_voice.VoiceLine
    path: str           # the .wav
    voice: str          # the Windows voice that spoke it
    lowered: bool       # made lower with ffmpeg (a man's line in a woman's voice)


def gender(voice_type: str) -> str:
    """The voice Windows is asked for: Male, Female, or NotSet (a creature: any voice)."""
    for g in ("Female", "Male"):
        if voice_type.startswith(g):
            return g
    return "NotSet"


def wav_path(recordings: str, line) -> str:
    return os.path.join(recordings, line.voice_type, line.file + ".wav")


def _key(voice_type: str, file: str) -> str:
    return f"{voice_type}/{file}"


def read_made(recordings: str) -> dict:
    try:
        with open(os.path.join(recordings, MADE), encoding="utf-8") as f:
            made = json.load(f)
    except (OSError, ValueError):
        return {}
    return made if isinstance(made, dict) else {}


def _sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _ours(recordings: str, voice_type: str, file: str, made: dict):
    """The list's entry when the .wav there is still the stand-in we made; else None."""
    entry = made.get(_key(voice_type, file))
    wav = os.path.join(recordings, voice_type, file + ".wav")
    if isinstance(entry, dict) and os.path.isfile(wav) and _sha256(wav) == entry.get("sha256"):
        return entry
    return None


def is_stand_in(recordings: str, voice_type: str, file: str) -> bool:
    """True when the line's .wav is a stand-in (not a recording)."""
    return _ours(recordings, voice_type, file, read_made(recordings)) is not None


def state(recordings: str, line, made=None) -> str:
    """"none" (no .wav yet), "recorded", "stand-in", or "old stand-in" (the line's text changed since)."""
    made = read_made(recordings) if made is None else made
    if not os.path.isfile(wav_path(recordings, line)):
        return "none"
    entry = _ours(recordings, line.voice_type, line.file, made)
    if entry is None:
        return "recorded"
    return "stand-in" if entry.get("text") == line.text else "old stand-in"


def _q(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"      # a PowerShell string, as it is


def script(jobs_path: str, results_path: str) -> str:
    """The PowerShell lines that speak every job in jobs.json and write which voice spoke each to results.json."""
    return "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "Add-Type -AssemblyName System.Speech",
        f"$jobs = Get-Content -Raw -Encoding UTF8 {_q(jobs_path)} | ConvertFrom-Json",
        "$speech = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        "$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(44100, "
        "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)",
        "$done = @()",
        "foreach ($job in $jobs) {",
        "    try { $speech.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]$job.gender) } catch { }",
        "    $speech.SetOutputToWaveFile($job.wav, $format)",
        "    $speech.Speak($job.text)",
        "    $speech.SetOutputToNull()",
        "    $done += @{ voice = $speech.Voice.Name; gender = [string]$speech.Voice.Gender }",
        "}",
        "$speech.Dispose()",
        f"ConvertTo-Json -InputObject @($done) | Set-Content -Encoding UTF8 {_q(results_path)}",
    ])


def speak(jobs: list, folder: str = None) -> list:
    """Speaks each job ({"text", "gender", "wav"}) into its .wav, in one PowerShell run.
    Returns [{"voice", "gender"}] for each job: the Windows voice that spoke it."""
    work = folder or tempfile.mkdtemp(prefix="mpm-speech-")
    try:
        jobs_path, results_path = os.path.join(work, "jobs.json"), os.path.join(work, "results.json")
        with open(jobs_path, "w", encoding="utf-8") as f:
            json.dump(jobs, f)
        encoded = base64.b64encode(script(jobs_path, results_path).encode("utf-16-le")).decode("ascii")
        code, said = run_program(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded])
        if code != 0:
            raise Failed("Windows' speech failed: " + (said.strip() or f"PowerShell stopped with code {code}"))
        try:
            with open(results_path, encoding="utf-8-sig") as f:
                results = json.load(f)
        except (OSError, ValueError) as e:
            raise Failed(f"Windows' speech said nothing back ({e})")
        if isinstance(results, dict):
            results = [results]
        if len(results) != len(jobs):
            raise Failed(f"Windows' speech spoke {len(results)} of {len(jobs)} line(s)")
        return results
    finally:
        if folder is None:
            shutil.rmtree(work, ignore_errors=True)


def make(lines: list, recordings: str, ffmpeg: str = "", force: bool = False, speech=None, run=None) -> list:
    """A stand-in .wav for each line that has none yet, or whose text changed (with force: every stand-in again).
    A recording is never replaced. Returns what was made (Made)."""
    speech, run = speech or speak, run or run_program
    made = read_made(recordings)
    wanted = [x for x in lines if state(recordings, x, made) in (("none", "old stand-in", "stand-in") if force
                                                                   else ("none", "old stand-in"))]
    if not wanted:
        return []
    scratch = tempfile.mkdtemp(prefix="mpm-stand-in-")
    out = []
    try:
        jobs = [{"text": x.text, "gender": gender(x.voice_type), "wav": os.path.join(scratch, f"{n}.wav")}
                for n, x in enumerate(wanted)]
        voices = speech(jobs)
        for x, job, said in zip(wanted, jobs, voices):
            target = wav_path(recordings, x)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            lower = job["gender"] == "Male" and said.get("gender") != "Male" and bool(ffmpeg)
            if lower:
                code, text = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", job["wav"],
                                  "-af", LOWER_FILTER, "-ac", "1", "-sample_fmt", "s16", target])
                if code != 0:
                    raise Failed(f"ffmpeg failed ({x.file}): {text.strip() or code}")
            else:
                shutil.copyfile(job["wav"], target)
            made[_key(x.voice_type, x.file)] = {"text": x.text, "voice": said.get("voice", ""),
                                                "lowered": lower, "sha256": _sha256(target)}
            out.append(Made(x, target, said.get("voice", ""), lower))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        if out:
            with open(os.path.join(recordings, MADE), "w", encoding="utf-8") as f:
                json.dump(made, f, indent=1, sort_keys=True)
    return out
