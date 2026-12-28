"""Audio stream selection and ffmpeg argument builder.

Given a ProbeResult, produces the ffmpeg -map and -c:a arguments needed to:
  - Encode AAC 5+ channel tracks to AC3 5.1 at 640kbps
  - Encode stereo/mono AC3/EAC3 to 48 kHz AAC (stereo AC3 skips on TVs)
  - Stream-copy other stereo/mono tracks
  - Stream-copy passthrough tracks (AC3, DTS, TrueHD, EAC3)
  - Skip AAC surround when a passthrough surround already covers the same
    language slot (avoids double-encoding when a file already has AC3+AAC)

The output is a list of AudioOutputTrack objects consumed by the encoder.
"""

from __future__ import annotations

from dataclasses import dataclass

from .labels import movie_language, track_title
from .streams import AudioStream, ProbeResult
from .. import config


# ── Output track descriptor ───────────────────────────────────────────────────

@dataclass
class AudioOutputTrack:
    """Describes one audio track in the output file."""
    source_index: int       # ffprobe stream index in the source file
    codec_arg:    str       # ffmpeg -c:a value: "copy", "ac3" or "aac"
    bitrate_arg:  str       # ffmpeg -b:a value: "" for copy, "640k" for ac3
    title:        str       # metadata title tag to set (may be empty)
    language:     str       # metadata language tag (may be empty)
    is_default:   bool
    out_channels: int = 0   # channels of an encoded output track (0 for copy)


# ── Public entry point ────────────────────────────────────────────────────────

def select_audio_tracks(result: ProbeResult) -> list[AudioOutputTrack]:
    """Return the ordered list of audio tracks for the output file.

    Rules (applied in order):
    1. Collect all passthrough surround tracks (AC3/DTS/TrueHD/EAC3).
    2. For each AAC surround track: if a passthrough surround track already
       exists with the same language (or both are untagged), skip the AAC --
       the passthrough already covers that slot. Otherwise encode to AC3.
    3. Keep all stereo/mono tracks as copy regardless of codec.
    4. Drop tracks detected as neither English nor Russian.
    5. Preserve original stream order (passthrough first if it came first,
       then converted, then stereo).
    """
    # Tracks in a language other than English/Russian are not kept
    tracks = [t for t in result.audio if t.lang_source != "other"]

    # Build a set of language slots already covered by passthrough surround
    passthrough_surround_langs: set[str] = set()
    for t in tracks:
        if t.is_passthrough and t.is_surround:
            passthrough_surround_langs.add(t.language)

    output: list[AudioOutputTrack] = []

    for t in tracks:
        if t.is_surround:
            if t.needs_ac3_encode:
                # Skip if a passthrough surround already covers this language
                if t.language in passthrough_surround_langs:
                    continue
                output.append(_make_ac3(t))
            elif t.needs_resample:
                # AC3/EAC3 not at 48 kHz: re-encode instead of copying the bad rate
                output.append(_make_ac3(t))
            else:
                # Passthrough surround (AC3, DTS, TrueHD, EAC3, ...)
                output.append(_make_copy(t))
        else:
            # Stereo / mono -- AC3/EAC3 becomes AAC, anything else is copied
            output.append(_make_encode(t) if t.is_stereo_ac3 else _make_copy(t))

    return output


def apply_audio_overrides(
    result: ProbeResult,
    overrides: list[dict],
) -> list[AudioOutputTrack]:
    """Build audio output tracks from explicit user overrides.

    Each override dict: {"source_index": int, "action": "copy"|"encode"|"exclude", "language": str}
    Overrides are applied in the order given, which becomes the output track order.
    """
    stream_by_index = {s.index: s for s in result.audio}
    output: list[AudioOutputTrack] = []

    for ov in overrides:
        action = ov.get("action", "copy")
        if action == "exclude":
            continue

        src_idx = ov["source_index"]
        stream = stream_by_index.get(src_idx)
        if not stream:
            continue

        lang = ov.get("language") or stream.language

        # Never copy stereo AC3 or AC3 that is not 48 kHz, even if the user chose "copy"
        if action == "encode" or stream.needs_resample or stream.is_stereo_ac3:
            output.append(_make_encode(stream, lang))
        else:
            output.append(_make_copy(stream, lang))

    return output


def mark_default(tracks: list[AudioOutputTrack], movie_title: str) -> None:
    """Flag exactly one track default: the first one in the movie's own language.

    Falls back to the first track when none is in that language.
    """
    lang = movie_language(movie_title)
    chosen = next((i for i, t in enumerate(tracks) if t.language == lang), 0)
    for i, t in enumerate(tracks):
        t.is_default = i == chosen


def build_audio_args(output_tracks: list[AudioOutputTrack]) -> list[str]:
    """Build the ffmpeg -map and audio codec/bitrate arguments.

    Returns a flat list of ffmpeg arguments covering all audio streams.
    Stream indices in the output file are assigned in the order of output_tracks.
    Exactly one track is flagged default: the first with is_default set, or the
    first track if none is.
    """
    args: list[str] = []
    default_idx = next((i for i, t in enumerate(output_tracks) if t.is_default), 0)

    for i, t in enumerate(output_tracks):
        args += ["-map", f"0:{t.source_index}"]

    for i, t in enumerate(output_tracks):
        args += [f"-c:a:{i}", t.codec_arg]
        if t.bitrate_arg:
            args += [f"-b:a:{i}", t.bitrate_arg]
        if t.codec_arg in ("ac3", "aac"):
            args += [f"-ar:a:{i}", str(config.AC3_SAMPLE_RATE)]
            if t.out_channels:
                args += [f"-ac:a:{i}", str(t.out_channels)]
        if t.language:
            args += [f"-metadata:s:a:{i}", f"language={t.language}"]
        if t.title:
            args += [f"-metadata:s:a:{i}", f"title={t.title}"]
        args += [f"-disposition:a:{i}", "default" if i == default_idx else "0"]

    return args


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_encode(t: AudioStream, lang: str | None = None) -> AudioOutputTrack:
    """AC3 for 3+ channels, AAC for stereo/mono."""
    return _make_aac(t, lang) if t.channels <= 2 else _make_ac3(t, lang)


def _make_ac3(t: AudioStream, lang: str | None = None) -> AudioOutputTrack:
    lang = t.language if lang is None else lang
    # AC3 tops out at 5.1: ffmpeg downmixes 6.1/7.1 sources when encoding
    out_channels = min(t.channels, 6)
    return AudioOutputTrack(
        source_index = t.index,
        codec_arg    = "ac3",
        bitrate_arg  = config.AC3_BITRATE,
        title        = track_title(lang, "ac3", out_channels),
        language     = lang,
        is_default   = t.is_default,
        out_channels = out_channels,
    )


def _make_aac(t: AudioStream, lang: str | None = None) -> AudioOutputTrack:
    lang = t.language if lang is None else lang
    return AudioOutputTrack(
        source_index = t.index,
        codec_arg    = "aac",
        bitrate_arg  = (config.AAC_STEREO_BITRATE if t.channels == 2
                        else config.AAC_MONO_BITRATE),
        title        = track_title(lang, "aac", t.channels),
        language     = lang,
        is_default   = t.is_default,
        out_channels = t.channels,
    )


def _make_copy(t: AudioStream, lang: str | None = None) -> AudioOutputTrack:
    lang = t.language if lang is None else lang
    return AudioOutputTrack(
        source_index = t.index,
        codec_arg    = "copy",
        bitrate_arg  = "",
        title        = track_title(lang, t.codec, t.channels, t.profile),
        language     = lang,
        is_default   = t.is_default,
    )
