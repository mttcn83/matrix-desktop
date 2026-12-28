"""Render Pico Scribe Song timing results without writing any files."""

from .sync import _TAG


def ass_clock(cs):
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def ass_text(s):
    # Literal lyric text must never introduce subtitle override tags or escapes.
    return (
        s.replace("\\", "＼").replace("{", "｛").replace("}", "｝").replace("\x00", "")
    )


HEADER = """[Script Info]
Title: Pico Scribe Song
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Lyric,DejaVu Sans,46,&H0061FFE3,&H00FFFFFF,&H00150F08,&H88000000,-1,0,0,0,100,100,0,0,1,2,0,2,65,65,50,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def render(result):
    lines, karaoke = [], [HEADER]
    for i, line in enumerate(result["lines"]):
        begin = round(line["start"] * 100)
        finish = round(line["end"] * 100)
        visible = _TAG.sub("", line["text"]).strip()
        lines.append(
            f"[{begin // 6000:02}:{begin // 100 % 60:02}.{begin % 100:02}]{visible}\n"
        )
        words = result["words"][slice(*line["words"])]
        chars = result["letters"][words[0]["letters"][0] : words[-1]["letters"][1]]
        content = []
        cursor, index = begin, 0
        for c in chars:
            a, b = round(c["start"] * 100), round(c["end"] * 100)
            j = c["index"] - line["index"]
            between = _TAG.sub("", line["text"][index:j])
            if a > cursor:
                content.append(r"{\k" + str(a - cursor) + "}\u200b")
            content.append(
                r"{\kf" + str(max(1, b - a)) + "}" + ass_text(between + c["char"])
            )
            cursor, index = b, j + 1
        content.append(ass_text(_TAG.sub("", line["text"][index:])))
        # Keep the completed line legible for a short hold, never over the next line.
        next_time = (
            result["lines"][i + 1]["start"]
            if i + 1 < len(result["lines"])
            else result["duration"]
        )
        end = max(finish, min(finish + 45, round(next_time * 100)))
        karaoke.append(
            f"Dialogue: 0,{ass_clock(begin)},{ass_clock(end)},Lyric,,0,0,0,,{''.join(content)}\n"
        )
    return "".join(lines), "".join(karaoke)
