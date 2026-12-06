"""Parse, validate, and deterministically select custom DriveTune1 recorder tunes."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_MAX_SCRIPT_BYTES = 0x80
TUNE_END_BYTE = 0x00

_UNQUOTED_KEY = re.compile(r"([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)(\s*:)")
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")
_HEX_LITERAL = re.compile(r"\b0[xX][0-9a-fA-F]+\b")
_STRING_OR_COMMENT = re.compile(
    r'"(?:[^"\\]|\\.)*"|/\*[\s\S]*?\*/|//[^\n]*'
)


class RecorderTuneError(ValueError):
    """Raised when recorder tune data or ROM extraction is invalid."""


@dataclass(frozen=True)
class RecorderTune:
    """A named DriveTune1 byte sequence ending with 0x00."""

    name: str
    script: bytes

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise RecorderTuneError("Recorder tune name must be a non-empty string")
        validate_tune_script(self.script)


def _strip_json5_comments(text: str) -> str:
    """Remove // and /* ... */ comments outside double-quoted strings."""

    def _replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token.startswith('"'):
            return token
        if token.startswith("//"):
            return ""
        return "\n" * token.count("\n")

    return _STRING_OR_COMMENT.sub(_replace, text)


def _outside_strings(text: str, pattern: re.Pattern[str], replacement: str) -> str:
    """Apply regex replacement only outside double-quoted strings."""
    parts = re.split(r'("(?:[^"\\]|\\.)*")', text)
    return "".join(
        part if index % 2 else pattern.sub(replacement, part)
        for index, part in enumerate(parts)
    )


def _convert_hex_literals(text: str) -> str:
    """Convert 0x... hex literals outside strings to standard JSON decimal integers."""
    parts = re.split(r'("(?:[^"\\]|\\.)*")', text)
    converted: list[str] = []
    for index, part in enumerate(parts):
        if index % 2:
            converted.append(part)
        else:
            converted.append(
                _HEX_LITERAL.sub(lambda m: str(int(m.group(0), 16)), part)
            )
    return "".join(converted)


def parse_json5_document(text: str) -> Any:
    """Parse JSON5 (// and /* */ comments, unquoted keys, hex, trailing commas) via stdlib json."""
    if not isinstance(text, str) or not text.strip():
        raise RecorderTuneError("JSON5 tune file is empty")
    without_comments = _strip_json5_comments(text)
    with_keys = _outside_strings(without_comments, _UNQUOTED_KEY, r'\1"\2"\3')
    without_trailing = _outside_strings(with_keys, _TRAILING_COMMA, r"\1")
    normalized = _convert_hex_literals(without_trailing)
    if not normalized.strip():
        raise RecorderTuneError("JSON5 tune file contains no tune definitions")
    try:
        return json.loads(normalized)
    except json.JSONDecodeError as exc:
        raise RecorderTuneError(f"Invalid JSON5 syntax: {exc}") from exc


def parse_byte_token(token: Any) -> int:
    """Parse a single byte value from an int or string (decimal, 0x..., $..., or 2-hex)."""
    if isinstance(token, bool):
        raise RecorderTuneError("Boolean is not a valid tune script byte")
    if isinstance(token, int):
        value = token
    elif isinstance(token, str):
        raw = token.strip()
        if not raw:
            raise RecorderTuneError("Empty byte token in tune script")
        try:
            if raw.startswith(("0x", "0X")):
                value = int(raw, 16)
            elif raw.startswith("$"):
                value = int(raw[1:], 16)
            elif raw.isdigit():
                value = int(raw, 10)
            else:
                value = int(raw, 16)
        except ValueError as exc:
            raise RecorderTuneError(f"Invalid byte token {token!r} in tune script") from exc
    else:
        raise RecorderTuneError(f"Unsupported byte value type: {type(token).__name__}")

    if not (0x00 <= value <= 0xFF):
        raise RecorderTuneError(f"Tune script byte out of range (0x00..0xFF): {value:#x}")
    return value


def parse_script_bytes(raw_script: Any, max_bytes: int = DEFAULT_MAX_SCRIPT_BYTES) -> bytes:
    """Convert a sequence or hex string of script bytes into validated bytes."""
    if isinstance(raw_script, (bytes, bytearray)):
        candidate = list(raw_script)
    elif isinstance(raw_script, str):
        cleaned = raw_script.strip().replace(",", " ")
        if not cleaned:
            raise RecorderTuneError("Tune script cannot be empty")
        if all(ch in "0123456789abcdefABCDEF" for ch in cleaned) and len(cleaned) % 2 == 0:
            candidate = [
                int(cleaned[i : i + 2], 16) for i in range(0, len(cleaned), 2)
            ]
        else:
            tokens = [part for part in re.split(r"\s+", cleaned) if part]
            candidate = [parse_byte_token(tok) for tok in tokens]
    elif isinstance(raw_script, Sequence):
        candidate = [parse_byte_token(item) for item in raw_script]
    else:
        raise RecorderTuneError(
            f"Tune script must be a list of bytes or hex string, got {type(raw_script).__name__}"
        )

    script = bytes(candidate)
    validate_tune_script(script, max_bytes=max_bytes)
    return script


def validate_tune_script(
    script: bytes | bytearray,
    max_bytes: int = DEFAULT_MAX_SCRIPT_BYTES,
) -> None:
    """Enforce non-empty, 0x00-terminated with no trailing bytes, and within max_bytes."""
    if not isinstance(script, (bytes, bytearray)) or len(script) == 0:
        raise RecorderTuneError("Tune script must not be empty")
    if len(script) > max_bytes:
        raise RecorderTuneError(
            f"Tune script length ({len(script)} bytes) exceeds buffer limit ({max_bytes} bytes)"
        )
    try:
        end_index = script.index(TUNE_END_BYTE)
    except ValueError as exc:
        raise RecorderTuneError("Tune script is missing terminating 0x00 byte") from exc

    if end_index == 0:
        raise RecorderTuneError("Tune script cannot start immediately with 0x00 terminator")
    if end_index != len(script) - 1:
        trailing = len(script) - end_index - 1
        raise RecorderTuneError(
            f"Tune script has {trailing} trailing byte(s) after 0x00 terminator"
        )


def _finalize_tunes(tunes: Iterable[RecorderTune]) -> list[RecorderTune]:
    materialized = list(tunes)
    if not materialized:
        raise RecorderTuneError("At least one valid recorder tune is required")
    return materialized


def parse_json5_tunes(
    text: str,
    max_bytes: int = DEFAULT_MAX_SCRIPT_BYTES,
) -> list[RecorderTune]:
    """Parse recorder tunes from a JSON5 string."""
    data = parse_json5_document(text)
    if isinstance(data, dict):
        for key in ("tunes", "recorder_tunes"):
            if key in data:
                entries = data[key]
                break
        else:
            raise RecorderTuneError("JSON5 object must contain a 'tunes' list")
    elif isinstance(data, list):
        entries = data
    else:
        raise RecorderTuneError("JSON5 top-level value must be a list or tune container object")

    if not isinstance(entries, list) or not entries:
        raise RecorderTuneError("JSON5 tune list must be non-empty")

    tunes: list[RecorderTune] = []
    for index, item in enumerate(entries):
        if not isinstance(item, dict):
            raise RecorderTuneError(f"Tune entry at index {index} must be an object")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise RecorderTuneError(f"Tune entry at index {index} is missing a non-empty 'name'")
        if "script" in item:
            raw_script = item["script"]
        elif "bytes" in item:
            raw_script = item["bytes"]
        else:
            raise RecorderTuneError(
                f"Tune entry {name!r} is missing a 'script' byte sequence"
            )
        script = parse_script_bytes(raw_script, max_bytes=max_bytes)
        tunes.append(RecorderTune(name=name.strip(), script=script))

    return _finalize_tunes(tunes)


def parse_csv_tunes(
    text: str,
    max_bytes: int = DEFAULT_MAX_SCRIPT_BYTES,
) -> list[RecorderTune]:
    """Parse recorder tunes from CSV rows formatted as: name, byte1, byte2, ..., 0x00."""
    if not isinstance(text, str) or not text.strip():
        raise RecorderTuneError("CSV tune file is empty")

    reader = csv.reader(io.StringIO(text))
    tunes: list[RecorderTune] = []
    for row_number, row in enumerate(reader, start=1):
        if not row or all(not cell.strip() for cell in row):
            continue
        if len(row) < 2:
            raise RecorderTuneError(
                f"CSV row {row_number} must include a tune name and script bytes"
            )
        name = row[0].strip()
        if not name:
            raise RecorderTuneError(f"CSV row {row_number} has a blank tune name")
        if len(row) == 2:
            script = parse_script_bytes(row[1], max_bytes=max_bytes)
        else:
            tokens = [cell.strip() for cell in row[1:] if cell.strip()]
            script = parse_script_bytes(tokens, max_bytes=max_bytes)
        tunes.append(RecorderTune(name=name, script=script))

    return _finalize_tunes(tunes)


def extract_z1r_recorder_tunes(
    rom: bytes | bytearray,
    *,
    script_offsets: Sequence[int],
    names: Sequence[str] | None = None,
    max_bytes: int = DEFAULT_MAX_SCRIPT_BYTES,
) -> list[RecorderTune]:
    """Extract 0x00-terminated DriveTune1 script byte sequences from a Z1R ROM buffer."""
    if not isinstance(rom, (bytes, bytearray)) or not rom:
        raise RecorderTuneError("ROM buffer must be non-empty bytes")
    if not script_offsets:
        raise RecorderTuneError("At least one ROM script offset is required")
    if names is not None and len(names) != len(script_offsets):
        raise RecorderTuneError("Tune names count must match script_offsets count")

    tunes: list[RecorderTune] = []
    for idx, offset in enumerate(script_offsets):
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise RecorderTuneError(f"Invalid ROM offset at index {idx}: {offset!r}")
        if offset >= len(rom):
            raise RecorderTuneError(
                f"ROM offset {offset:#x} is outside ROM size ({len(rom):#x} bytes)"
            )

        limit = min(len(rom), offset + max_bytes)
        end_pos: int | None = None
        for cursor in range(offset, limit):
            if rom[cursor] == TUNE_END_BYTE:
                end_pos = cursor
                break

        if end_pos is None:
            if offset + max_bytes > len(rom):
                raise RecorderTuneError(
                    f"ROM tune starting at {offset:#x} has no 0x00 terminator before EOF"
                )
            raise RecorderTuneError(
                f"ROM tune starting at {offset:#x} exceeds max_bytes ({max_bytes})"
            )

        script = bytes(rom[offset : end_pos + 1])
        tune_name = names[idx] if names is not None else f"Z1R Tune {idx + 1} ({offset:#x})"
        tunes.append(RecorderTune(name=tune_name, script=script))

    return _finalize_tunes(tunes)


def load_recorder_tunes_file(
    path: str | Path,
    *,
    max_bytes: int = DEFAULT_MAX_SCRIPT_BYTES,
    z1r_script_offsets: Sequence[int] | None = None,
    z1r_names: Sequence[str] | None = None,
) -> list[RecorderTune]:
    """Load recorder tunes from a .json5, .csv, or Z1R ROM file path."""
    file_path = Path(path)
    if not file_path.is_file():
        raise RecorderTuneError(f"Recorder tune file not found: {file_path}")

    suffix = file_path.suffix.lower()
    if suffix == ".json5":
        return parse_json5_tunes(file_path.read_text(encoding="utf-8"), max_bytes=max_bytes)
    if suffix == ".csv":
        return parse_csv_tunes(file_path.read_text(encoding="utf-8"), max_bytes=max_bytes)
    if suffix in {".nes", ".rom"}:
        if not z1r_script_offsets:
            raise RecorderTuneError(
                "Extracting recorder tunes from a ROM requires z1r_script_offsets"
            )
        return extract_z1r_recorder_tunes(
            file_path.read_bytes(),
            script_offsets=z1r_script_offsets,
            names=z1r_names,
            max_bytes=max_bytes,
        )
    raise RecorderTuneError(f"Unsupported recorder tune file format: {file_path.suffix!r}")


def select_tune_index(
    count: int,
    seed: int,
    stream: str = "recorder-tune",
) -> int:
    """Deterministically pick an index in 0..count-1 for a given title_seed_number."""
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        raise RecorderTuneError("Tune count must be a positive integer")
    digest = hashlib.sha256(f"{stream}:{seed}".encode()).digest()
    rng = random.Random(int.from_bytes(digest[:8], "big"))
    return rng.randrange(count)


def select_tune(
    tunes: Sequence[RecorderTune],
    seed: int,
    stream: str = "recorder-tune",
) -> RecorderTune:
    """Deterministically select one RecorderTune for a given title_seed_number."""
    validated = _finalize_tunes(tunes)
    index = select_tune_index(len(validated), seed, stream=stream)
    return validated[index]
