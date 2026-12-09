"""Command-line entry point. Run from a checkout with python -m pdf2gp."""
import argparse
import io
from itertools import groupby
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .gpif import Builder
from .rebuild import build, track_key
from .tuning import STANDARD_E_TUNING

_MIDI_CHANNEL_PAIRS = ((0, 1), (2, 3), (4, 5), (6, 7), (8, 10), (11, 12), (13, 14))


def cdata(value):
    return "<![CDATA[" + value.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def tab_part_configuration(track_count):
    """Set tablature as the only notation in the full score and each part."""
    view_sizes = [track_count] + [1] * track_count
    config = bytearray(len(view_sizes).to_bytes(4, "big"))
    for size in view_sizes:
        config.append(0)  # Keep rests separate.
        config.extend(size.to_bytes(4, "big"))
        config.extend(b"\x02" * size)  # One notation mask per track, TAB bit only.
    config.extend((1).to_bytes(4, "big"))  # Open on the first guitar part.
    return bytes(config)


def resolve_guitar_sound(label):
    """根据轨道名称关键词/截断前缀映射 GP 厂牌吉他音色与 MIDI Program。"""
    tokens = set(re.findall(r"[a-z0-9]+", (label or "").casefold()))
    compact = "".join(re.findall(r"[a-z0-9]+", (label or "").casefold()))
    if "nylon" in compact or "classical" in compact:
        return "Nylon Guitar", "Stringed/Acoustic Guitars/Nylon Guitar", 24
    if "steel" in compact or "acoustic" in compact or "ac" in tokens:
        return "Steel Guitar", "Stringed/Acoustic Guitars/Steel Guitar", 25
    if "jazz" in compact or "hollow" in compact:
        return "Jazz Guitar", "Stringed/Electric Guitars/Jazz Guitar", 26
    if "overdrive" in compact or "crunch" in compact or "drive" in compact or "od" in tokens:
        return "Overdrive Guitar", "Stringed/Electric Guitars/Overdrive Guitar", 29
    if (
        "dist" in compact
        or "dis" in tokens
        or "lead" in tokens
        or "metal" in compact
        or "fuzz" in compact
        or "highgain" in compact
        or "higain" in compact
    ):
        return "Distortion Guitar", "Stringed/Electric Guitars/Distortion Guitar", 30
    return "Clean Guitar", "Stringed/Electric Guitars/Clean Guitar", 27


def _track_max_fret(measures):
    """统计单轨实际最高品位，用于动态设置不低于 24 品的 FretCount。"""
    max_fret = 24
    for m in measures:
        for b in m["beats"]:
            for n in b["notes"]:
                txt = n.get("text", "")
                if txt.isdigit():
                    val = int(txt)
                    if val > max_fret:
                        max_fret = val
    return max_fret


def track_xml(index, tuning, default_layout, layout, label, fret_count=24):
    pitches = " ".join(map(str, tuning))
    name = label or f"Guitar {index + 1}"
    short_name = label or f"Gt.{index + 1}"
    sound, sound_path, program = resolve_guitar_sound(label)
    fret_count = max(24, int(fret_count))
    port = index // len(_MIDI_CHANNEL_PAIRS)
    primary_ch, secondary_ch = _MIDI_CHANNEL_PAIRS[index % len(_MIDI_CHANNEL_PAIRS)]
    return f"""<Track id="{index}">
<Name>{cdata(name)}</Name><ShortName>{cdata(short_name)}</ShortName>
<Color>99 140 190</Color><SystemsDefautLayout>{default_layout}</SystemsDefautLayout>
<SystemsLayout>{layout}</SystemsLayout>
<PlayingStyle>StringedPick</PlayingStyle><IconId>4</IconId>
<InstrumentSet><Name>Electric Guitar</Name><Type>electricGuitar</Type><LineCount>5</LineCount>
<Elements><Element><Name>Pitched</Name><Type>pitched</Type><Articulations><Articulation>
<StaffLine>0</StaffLine><Noteheads>noteheadBlack noteheadHalf noteheadWhole</Noteheads>
<OutputMidiNumber>0</OutputMidiNumber></Articulation></Articulations></Element></Elements></InstrumentSet>
<Transpose><Chromatic>0</Chromatic><Octave>-1</Octave></Transpose>
<Sounds><Sound><Name>{cdata(sound)}</Name><Label>{cdata(sound)}</Label>
<Path>{sound_path}</Path><Role>Factory</Role>
<MIDI><LSB>0</LSB><MSB>0</MSB><Program>{program}</Program></MIDI></Sound></Sounds>
<MidiConnection><Port>{port}</Port><PrimaryChannel>{primary_ch}</PrimaryChannel>
<SecondaryChannel>{secondary_ch}</SecondaryChannel></MidiConnection>
<PlaybackState>Default</PlaybackState><AudioEngineState>MIDI</AudioEngineState>
<Staves><Staff><Properties><Property name="Tuning"><Pitches>{pitches}</Pitches>
<Instrument>Guitar</Instrument></Property><Property name="FretCount"><Number>{fret_count}</Number></Property>
</Properties></Staff></Staves></Track>"""


def tempo_automations_xml(measures, initial_tempo):
    """生成初始速度及各中途变速小节的 MasterTrack Automations XML。"""
    init_ref = measures[0]["tempo"][1] if measures and "tempo" in measures[0] else 2
    items = [
        f"<Automation><Type>Tempo</Type><Linear>false</Linear><Bar>0</Bar>"
        f"<Position>0</Position><Visible>true</Visible><Value>{initial_tempo} {init_ref}</Value></Automation>"
    ]
    cur = (initial_tempo, init_ref)
    for bar_idx, measure in enumerate(measures[1:], start=1):
        tempo_val = measure.get("tempo")
        if tempo_val and tempo_val != cur:
            bpm, ref_unit = tempo_val
            items.append(
                f"<Automation><Type>Tempo</Type><Linear>false</Linear><Bar>{bar_idx}</Bar>"
                f"<Position>0</Position><Visible>true</Visible><Value>{bpm} {ref_unit}</Value></Automation>"
            )
            cur = (bpm, ref_unit)
    return "".join(items)


def convert(source, destination, track_count, pickup, tuning, tempo, title, artist):
    if destination.exists():
        raise FileExistsError(f"Output already exists: {destination}")
    if destination.suffix.lower() != ".gp":
        raise ValueError("Use a .gp output filename.")
    tracks, warnings = build(source, track_count, pickup)
    if warnings:
        raise ValueError("Unresolved rhythm: " + warnings[0])
    data = [{"measures": tracks[track_key(i)], "tuning": tuning} for i in range(track_count)]
    builder = Builder(data)
    parts = builder.build()
    if not builder.notes:
        raise ValueError("No fret numbers recognized. Check the PDF layout and font encoding.")
    track_ids = " ".join(str(i) for i in range(track_count))
    measures = data[0]["measures"]
    row_lengths = [sum(1 for _ in row) for _, row in groupby(measures, lambda m: (m["page"], m["sys"]))]
    default_layout = max(dict.fromkeys(row_lengths), key=row_lengths.count)
    layout = " ".join(map(str, row_lengths))
    track_elements = [
        track_xml(i, tuning, default_layout, layout, t["measures"][0]["label"], _track_max_fret(t["measures"]))
        for i, t in enumerate(data)
    ]
    automations_xml = tempo_automations_xml(measures, tempo)
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<GPIF><GPVersion>7</GPVersion><GPRevision required="12021" recommended="12023">12025</GPRevision>
<Encoding><EncodingDescription>GP7</EncodingDescription></Encoding>
<Score><Title>{cdata(title)}</Title><Artist>{cdata(artist)}</Artist>
<ScoreSystemsDefaultLayout>{default_layout}</ScoreSystemsDefaultLayout>
<ScoreSystemsLayout>{layout}</ScoreSystemsLayout></Score>
<MasterTrack><Tracks>{track_ids}</Tracks><Automations>{automations_xml}</Automations></MasterTrack>
<Tracks>{''.join(track_elements)}</Tracks>"""
    for section in ("MasterBars", "Bars", "Voices", "Beats", "Notes", "Rhythms"):
        xml += f"<{section}>{parts[section.lower()]}</{section}>\n"
    payload = (xml + "</GPIF>").encode("utf-8")
    ET.fromstring(payload)
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("VERSION", "7.0")
        archive.writestr("Content/score.gpif", payload)
        archive.writestr("Content/PartConfiguration", tab_part_configuration(track_count))
        archive.writestr("meta.json", "{}")
    with destination.open("xb") as output:
        try:
            output.write(package.getbuffer())
        except OSError:
            output.close()
            destination.unlink()
            raise
    return builder.n_meas, len(builder.notes)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Convert vector guitar TAB to an editable .gp draft.")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--tracks", type=int, default=2, help="number of guitar TAB tracks (>= 1)")
    parser.add_argument("--tuning", type=int, nargs=6, default=list(STANDARD_E_TUNING),
                        metavar="MIDI", help="six open-string MIDI pitches, lowest string first")
    parser.add_argument("--tempo", type=int, default=120, help="quarter notes per minute")
    parser.add_argument("--pickup-eighth", action="store_true",
                        help="pad a single eighth-note pickup to a full opening bar")
    parser.add_argument("--title")
    parser.add_argument("--artist", default="")
    args = parser.parse_args(argv)
    if args.tracks < 1 or args.tempo <= 0 or not all(0 <= n <= 127 for n in args.tuning):
        parser.error("Track count and tempo must be positive and tuning pitches must be 0..127.")
    try:
        bars, notes = convert(args.input, args.output, args.tracks, args.pickup_eighth,
                              args.tuning, args.tempo, args.title or args.input.stem, args.artist)
    except (OSError, ValueError, KeyError, IndexError) as error:
        parser.exit(1, f"pdf2gp: {error}\n")
    print(f"{args.output}: {args.tracks} track(s), {bars} measures, {notes} notes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
