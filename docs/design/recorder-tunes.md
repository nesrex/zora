cat <<'EOF' > /Users/ridesharerex/Documents/GitHub/zora/docs/design/recorder-tunes.md
# Custom recorder tunes

## Goal and scope
- Cosmetic player setting that selects a tune played on tune channel 1 when Link plays the
  recorder, without changing gameplay (`FluteTimer` remains `$98` frames), flag strings,
  generation, or the Archipelago world.
- Unaffected by Disable Custom Music; ships with no built-in tunes (players load their own file).

## Tune file format
- **Formats:** `.json5` and `.csv` (plus reading tune names and raw script bytes from a
  user-supplied Z1R ROM).
- **Zero-dependency JSON5 parsing:** Standard-library parser stripping `//` and `/* */` comments and
  trailing commas before `json.loads(...)` (since `zora/` ships inside the Archipelago world with no
  new Python dependencies).
- **Fields:** Non-empty tune `name` and raw `DriveTune1` script bytes (`bytes` / byte list).
- **Limits and validation:** Reject empty files, blank names, invalid/non-byte values, missing `0x00`
  terminator, bytes after `0x00`, or scripts exceeding the allocated ROM tune buffer.

## Tune-script format (`DriveTune1`)
- `WieldFlute` (bank 7) requests tune `$10` on channel 1 (`Tune1Request`) and sets `FluteTimer` to
  `$98` frames.
- `TuneScripts1` begins with start offsets per tune followed by script bytes:
  - Byte with bit 7 set (`$80`–`$FF`): sets note duration for subsequent note bytes.
  - Byte `$01`–`$7F`: note/pitch/rest byte on tune channel 1.
  - Byte `$00`: ends the tune.
- **Self-written example:** `88 22 26 2A 90 2E 00` — duration `$88` across notes `$22`, `$26`, `$2A`,
  then duration `$90` on `$2E` and `$00` end marker.

## Hook, ROM space, and coexistence
- **Hook target (`scripts/asm_patches.py locate`):** Hook inside bank 0's `DriveTune1` script
  read/setup (e.g., `Z_00.asm:443` at file offset `0x01B00`, 3 bytes; `Z_00.asm:453` at `0x01B14`
  and `Z_00.asm:477` at `0x01B3F` also read `TuneScripts1`). Avoids `0x0184A` (`JSR DriveTune1`,
  which handles all channel 1 jingles). Because `TunePtr1` is a 1-byte offset from `TuneScripts1`,
  the hook routine tracks custom tune playback state separately from `TuneScripts1`.
- **ROM space request (`CONTRIBUTING.md` section 3):** Request a bank 0 segment (leaving `start`
  unset so `asm/rom_space.py` places it in free space such as bank 0's upper free area around
  `$B000` and records it in `asm/placements.toml` and `docs/rom-map.md`), sized to the hook
  routine plus custom tune buffer (e.g., `0x80` bytes to start, tightened to actual size), following
  MMC5 and PRG-RAM rules.
- **Compass Chime (`asm/flags2/compass-chime/`):** Avoids Compass Chime's `0x01AE5` (`3`-byte)
  hook so no two patches write the same byte; test with Compass Chime enabled.
- **Music modes & `lozft` / `lozft2`:** Avoids `lozft` / `lozft2` ranges (`$8000-$82A0` song table,
  `$9D46-$9D53`, and `UpdateSoundPart2` at `$A000-$A1AE`, where Z1R's hook also sits), `Music: Off`
  (`$A200-$A23F`), and low-health beeps (`$A240-$A27F`). Since `lozft2` replaces `IsrNmi`'s
  `JSR DriveAudio`, verify whether a ROM with randomized music still plays channel 1 through
  `DriveTune1`, and test with `Music: On`, `Off`, and `Random` (standard library).

## Player setting
- **Setting:** Cosmetic player setting in `zora/rom/player_settings.py` (outside the flag string).
- **Values & `Random`:** Default/off leaves output identical to parent; a named tune selects that
  tune; `Random` deterministically picks one tune from the loaded file for the seed.

## Test plan (Steps 2–4)
- **Step 2:** Unit tests for `.json5` (comments/trailing commas), `.csv`, Z1R ROM extraction, and
  rejection of invalid/oversized/unterminated scripts.
- **Step 3:** Quick check with setting off (`output identical`), plus `tests/emulator.py` recorder
  tests checking channel 1 notes across `Music: On`, `Off`, `Random` (standard library), and with
  Compass Chime on.
- **Step 4:** Web file-loader tests for `.json5`/`.csv`/Z1R ROM files, tune dropdown selection, and
  `Random` matching `Music: Random (local library)` conventions.
EOF