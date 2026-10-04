"""그림 부품 — 인물(표정 15가지) · 배경 6곳 · 작은 아이콘. 모두 tutorkit 자체 선화(SVG)다.

인물 SVG에는 표정이 전부 들어 있고(class="f f-<표정>"), video.js가 시각에 맞는 표정 하나만 보인다.
색은 인쇄물·영상과 같은 먹색 선 + 연한 면 + 강조색(노랑·살구) 몇 가지만 쓴다.
"""

from __future__ import annotations

from markupsafe import Markup

INK = "#161616"
SKIN = "#FFF4E8"
SHIRT = {"yellow": "#FFD84D", "blush": "#FFC8B4", "blue": "#BFD9F2", "green": "#CFE6C0", "gray": "#D9D8D2"}
HAIR = {"boy": "#3B3B3B", "girl": "#3B3B3B", "man": "#2E2E2E", "woman": "#5A4636", "grandpa": "#BDBDBD",
        "grandma": "#C9C9C9"}
FEELINGS = ("normal", "happy", "sad", "angry", "surprised", "nervous", "relieved", "excited", "worried", "proud",
            "embarrassed", "disappointed", "grateful", "confused", "bored")
FEELING_KO = {"normal": "보통", "happy": "기쁨", "sad": "슬픔", "angry": "화남", "surprised": "놀람",
              "nervous": "긴장", "relieved": "안도", "excited": "신남", "worried": "걱정", "proud": "뿌듯함",
              "embarrassed": "당황", "disappointed": "실망", "grateful": "고마움", "confused": "혼란",
              "bored": "지루함"}

_S = f'stroke="{INK}" stroke-linecap="round" stroke-linejoin="round" fill="none"'


# ---------------------------------------------------------------------------
# 표정 — 눈 · 눈썹 · 입 · 덧붙임
# ---------------------------------------------------------------------------
def _eyes(kind: str) -> str:
    L, R, y = 80, 120, 112
    if kind == "dot":
        return (f'<circle cx="{L}" cy="{y}" r="6.5" fill="{INK}"/><circle cx="{R}" cy="{y}" r="6.5" fill="{INK}"/>'
                f'<circle cx="{L + 2}" cy="{y - 2.5}" r="2" fill="#fff"/><circle cx="{R + 2}" cy="{y - 2.5}" r="2" fill="#fff"/>')
    if kind == "happy":       # ^ ^
        return f'<path d="M{L - 8} {y + 3} Q{L} {y - 8} {L + 8} {y + 3} M{R - 8} {y + 3} Q{R} {y - 8} {R + 8} {y + 3}" {_S} stroke-width="5"/>'
    if kind == "calm":        # 편안히 감은 눈 (아래로 굽은 선)
        return f'<path d="M{L - 8} {y} Q{L} {y + 7} {L + 8} {y} M{R - 8} {y} Q{R} {y + 7} {R + 8} {y}" {_S} stroke-width="5"/>'
    if kind == "wide":
        return (f'<circle cx="{L}" cy="{y}" r="10" fill="#fff" stroke="{INK}" stroke-width="4"/>'
                f'<circle cx="{R}" cy="{y}" r="10" fill="#fff" stroke="{INK}" stroke-width="4"/>'
                f'<circle cx="{L}" cy="{y}" r="4.5" fill="{INK}"/><circle cx="{R}" cy="{y}" r="4.5" fill="{INK}"/>')
    if kind == "half":        # 반쯤 감은 눈
        return (f'<path d="M{L - 9} {y - 1} H{L + 9} M{R - 9} {y - 1} H{R + 9}" {_S} stroke-width="5"/>'
                f'<path d="M{L - 6} {y + 1} Q{L} {y + 7} {L + 6} {y + 1} Z M{R - 6} {y + 1} Q{R} {y + 7} {R + 6} {y + 1} Z" '
                f'fill="{INK}"/>')
    if kind == "star":
        star = "M0 -9 L2.6 -2.6 L9 0 L2.6 2.6 L0 9 L-2.6 2.6 L-9 0 L-2.6 -2.6 Z"
        return (f'<path transform="translate({L} {y})" d="{star}" fill="{INK}"/>'
                f'<path transform="translate({R} {y})" d="{star}" fill="{INK}"/>')
    return ""


def _brows(kind: str) -> str:
    L, R, y = 80, 120, 92
    d = {
        "sad": f"M{L - 11} {y + 2} L{L + 9} {y - 4} M{R - 9} {y - 4} L{R + 11} {y + 2}",
        "angry": f"M{L - 11} {y - 6} L{L + 9} {y + 3} M{R - 9} {y + 3} L{R + 11} {y - 6}",
        "worried": f"M{L - 11} {y - 1} Q{L} {y - 9} {L + 9} {y - 9} M{R - 9} {y - 9} Q{R} {y - 9} {R + 11} {y - 1}",
        "up": f"M{L - 10} {y - 6} Q{L} {y - 13} {L + 10} {y - 6} M{R - 10} {y - 6} Q{R} {y - 13} {R + 10} {y - 6}",
        "one": f"M{L - 10} {y - 1} L{L + 9} {y - 1} M{R - 10} {y - 4} Q{R} {y - 14} {R + 11} {y - 7}",
    }.get(kind)
    return f'<path d="{d}" {_S} stroke-width="4.5"/>' if d else ""


def _mouth(kind: str) -> str:
    y = 140
    if kind == "smile":
        return f'<path d="M90 {y} Q100 {y + 9} 110 {y}" {_S} stroke-width="4.5"/>'
    if kind == "big":
        return (f'<path d="M86 {y - 3} Q100 {y + 20} 114 {y - 3} Z" fill="{INK}" stroke="{INK}" stroke-width="3" '
                f'stroke-linejoin="round"/><path d="M93 {y + 7} Q100 {y + 13} 107 {y + 7} Q100 {y + 3} 93 {y + 7} Z" fill="#FF8F7E"/>')
    if kind == "frown":
        return f'<path d="M90 {y + 6} Q100 {y - 4} 110 {y + 6}" {_S} stroke-width="4.5"/>'
    if kind == "o":
        return f'<ellipse cx="100" cy="{y + 2}" rx="6" ry="7.5" fill="{INK}"/>'
    if kind == "wavy":
        return f'<path d="M86 {y + 2} Q90.5 {y - 3} 95 {y + 2} T104 {y + 2} T113 {y + 2}" {_S} stroke-width="4"/>'
    if kind == "flat":
        return f'<path d="M91 {y + 2} H109" {_S} stroke-width="4.5"/>'
    if kind == "side":
        return f'<path d="M92 {y + 3} Q101 {y + 1} 110 {y - 3}" {_S} stroke-width="4.5"/>'
    if kind == "soft":
        return f'<path d="M92 {y} Q100 {y + 6} 108 {y}" {_S} stroke-width="4"/>'
    return ""


def _extra(kind: str) -> str:
    if kind == "tear":
        return f'<path d="M73 124 Q69 134 73 138 Q77 134 73 124 Z" fill="#BFE0F5" stroke="{INK}" stroke-width="2.5"/>'
    if kind == "sweat":
        return f'<path d="M152 82 Q145 96 152 101 Q159 96 152 82 Z" fill="#E4F2FB" stroke="{INK}" stroke-width="3"/>'
    if kind == "blush":
        return ('<ellipse cx="70" cy="128" rx="9" ry="5" fill="#FFC8B4"/>'
                '<ellipse cx="130" cy="128" rx="9" ry="5" fill="#FFC8B4"/>')
    if kind == "lines":       # 당황 — 볼에 빗금
        return f'<path d="M64 124 L70 132 M71 122 L77 130 M123 122 L129 130 M130 124 L136 132" {_S} stroke-width="2.5"/>'
    if kind == "anger":
        return (f'<path d="M140 64 Q148 70 146 78 M150 60 Q156 70 162 66 M144 82 Q152 80 158 88" {_S} '
                f'stroke-width="3.5"/>')
    if kind == "sparkle":
        s = "M0 -11 L3 -3 L11 0 L3 3 L0 11 L-3 3 L-11 0 L-3 -3 Z"
        return (f'<path transform="translate(158 70)" d="{s}" fill="#FFD84D" stroke="{INK}" stroke-width="2"/>'
                f'<path transform="translate(44 78) scale(.7)" d="{s}" fill="#FFD84D" stroke="{INK}" stroke-width="2"/>')
    if kind == "question":
        return (f'<path d="M150 52 Q150 40 160 40 Q170 40 170 50 Q170 57 162 60 Q160 61 160 67" {_S} stroke-width="4"/>'
                f'<circle cx="160" cy="75" r="2.8" fill="{INK}"/>')
    if kind == "puff":        # 안도의 한숨
        return f'<path d="M118 150 Q128 146 132 152 Q140 148 144 156" {_S} stroke-width="3" opacity=".7"/>'
    return ""


FACE = {   # 표정 → (눈, 눈썹, 입, 덧붙임들)
    "normal": ("dot", "", "smile", ("blush",)),
    "happy": ("happy", "", "big", ("blush",)),
    "sad": ("dot", "sad", "frown", ("tear",)),
    "angry": ("dot", "angry", "frown", ("anger",)),
    "surprised": ("wide", "up", "o", ()),
    "nervous": ("dot", "worried", "wavy", ("sweat",)),
    "relieved": ("calm", "", "soft", ("blush", "puff")),
    "excited": ("star", "up", "big", ("sparkle", "blush")),
    "worried": ("dot", "worried", "frown", ("sweat",)),
    "proud": ("happy", "", "smile", ("blush", "sparkle")),
    "embarrassed": ("dot", "worried", "wavy", ("lines", "sweat")),
    "disappointed": ("half", "sad", "frown", ()),
    "grateful": ("happy", "", "soft", ("blush",)),
    "confused": ("dot", "one", "side", ("question",)),
    "bored": ("half", "", "flat", ()),
}


def face_svg(feeling: str) -> str:
    eyes, brows, mouth, extras = FACE[feeling]
    return _eyes(eyes) + _brows(brows) + _mouth(mouth) + "".join(_extra(x) for x in extras)


# ---------------------------------------------------------------------------
# 인물
# ---------------------------------------------------------------------------
def _hair(look: str) -> tuple[str, str]:
    """(머리 뒤에 그릴 것, 머리 위에 그릴 것)."""
    c = HAIR[look]
    st = f'stroke="{INK}" stroke-width="5" stroke-linejoin="round"'
    if look == "boy":
        return "", f'<path d="M40 108 Q38 50 100 46 Q162 50 160 108 Q150 80 120 76 Q96 88 66 80 Q48 88 40 108 Z" fill="{c}" {st}/>'
    if look == "man":
        return "", (f'<path d="M40 104 Q40 46 100 44 Q160 46 160 104 Q152 76 100 72 Q56 74 40 104 Z" fill="{c}" {st}/>'
                    f'<path d="M58 70 Q90 64 118 60" stroke="#555" stroke-width="3" fill="none"/>')
    if look == "girl":
        back = f'<path d="M150 92 Q186 104 176 160 Q170 182 160 196 Q170 150 146 120 Z" fill="{c}" {st}/>'
        top = (f'<path d="M38 116 Q34 46 100 44 Q166 46 162 116 Q150 78 112 72 Q100 92 70 88 Q50 92 38 116 Z" '
               f'fill="{c}" {st}/><circle cx="152" cy="92" r="8" fill="#FFD84D" stroke="{INK}" stroke-width="3.5"/>')
        return back, top
    if look == "woman":
        back = f'<path d="M36 100 Q24 170 46 206 L154 206 Q176 170 164 100 Z" fill="{c}" {st}/>'
        top = f'<path d="M38 112 Q36 44 100 42 Q164 44 162 112 Q142 70 100 70 Q62 72 38 112 Z" fill="{c}" {st}/>'
        return back, top
    if look == "grandpa":
        top = (f'<path d="M40 112 Q36 84 52 72 Q50 96 58 104 Z M160 112 Q164 84 148 72 Q150 96 142 104 Z" '
               f'fill="{c}" {st}/>')
        return "", top
    if look == "grandma":
        back = f'<circle cx="100" cy="44" r="26" fill="{c}" stroke="{INK}" stroke-width="5"/>'
        top = f'<path d="M40 110 Q38 52 100 50 Q162 52 160 110 Q146 76 100 74 Q54 76 40 110 Z" fill="{c}" {st}/>'
        return back, top
    return "", ""


def _glasses(look: str) -> str:
    if look not in ("grandpa", "grandma"):
        return ""
    return (f'<g {_S} stroke-width="3.5"><circle cx="80" cy="112" r="14"/><circle cx="120" cy="112" r="14"/>'
            '<path d="M94 112 H106"/></g>')


def person_svg(look: str = "boy", color: str = "yellow") -> Markup:
    """인물 한 명 — 표정 15가지가 모두 들어 있다 (class f-<표정>, 처음엔 숨김)."""
    shirt = SHIRT.get(color, SHIRT["yellow"])
    back, top = _hair(look)
    tall = look in ("man", "woman", "grandpa", "grandma")
    tie = (f'<path d="M100 186 L92 200 L100 236 L108 200 Z" fill="{INK}"/>' if look == "man" else "")
    faces = "".join(f'<g class="f f-{f}" display="none">{face_svg(f)}</g>' for f in FEELINGS)
    blink = (f'<g class="f-blink" display="none"><path d="M70 113 Q80 117 90 113 M110 113 Q120 117 130 113" '
             f'{_S} stroke-width="4.5"/></g>')
    mustache = (f'<path d="M86 132 Q100 124 114 132 Q100 136 86 132 Z" fill="#BDBDBD" stroke="{INK}" stroke-width="2.5"/>'
                if look == "grandpa" else "")
    svg = f"""<svg class="person{' tall' if tall else ''}" viewBox="0 0 200 360" overflow="visible">
<ellipse class="p-shadow" cx="100" cy="352" rx="52" ry="8" fill="{INK}" fill-opacity=".1"/>
<g class="p-body">
<g stroke="{INK}" stroke-width="9" stroke-linecap="round" fill="none"><path d="M84 290 L80 344"/><path d="M116 290 L120 344"/></g>
<g class="p-arm-l"><path d="M62 200 Q44 230 42 268" stroke="{INK}" stroke-width="9" stroke-linecap="round" fill="none"/>
<circle cx="42" cy="272" r="9" fill="{SKIN}" stroke="{INK}" stroke-width="4.5"/></g>
<g class="p-arm-r"><path d="M138 200 Q156 230 158 268" stroke="{INK}" stroke-width="9" stroke-linecap="round" fill="none"/>
<circle cx="158" cy="272" r="9" fill="{SKIN}" stroke="{INK}" stroke-width="4.5"/></g>
<rect x="56" y="176" width="88" height="122" rx="32" fill="{shirt}" stroke="{INK}" stroke-width="6"/>{tie}
<g class="p-head">{back}<circle cx="100" cy="110" r="62" fill="{SKIN}" stroke="{INK}" stroke-width="6"/>{top}
{faces}{blink}{_glasses(look)}{mustache}</g>
</g>
</svg>"""
    return Markup(svg)


# ---------------------------------------------------------------------------
# 배경 (1620×560, 바닥선 y=470)
# ---------------------------------------------------------------------------
_FLOOR = f'<rect x="0" y="470" width="1620" height="90" fill="#EFEDE4"/><path d="M0 470 H1620" stroke="{INK}" stroke-width="4"/>'


def place_svg(place: str) -> Markup:
    st = f'stroke="{INK}" stroke-width="4" stroke-linejoin="round" stroke-linecap="round"'
    if place == "stage":
        body = (f'<rect x="0" y="0" width="1620" height="470" fill="#F6F1E6"/>'
                f'<path d="M560 0 L420 470 L1200 470 L1060 0 Z" fill="#FFF3C4" opacity=".55"/>'
                f'<path d="M0 0 H300 Q250 160 300 470 H0 Z" fill="#E9DCC3" {st}/>'
                f'<path d="M1620 0 H1320 Q1370 160 1320 470 H1620 Z" fill="#E9DCC3" {st}/>'
                f'<path d="M80 0 Q60 230 90 470 M180 0 Q160 230 190 470 M1540 0 Q1560 230 1530 470 M1440 0 Q1460 230 1430 470" '
                f'stroke="#C9B896" stroke-width="3" fill="none"/>'
                f'<path d="M0 0 H1620 V54 Q1500 96 1380 54 Q1260 96 1140 54 Q1020 96 900 54 Q780 96 660 54 Q540 96 420 54 '
                f'Q300 96 180 54 Q90 92 0 54 Z" fill="#E2D2B2" {st}/>'
                f'<rect x="0" y="470" width="1620" height="90" fill="#E9DFC9"/>'
                f'<path d="M0 470 H1620 M0 510 H1620" stroke="{INK}" stroke-width="3"/>')
    elif place == "classroom":
        body = (f'<rect x="0" y="0" width="1620" height="470" fill="#F4F1E8"/>'
                f'<rect x="420" y="70" width="780" height="300" rx="14" fill="#3C4A40" {st}/>'
                f'<rect x="420" y="370" width="780" height="18" fill="#C8B48E" {st}/>'
                f'<path d="M480 140 Q560 120 640 150 M480 200 H760 M480 250 H700" stroke="#F4F1E8" stroke-width="5" '
                f'fill="none" opacity=".8" stroke-linecap="round"/>'
                f'<rect x="110" y="90" width="220" height="250" rx="10" fill="#EAF2F6" {st}/>'
                f'<path d="M220 90 V340 M110 215 H330" {st}/>'
                f'<rect x="1300" y="96" width="200" height="140" rx="10" fill="#fff" {st}/>'
                f'<circle cx="1400" cy="166" r="44" fill="#fff" {st}/><path d="M1400 166 V136 M1400 166 L1422 178" {st}/>')
    elif place == "home":
        body = (f'<rect x="0" y="0" width="1620" height="470" fill="#F7F0E6"/>'
                f'<rect x="640" y="80" width="340" height="250" rx="10" fill="#EAF2F6" {st}/>'
                f'<path d="M810 80 V330 M640 205 H980" {st}/>'
                f'<path d="M600 70 Q640 200 610 340 L680 340 Q650 200 690 70 Z M1020 70 Q980 200 1010 340 L940 340 '
                f'Q970 200 930 70 Z" fill="#FFC8B4" {st}/>'
                f'<rect x="150" y="320" width="380" height="110" rx="30" fill="#D9D8D2" {st}/>'
                f'<rect x="170" y="280" width="340" height="70" rx="26" fill="#E6E5DF" {st}/>'
                f'<path d="M1300 470 V260 M1250 260 H1350 L1320 190 H1280 Z" fill="#FFD84D" {st}/>')
    elif place == "street":
        body = (f'<rect x="0" y="0" width="1620" height="470" fill="#F2F4F5"/>'
                f'<rect x="60" y="150" width="260" height="320" fill="#E3E1DA" {st}/>'
                f'<rect x="360" y="70" width="220" height="400" fill="#ECEAE3" {st}/>'
                f'<rect x="1080" y="120" width="250" height="350" fill="#E3E1DA" {st}/>'
                f'<rect x="1370" y="200" width="200" height="270" fill="#ECEAE3" {st}/>'
                + "".join(f'<rect x="{x}" y="{y}" width="40" height="50" fill="#fff" {st}/>'
                          for x in (100, 220, 400, 500, 1120, 1240, 1410, 1500) for y in (200, 290))
                + f'<path d="M820 470 V200 Q820 170 850 170 H890" {st} fill="none"/>'
                f'<rect x="880" y="160" width="40" height="26" rx="8" fill="#FFD84D" {st}/>')
        body += "".join(f'<rect x="{x}" y="500" width="90" height="30" fill="#fff" stroke="{INK}" stroke-width="3"/>'
                        for x in range(560, 1100, 140))
    elif place == "park":
        body = (f'<rect x="0" y="0" width="1620" height="470" fill="#F1F6EC"/>'
                f'<circle cx="1440" cy="110" r="56" fill="#FFE58A" {st}/>'
                f'<path d="M260 470 V300" stroke="{INK}" stroke-width="14"/><circle cx="260" cy="250" r="110" fill="#CFE6C0" {st}/>'
                f'<path d="M1240 470 V320" stroke="{INK}" stroke-width="12"/><circle cx="1240" cy="280" r="90" fill="#CFE6C0" {st}/>'
                f'<rect x="640" y="380" width="340" height="24" rx="6" fill="#E9D9BF" {st}/>'
                f'<path d="M670 404 V470 M950 404 V470 M650 360 H970" {st}/>')
    elif place == "night":
        body = ('<rect x="0" y="0" width="1620" height="470" fill="#3A4254"/>'
                '<circle cx="1380" cy="120" r="54" fill="#FFF1B8" stroke="#FFF1B8" stroke-width="2"/>'
                '<circle cx="1405" cy="105" r="50" fill="#3A4254"/>'
                + "".join(f'<path transform="translate({x} {y})" d="M0 -8 L2 -2 L8 0 L2 2 L0 8 L-2 2 L-8 0 L-2 -2 Z" '
                          f'fill="#FFE58A"/>' for x, y in ((200, 90), (420, 160), (640, 70), (880, 140), (1100, 80),
                                                           (300, 260), (1000, 250)))
                + '<rect x="0" y="470" width="1620" height="90" fill="#2E3443"/>'
                '<path d="M0 470 H1620" stroke="#161616" stroke-width="4"/>')
        return Markup(f'<svg class="place" viewBox="0 0 1620 560" preserveAspectRatio="xMidYMid slice">{body}</svg>')
    else:
        body = '<rect x="0" y="0" width="1620" height="470" fill="#F4F2EC"/>'
    floor = "" if place == "stage" else _FLOOR
    return Markup(f'<svg class="place" viewBox="0 0 1620 560" preserveAspectRatio="xMidYMid slice">{body}{floor}</svg>')


# ---------------------------------------------------------------------------
# 아이콘 (64×64)
# ---------------------------------------------------------------------------
def icon_svg(name: str) -> Markup:
    st = f'stroke="{INK}" stroke-width="4" stroke-linejoin="round" stroke-linecap="round"'
    shapes = {
        "brain": (f'<path d="M30 12 Q18 10 14 20 Q6 24 9 34 Q5 44 14 50 Q18 58 30 54 Z" fill="#FFC8B4" {st}/>'
                  f'<path d="M34 12 Q46 10 50 20 Q58 24 55 34 Q59 44 50 50 Q46 58 34 54 Z" fill="#FFC8B4" {st}/>'
                  f'<path d="M18 28 Q24 26 26 32 M44 26 Q40 30 46 36 M20 42 Q26 40 28 46" {st} fill="none"/>'),
        "book": (f'<path d="M8 14 Q20 10 32 16 V54 Q20 48 8 52 Z" fill="#fff" {st}/>'
                 f'<path d="M56 14 Q44 10 32 16 V54 Q44 48 56 52 Z" fill="#FFD84D" {st}/>'),
        "star": f'<path d="M32 6 L39 24 L58 25 L43 37 L48 56 L32 45 L16 56 L21 37 L6 25 L25 24 Z" fill="#FFD84D" {st}/>',
        "bulb": (f'<path d="M32 6 Q50 6 50 26 Q50 36 40 44 V50 H24 V44 Q14 36 14 26 Q14 6 32 6 Z" fill="#FFF1B8" {st}/>'
                 f'<path d="M24 56 H40 M27 61 H37" {st}/>'),
        "clock": f'<circle cx="32" cy="32" r="24" fill="#fff" {st}/><path d="M32 32 V18 M32 32 L42 38" {st}/>',
        "person": (f'<circle cx="32" cy="20" r="11" fill="#FFF4E8" {st}/>'
                   f'<path d="M12 58 Q12 36 32 36 Q52 36 52 58 Z" fill="#BFD9F2" {st}/>'),
        "heart": f'<path d="M32 54 Q8 38 8 22 Q8 10 20 10 Q28 10 32 18 Q36 10 44 10 Q56 10 56 22 Q56 38 32 54 Z" fill="#FFC8B4" {st}/>',
        "filter": (f'<path d="M6 10 H58 L38 34 V54 L26 48 V34 Z" fill="#FFF1B8" {st}/>'),
        "check": f'<path d="M12 34 L26 48 L52 16" {st} fill="none" stroke-width="7"/>',
        "crown": f'<path d="M8 50 L12 18 L24 34 L32 12 L40 34 L52 18 L56 50 Z" fill="#FFD84D" {st}/>',
    }
    body = shapes.get(name, shapes["star"])
    return Markup(f'<svg class="ic-{name}" viewBox="0 0 64 64" overflow="visible">{body}</svg>')
