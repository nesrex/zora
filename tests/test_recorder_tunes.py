from pathlib import Path

import pytest

from zora.rom.recorder_tunes import (
    RecorderTune,
    RecorderTuneError,
    extract_z1r_recorder_tunes,
    load_recorder_tunes_file,
    parse_csv_tunes,
    parse_json5_tunes,
    select_tune,
    select_tune_index,
)


def test_parse_json5_comments_unquoted_keys_and_trailing_commas() -> None:
    sample = """
    {
      // Line comment outside string
      /* Multi-line comment
         with // slashes and 0xFF */
      tunes: [
        {
          name: "Recorder // Theme", // slashes inside name stay intact
          script: [0x88, 0x22, 0x26, 0x2A, 0x90, 0x2E, 0x00,],
        },
        {
          name: "Quick Whistle",
          script: "132 1A 00",
        },
      ],
    }
    """
    tunes = parse_json5_tunes(sample)
    assert tunes == [
        RecorderTune(name="Recorder // Theme", script=b"\x88\x22\x26\x2a\x90\x2e\x00"),
        RecorderTune(name="Quick Whistle", script=b"\x84\x1a\x00"),
    ]


def test_parse_csv_tunes() -> None:
    sample = (
        "\n"
        "Flute Waltz, 0x88, 0x22, 0x26, 0x00\n"
        "Short Note, 136 34 00\n"
    )
    tunes = parse_csv_tunes(sample)
    assert len(tunes) == 2
    assert tunes[0].name == "Flute Waltz"
    assert tunes[0].script == b"\x88\x22\x26\x00"
    assert tunes[1].script == b"\x88\x22\x00"


def test_extract_z1r_recorder_tunes_from_rom_buffer() -> None:
    rom = bytearray([0xFF] * 0x40)
    rom[0x10:0x15] = b"\x88\x22\x26\x2e\x00"
    rom[0x25:0x28] = b"\x80\x1c\x00"

    tunes = extract_z1r_recorder_tunes(
        bytes(rom),
        script_offsets=[0x10, 0x25],
        names=["Z1R A", "Z1R B"],
    )
    assert tunes == [
        RecorderTune(name="Z1R A", script=b"\x88\x22\x26\x2e\x00"),
        RecorderTune(name="Z1R B", script=b"\x80\x1c\x00"),
    ]


@pytest.mark.parametrize(
    "script_bytes",
    [
        b"",
        b"\x88\x22\x26",          # missing 0x00 terminator
        b"\x88\x22\x00\x10",      # trailing byte after 0x00
        b"\x00\x22",              # starts with 0x00
        b"\x88" * 0x81,           # exceeds default 0x80 buffer limit
    ],
)
def test_rejects_invalid_or_unterminated_scripts(script_bytes: bytes) -> None:
    with pytest.raises(RecorderTuneError):
        RecorderTune(name="Bad Tune", script=script_bytes)


def test_rejects_out_of_range_bytes_and_blank_names() -> None:
    with pytest.raises(RecorderTuneError):
        parse_json5_tunes('[{ name: "   ", script: [0x88, 0x00] }]')

    with pytest.raises(RecorderTuneError):
        parse_json5_tunes('[{ name: "Overflow", script: [0x100, 0x00] }]')

    with pytest.raises(RecorderTuneError):
        parse_csv_tunes("Broken, -1, 0x00\n")


def test_load_file_dispatches_by_suffix(tmp_path: Path) -> None:
    json5_path = tmp_path / "tunes.json5"
    json5_path.write_text('[{ name: "Test", script: [0x88, 0x20, 0x00] }]', encoding="utf-8")
    assert load_recorder_tunes_file(json5_path)[0].name == "Test"

    csv_path = tmp_path / "tunes.csv"
    csv_path.write_text("CSV Tune, 0x88, 0x24, 0x00\n", encoding="utf-8")
    assert load_recorder_tunes_file(csv_path)[0].script == b"\x88\x24\x00"


def test_deterministic_seed_selection() -> None:
    tunes = [
        RecorderTune("One", b"\x88\x20\x00"),
        RecorderTune("Two", b"\x88\x22\x00"),
        RecorderTune("Three", b"\x88\x24\x00"),
        RecorderTune("Four", b"\x88\x26\x00"),
    ]
    idx_a1 = select_tune_index(len(tunes), seed=123456789)
    idx_a2 = select_tune_index(len(tunes), seed=123456789)
    idx_b = select_tune_index(len(tunes), seed=987654321)

    assert idx_a1 == idx_a2
    assert select_tune(tunes, seed=123456789) == tunes[idx_a1]
    assert isinstance(idx_b, int) and 0 <= idx_b < len(tunes)
