"""Serialize aligned measures into GPIF score objects."""
from fractions import Fraction
from xml.sax.saxutils import escape

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# 标准泛音节点到半音偏移映射表（Guitar Pro 常见泛音节点品距/位置）
_HARMONIC_NODE_OFFSETS = (
    (12.0, 12),   # 12 品：高 1 八度
    (7.0, 19),    # 7 品：八度 + 纯五度
    (19.0, 19),   # 19 品：八度 + 纯五度
    (5.0, 24),    # 5 品：高 2 八度
    (24.0, 24),   # 24 品：高 2 八度
    (4.0, 28),    # 4 品：2 八度 + 大三度
    (9.0, 28),    # 9 品：2 八度 + 大三度
    (16.0, 28),   # 16 品：2 八度 + 大三度
    (3.2, 31),    # 3.2 品：2 八度 + 纯五度
    (3.0, 31),    # 3 品：2 八度 + 纯五度
    (2.7, 34),    # 2.7 品：2 八度 + 小七度
    (2.4, 36),    # 2.4 品：高 3 八度
    (2.0, 36),    # 2 品：高 3 八度
)


def _harmonic_semitone_shift(harmonic_fret):
    """根据泛音节点品距计算发声半音偏移量，未知节点安全回退 0。"""
    if not harmonic_fret or harmonic_fret <= 0:
        return 0
    val = float(harmonic_fret)
    nearest_node, semitones = min(_HARMONIC_NODE_OFFSETS, key=lambda item: abs(item[0] - val))
    if abs(nearest_node - val) <= 0.45:
        return semitones
    return 0


def midi_to_pitch(m):
    step = NAMES[m % 12]
    return step[0], ("#" if len(step) > 1 else ""), m // 12 - 1


def rhythm_of(dur):
    table = {
        4.0: ("Whole", 0),
        3.5: ("Half", 2),
        3.0: ("Half", 1),
        2.0: ("Half", 0),
        1.75: ("Quarter", 2),
        1.5: ("Quarter", 1),
        1.0: ("Quarter", 0),
        0.875: ("Eighth", 2),
        0.75: ("Eighth", 1),
        0.5: ("Eighth", 0),
        0.4375: ("16th", 2),
        0.375: ("16th", 1),
        0.25: ("16th", 0),
        0.1875: ("32nd", 1),
        0.125: ("32nd", 0),
    }
    if dur in table:
        return table[dur]
    raise ValueError(f"Unsupported duration: {dur}")


def normalize_meter(meter):
    """将整数或二元组拍号规范化为 (分子, 分母) 元组。"""
    if isinstance(meter, int) and not isinstance(meter, bool):
        num, den = meter, 4
    elif isinstance(meter, (tuple, list)) and len(meter) == 2:
        num, den = int(meter[0]), int(meter[1])
    else:
        raise ValueError(f"Unsupported meter: {meter}")
    if num < 1 or den not in (1, 2, 4, 8, 16, 32):
        raise ValueError(f"Unsupported meter: {num}/{den}")
    return num, den


def meter_quarters(meter):
    """计算指定拍号一小节的总四分音符拍数（精确分数）。"""
    num, den = normalize_meter(meter)
    return Fraction(num * 4, den)


def full_measure_rests(meter):
    """按拍号将整小节休止拆分为合法 GP 时值序列。"""
    num, den = normalize_meter(meter)
    remaining = meter_quarters((num, den))
    if den == 8 and num % 3 == 0 and num >= 6:
        steps = (
            Fraction(3), Fraction(3, 2), Fraction(1),
            Fraction(1, 2), Fraction(1, 4), Fraction(1, 8),
        )
    else:
        steps = (
            Fraction(4), Fraction(3), Fraction(2), Fraction(3, 2),
            Fraction(1), Fraction(3, 4), Fraction(1, 2), Fraction(3, 8),
            Fraction(1, 4), Fraction(1, 8),
        )
    rests = []
    for step in steps:
        while remaining >= step:
            rests.append({"dur": float(step), "notes": []})
            remaining -= step
    if remaining:
        raise ValueError(f"Unsupported measure duration for meter {num}/{den}")
    return rests


def beat_quarters(beat):
    """计算拍的精确四分音符时值（支持连音组比例与装饰音）。"""
    if beat.get("grace"):
        return Fraction(0)
    dur = Fraction(beat["dur"]).limit_denominator(16)
    tuplet = beat.get("tuplet")
    if tuplet:
        num, den = tuplet
        dur *= Fraction(den, num)
    return dur


class Builder:
    def __init__(self, tracks):
        self.tracks = tracks
        lengths = {len(t["measures"]) for t in tracks}
        if len(lengths) != 1 or not all(lengths):
            raise ValueError("No aligned measures found.")
        self.n_meas = lengths.pop()
        self.rhythms = {}
        self.beats = []
        self.notes = []

    def rid(self, dur, tuplet=None):
        r = (*rhythm_of(dur), tuplet)
        if r not in self.rhythms:
            self.rhythms[r] = len(self.rhythms)
        return self.rhythms[r]

    def add_note(self, n, tuning, pm=False):
        pdf_string = n["string"]          # 1 = highest string (top tab line)
        # Guitar Pro stores strings 0-based: String 0 = lowest, String N-1 = 1st.
        n_strings = len(tuning)
        gp_string = n_strings - pdf_string
        if not 0 <= gp_string < n_strings:
            raise ValueError(f"String {pdf_string} out of range for {n_strings}-string tuning.")
        fret = int(n["text"])
        # <Pitches> / tuning order is String 0 -> String N-1 (lowest -> highest)
        open_midi = tuning[gp_string]
        midi = open_midi + fret
        harm_fret = n.get("harmonic_fret")
        harm_shift = _harmonic_semitone_shift(harm_fret) if harm_fret else 0
        if n.get("harmonic_type") == "Natural":
            sounding_midi = open_midi + harm_shift if harm_shift else midi
        else:
            sounding_midi = midi + harm_shift
        step, acc, octv = midi_to_pitch(sounding_midi)
        nid = len(self.notes)
        muted = '         <Property name="Muted"><Enable />\n</Property>\n' if n.get("dead") else ""
        pm = pm or bool(n.get("pm"))
        palm = '         <Property name="PalmMuted"><Enable />\n</Property>\n' if pm else ""
        tie = ""
        if n.get("tie_origin") or n.get("tie_dest"):
            origin = str(bool(n.get("tie_origin"))).lower()
            dest = str(bool(n.get("tie_dest"))).lower()
            tie = f'<Tie origin="{origin}" destination="{dest}" />'
        let_ring = '<LetRing />' if n.get("let_ring") else ""
        effects = ""
        if "bend" in n:
            origin, middle, destination = n["bend"]
            effects += '<Property name="Bended"><Enable /></Property>'
            for field, value in (("OriginOffset", 0), ("OriginValue", origin), ("MiddleOffset1", 50),
                                 ("MiddleOffset2", 50), ("MiddleValue", middle),
                                 ("DestinationOffset", 100), ("DestinationValue", destination)):
                effects += f'<Property name="Bend{field}"><Float>{value:.6f}</Float></Property>'
        if n.get("slide"):
            effects += f'<Property name="Slide"><Flags>{n["slide"]}</Flags></Property>'
        if n.get("harmonic_type") == "Natural":
            effects += ('<Property name="Harmonic"><Enable /></Property>'
                     '<Property name="HarmonicType"><HType>Natural</HType></Property>'
                     f'<Property name="HarmonicFret"><HFret>{n["harmonic_fret"]:.6f}</HFret></Property>')
        elif n.get("harmonic_fret"):
            effects += ('<Property name="Harmonic"><Enable /></Property>'
                     '<Property name="HarmonicType"><HType>Artificial</HType></Property>'
                     f'<Property name="HarmonicFret"><HFret>{n["harmonic_fret"]:.6f}</HFret></Property>')
        if n.get("hopo_origin"):
            effects += '         <Property name="HopoOrigin"><Enable />\n</Property>\n'
        if n.get("hopo_dest"):
            effects += '         <Property name="HopoDestination"><Enable />\n</Property>\n'
        self.notes.append(
            '        <Note id="%d">\n' % nid
            + tie + let_ring + ('<Vibrato>Slight</Vibrato>' if n.get("vibrato") else '') +
            ('<Accent>1</Accent>' if n.get("staccato") else '') +
            '         <InstrumentArticulation>0</InstrumentArticulation>\n'
            '         <Properties>\n'
            '          <Property name="ConcertPitch"><Pitch><Step>%s</Step><Accidental>%s</Accidental><Octave>%d</Octave></Pitch></Property>'
            '<Property name="Fret">\n<Fret>%d</Fret>\n</Property>%s%s%s'
            '<Property name="Midi">\n<Number>%d</Number>\n</Property>\n'
            '          <Property name="String">\n<String>%d</String>\n</Property>\n'
            '          <Property name="TransposedPitch"><Pitch><Step>%s</Step><Accidental>%s</Accidental><Octave>%d</Octave></Pitch></Property>'
            '</Properties>\n        </Note>\n'
            % (step, acc, octv, fret, muted, effects, palm, midi, gp_string, step, acc, octv + 1)
        )
        return nid

    def build(self):
        n = self.n_meas
        nt = len(self.tracks)
        masterbars = []
        bars = []
        voices = []
        for m in range(n):
            bids = []
            num, den = normalize_meter(self.tracks[0]["measures"][m].get("meter", (4, 4)))
            expected = meter_quarters((num, den))
            for t in range(nt):
                bar_id = m * nt + t
                voice_id = bar_id
                measure = self.tracks[t]["measures"][m]
                if sum((beat_quarters(b) for b in measure["beats"]), Fraction(0)) != expected:
                    raise ValueError(f"Track {t + 1}, measure {m + 1}: expected {float(expected):g} beats.")
                tuning = self.tracks[t]["tuning"]
                beat_ids = []
                for b in measure["beats"]:
                    bid = len(self.beats)
                    pm = bool(b.get("pm"))
                    note_ids = [self.add_note(nn, tuning, pm) for nn in b["notes"]]
                    r = self.rid(b["dur"], b.get("tuplet"))
                    xml = ('        <Beat id="%d">\n<Dynamic>MF</Dynamic>\n'
                           '<Rhythm ref="%d" />\n'
                           '<TransposedPitchStemOrientation>Undefined</TransposedPitchStemOrientation>\n'
                           '<ConcertPitchStemOrientation>Undefined</ConcertPitchStemOrientation>\n'
                           % (bid, r))
                    if note_ids:
                        xml += "<Notes>%s</Notes>\n" % " ".join(str(i) for i in note_ids)
                    if b.get("grace"):
                        xml += "<GraceNotes>BeforeBeat</GraceNotes>\n"
                    if b.get("chord_text"):
                        xml += f'<FreeText>{escape(b["chord_text"])}</FreeText>\n'
                    xml += "        </Beat>\n"
                    self.beats.append(xml)
                    beat_ids.append(bid)
                voices.append('        <Voice id="%d">\n<Beats>%s</Beats>\n</Voice>\n'
                              % (voice_id, " ".join(str(x) for x in beat_ids)))
                clef = self.tracks[t].get("clef", "G2")
                bars.append('        <Bar id="%d">\n<Clef>%s</Clef>\n<Voices>%d -1 -1 -1</Voices>\n</Bar>\n'
                            % (bar_id, clef, voice_id))
                bids.append(bar_id)
            section = self.tracks[0]["measures"][m].get("section")
            section_xml = f"<Section><Letter>{escape(section)}</Letter><Text /></Section>\n" if section else ""
            triplet_feel = self.tracks[0]["measures"][m].get("triplet_feel")
            triplet_feel_xml = f"<TripletFeel>{escape(triplet_feel)}</TripletFeel>\n" if triplet_feel else ""
            raw_key = int(self.tracks[0]["measures"][m].get("key_sig", 0) or 0)
            key_sig = max(-7, min(7, raw_key))
            transpose_as = "Flats" if key_sig < 0 else "Sharps"
            masterbars.append(
                '        <MasterBar>\n<Key>\n<AccidentalCount>%d</AccidentalCount>\n<Mode>Major</Mode>\n'
                '<TransposeAs>%s</TransposeAs>\n</Key>\n<Time>%d/%d</Time>\n%s%s<Bars>%s</Bars>\n</MasterBar>\n'
                % (key_sig, transpose_as, num, den, triplet_feel_xml, section_xml, " ".join(str(b) for b in bids)))
        rhythms = []
        for (notevalue, dot, tuplet), rid in sorted(self.rhythms.items(), key=lambda kv: kv[1]):
            extra = ""
            if dot:
                extra += f'<AugmentationDot count="{dot}" />\n'
            if tuplet:
                extra += f'<PrimaryTuplet num="{tuplet[0]}" den="{tuplet[1]}" />\n'
            rhythms.append(
                f'        <Rhythm id="{rid}">\n<NoteValue>{notevalue}</NoteValue>\n{extra}</Rhythm>\n'
            )
        return dict(masterbars="".join(masterbars), bars="".join(bars),
                    voices="".join(voices), beats="".join(self.beats),
                    notes="".join(self.notes), rhythms="".join(rhythms))

