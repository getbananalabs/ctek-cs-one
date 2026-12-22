"""Draw the icon and the README illustrations, each for light and dark mode.

Usage: python dev/draw_images.py
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / "docs" / "images"
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"

THEMES = {
    "light": {
        "bg0": "#f7fafc",
        "bg1": "#eaf3f3",
        "card": "#ffffff",
        "line": "#d5dee6",
        "text": "#0f1c2b",
        "soft": "#4c5d70",
        "volt": "#0b8f6a",
        "amp": "#c2650a",
        "live": "#0b8f6a",
        "poll": "#2f6fd6",
        "quiet": "#c03a4b",
        "glow": "0.10",
    },
    "dark": {
        "bg0": "#0c1420",
        "bg1": "#0d2229",
        "card": "#152030",
        "line": "#2a3a4d",
        "text": "#eef4f8",
        "soft": "#a3b4c5",
        "volt": "#3ddba4",
        "amp": "#ffb454",
        "live": "#3ddba4",
        "poll": "#7fb0ff",
        "quiet": "#ff8593",
        "glow": "0.22",
    },
}

type Theme = dict[str, str]


def icon_shapes() -> str:
    """Return the icon on a 256 by 256 grid."""
    return """
<defs>
  <linearGradient id="ib" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#12454a"/><stop offset="1" stop-color="#0b1a2a"/>
  </linearGradient>
  <linearGradient id="if" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#5cf0bd"/><stop offset="1" stop-color="#1fb485"/>
  </linearGradient>
  <clipPath id="ic"><rect x="55" y="95" width="146" height="98" rx="11"/></clipPath>
</defs>
<rect width="256" height="256" rx="58" fill="url(#ib)"/>
<rect x="70" y="61" width="30" height="24" rx="6" fill="#eef8f5"/>
<rect x="156" y="61" width="30" height="24" rx="6" fill="#eef8f5"/>
<rect x="44" y="84" width="168" height="120" rx="21" fill="none" stroke="#eef8f5" stroke-width="12"/>
<g clip-path="url(#ic)">
  <path d="M55 176 C92 170 108 124 146 119 C168 116 184 116 201 116 V193 H55Z" fill="url(#if)"/>
</g>
<path d="M136 100 L101 150 H124 L117 188 L156 135 H131 Z" fill="#ffffff" stroke="#0d2a33" stroke-width="7" stroke-linejoin="round" paint-order="stroke"/>
"""


def document(width: int, height: int, title: str, body: str, theme: Theme) -> str:
    """Wrap shapes in a document with a background and shared styles."""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="{title}">
<title>{title}</title>
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{theme["bg0"]}"/><stop offset="1" stop-color="{theme["bg1"]}"/></linearGradient>
  <linearGradient id="va" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{theme["volt"]}" stop-opacity="0.28"/><stop offset="1" stop-color="{theme["volt"]}" stop-opacity="0"/></linearGradient>
</defs>
<style>
  text {{ font-family: {FONT}; fill: {theme["text"]}; }}
  .soft {{ fill: {theme["soft"]}; }}
  .flow {{ stroke-dasharray: 2 12; stroke-linecap: round; animation: flow 1.1s linear infinite; }}
  .slow {{ animation-duration: 3.2s; }}
  @keyframes flow {{ to {{ stroke-dashoffset: -14; }} }}
  .pulse {{ animation: pulse 2.4s ease-in-out infinite; }}
  @keyframes pulse {{ 50% {{ opacity: 0.25; }} }}
  @media (prefers-reduced-motion: reduce) {{ .flow, .pulse {{ animation: none; }} }}
</style>
<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="28" fill="url(#bg)" stroke="{theme["line"]}"/>
{body}
</svg>
"""


def label(  # noqa: PLR0917
    x: float,
    y: float,
    text: str,
    size: int = 20,
    weight: int = 400,
    css: str = "",
    anchor: str = "start",
    fill: str = "",
) -> str:
    """Return a line of text."""
    color = f' style="fill:{fill}"' if fill else ""
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}"'
        f' class="{css}" text-anchor="{anchor}"{color}>{text}</text>'
    )


def card(x: float, y: float, w: float, h: float, theme: Theme) -> str:
    """Return a card."""
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="20"'
        f' fill="{theme["card"]}" stroke="{theme["line"]}" stroke-width="1.5"/>'
    )


# One charge as time, voltage and current. The shape follows recorded charges.
CHARGE = [
    (0, 12.75, 0.0),
    (3, 12.8, 0.0),
    (3.5, 13.05, 7.65),
    (12, 13.2, 7.55),
    (24, 13.42, 7.45),
    (34, 13.7, 7.3),
    (40, 14.0, 7.15),
    (40.8, 13.5, 0.0),
    (42.2, 13.45, 0.0),
    (43, 14.12, 6.0),
    (48, 14.15, 4.4),
    (55, 14.16, 2.9),
    (64, 14.17, 1.8),
    (76, 14.18, 1.0),
    (77, 13.65, 0.2),
    (100, 13.6, 0.12),
]


def curve(column: int, box: tuple[float, ...], low: float, high: float) -> list[str]:
    """Return the points of a curve inside a box."""
    x, y, w, h = box
    return [
        f"{x + w * row[0] / 100:.1f} {y + h * (1 - (row[column] - low) / (high - low)):.1f}"
        for row in CHARGE
    ]


def chart(box: tuple[float, ...], theme: Theme, width: float = 4) -> str:
    """Return the voltage and current curves."""
    x, y, w, h = box
    volts = curve(1, box, 12.4, 14.5)
    amps = curve(2, box, -0.6, 15)
    return f"""
<path d="M{" L".join(volts)} L{x + w} {y + h} L{x} {y + h}Z" fill="url(#va)"/>
<path d="M{" L".join(amps)}" fill="none" stroke="{theme["amp"]}" stroke-width="{width - 1}" stroke-linejoin="round" stroke-linecap="round"/>
<path d="M{" L".join(volts)}" fill="none" stroke="{theme["volt"]}" stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"/>
"""


def hero(theme: Theme) -> str:
    """Draw the banner."""
    box = (664, 214, 440, 116)
    tiles = [
        ("Voltage", "14.16 V", theme["volt"]),
        ("Current", "2.90 A", theme["amp"]),
        ("Charge", "91%", theme["text"]),
    ]
    body = f"""
<g clip-path="url(#frame)"><circle cx="1010" cy="60" r="260" fill="{theme["volt"]}" opacity="{theme["glow"]}" filter="url(#blur)"/></g>
<defs><clipPath id="frame"><rect x="1" y="1" width="1198" height="438" rx="27"/></clipPath><filter id="blur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="70"/></filter></defs>
<g transform="translate(64 66) scale(0.42)">{icon_shapes()}</g>
{label(64, 238, "CTEK CS ONE", 54, 750)}
{label(64, 290, "for Home Assistant", 36, 500, "soft")}
{label(64, 344, "See every charge as it happens: voltage,", 22, 400, "soft")}
{label(64, 374, "current, phase and history.", 22, 400, "soft")}
{label(190, 114, "Unofficial integration", 20, 600)}
{label(190, 142, "Read only, open source", 20, 400, "soft")}
{card(632, 52, 504, 336, theme)}
<circle class="pulse" cx="668" cy="87" r="6" fill="{theme["live"]}"/>
{label(684, 94, "Absorption", 21, 650)}
{label(1104, 94, "Live", 18, 500, "soft", "end")}
"""
    for index, (name, number, color) in enumerate(tiles):
        x = 664 + index * 152
        body += label(x, 138, name, 16, 500, "soft")
        body += label(x, 172, number, 29, 700, fill=color)
    body += chart(box, theme)
    body += f"""
<circle cx="{664 + 440 * 0.55:.1f}" cy="{214 + 116 * (1 - (14.16 - 12.4) / 2.1):.1f}" r="7" fill="{theme["card"]}" stroke="{theme["volt"]}" stroke-width="4"/>
<circle cx="{664 + 440 * 0.55:.1f}" cy="{214 + 116 * (1 - (2.9 + 0.6) / 15.6):.1f}" r="6" fill="{theme["card"]}" stroke="{theme["amp"]}" stroke-width="3"/>
{label(664, 364, "Bulk", 15, 500, "soft")}
{label(848, 364, "Absorption", 15, 500, "soft")}
{label(1104, 364, "Float", 15, 500, "soft", "end")}
"""
    return document(1200, 440, "CTEK CS ONE for Home Assistant", body, theme)


def how_it_works(theme: Theme) -> str:
    """Draw the path of the data."""
    live, poll = theme["live"], theme["poll"]
    body = label(56, 70, "How your readings get to Home Assistant", 28, 700)
    for x, w, title, lines in (
        (56, 250, "CS ONE Gen 2", ("measures and sends", "over your Wi-Fi")),
        (420, 250, "CTEK cloud", ("the same service", "the CTEK app uses")),
        (
            868,
            276,
            "Home Assistant",
            ("this integration turns", "messages into entities"),
        ),
    ):
        body += card(x, 120, w, 196, theme)
        body += label(x + 24, 236, title, 23, 680)
        body += label(x + 24, 266, lines[0], 17, 400, "soft")
        body += label(x + 24, 290, lines[1], 17, 400, "soft")
    body += f"""
<g transform="translate(80 144) scale(0.23)">{icon_shapes()}</g>
<path transform="translate(447 147) scale(1.12)" d="M12 44 H42 A11 11 0 0 0 43.5 22 A16 16 0 0 0 13 18 A13 13 0 0 0 12 44Z" fill="none" stroke="{poll}" stroke-width="4.4" stroke-linejoin="round"/>
<path d="M896 176 L924 150 L952 176 V202 H896Z" fill="none" stroke="{live}" stroke-width="5" stroke-linejoin="round"/>
<path d="M314 218 H412" stroke="{live}" stroke-width="6" class="flow"/>
<path d="M678 176 H860" stroke="{live}" stroke-width="6" class="flow"/>
<path d="M678 262 H860" stroke="{poll}" stroke-width="6" class="flow slow"/>
{label(769, 156, "Live messages", 17, 650, anchor="middle", fill=live)}
{label(769, 206, "every 15 seconds", 16, 400, "soft", "middle")}
{label(769, 242, "Device list", 17, 650, anchor="middle", fill=poll)}
{label(769, 292, "every 5 minutes", 16, 400, "soft", "middle")}
<path d="M56 356 H1144" stroke="{theme["line"]}" stroke-width="1.5"/>
{label(56, 398, "One way only.", 19, 650)}
{label(190, 398, "The integration reads. It has no code that could start, stop or change a charge.", 19, 400, "soft")}
"""
    return document(
        1200,
        440,
        "The charger sends its readings to the CTEK cloud and the integration passes them to Home Assistant",
        body,
        theme,
    )


def phases(theme: Theme) -> str:
    """Draw the phases of a charge."""
    x, y, w, h = box = (96, 150, 1040, 250)
    limit = y + h * (1 - (14.0 - 12.4) / 2.1)
    body = label(56, 70, "The phases of one charge", 28, 700)
    body += f"""
<path d="M922 62 h28" stroke="{theme["volt"]}" stroke-width="5" stroke-linecap="round"/>{label(960, 68, "Voltage", 17, 500, "soft")}
<path d="M1040 62 h28" stroke="{theme["amp"]}" stroke-width="5" stroke-linecap="round"/>{label(1078, 68, "Current", 17, 500, "soft")}
"""
    bounds = [
        (0, 3.5, "Starting", "4"),
        (3.5, 40, "Bulk", "5"),
        (40, 77, "Absorption", "5"),
        (77, 100, "Float", "6"),
    ]
    for index, (start, end, name, code) in enumerate(bounds):
        left, right = x + w * start / 100, x + w * end / 100
        if index % 2 == 0:
            body += f'<rect x="{left:.1f}" y="{y - 36}" width="{right - left:.1f}" height="{h + 36}" fill="{theme["text"]}" opacity="0.045"/>'
        middle = (left + right) / 2
        if index:
            body += label(middle, y - 12, name, 18, 650, anchor="middle")
            body += label(middle, y + h + 30, f"code {code}", 16, 400, "soft", "middle")
    body += label(x, y - 12, "Starting", 18, 650)
    body += label(x + w * 0.0175, y + h + 30, "4", 16, 400, "soft", "middle")
    body += f"""
<path d="M{x} {limit:.1f} H{x + w}" stroke="{theme["soft"]}" stroke-width="1.5" stroke-dasharray="5 6"/>
{label(x + w, limit + 24, "14 V", 17, 600, "soft", "end")}
{chart(box, theme, 5)}
<path d="M{x} {y + h} H{x + w}" stroke="{theme["line"]}" stroke-width="2"/>
<path d="M{x + w * 0.415:.1f} {y + h * 0.53:.1f} V{y + h * 0.42:.1f} H{x + w * 0.45:.1f}" fill="none" stroke="{theme["soft"]}" stroke-width="1.5"/>
{label(x + w * 0.458, y + h * 0.42 + 6, "A pause of about 45 seconds", 16, 500, "soft")}
{label(56, 478, "The charger reports the same code 5 for bulk and absorption. The integration tells them apart by the 14 V limit.", 18, 400, "soft")}
"""
    return document(
        1200,
        510,
        "Voltage and current through the starting, bulk, absorption and float phases",
        body,
        theme,
    )


def watchdog(theme: Theme) -> str:
    """Draw how a quiet stream is reopened."""
    live, quiet = theme["live"], theme["quiet"]
    body = label(56, 70, "When the stream goes quiet, it is reopened", 28, 700)
    body += f'<path d="M80 160 H1120" stroke="{theme["line"]}" stroke-width="3"/>'
    for x in [*range(96, 500, 50), *range(850, 1121, 50)]:
        body += f'<circle cx="{x}" cy="160" r="9" fill="{live}"/>'
    body += f"""
<path d="M516 160 H790" stroke="{quiet}" stroke-width="5" stroke-dasharray="3 12" stroke-linecap="round"/>
<circle cx="806" cy="160" r="20" fill="{theme["card"]}" stroke="{live}" stroke-width="4"/>
<path d="M798 160 a8 8 0 1 1 3 6.5 M797 153 v7.5 h7.5" fill="none" stroke="{live}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
{label(80, 122, "A message every 15 seconds", 18, 600, fill=live)}
{label(651, 122, "60 seconds of silence", 18, 600, anchor="middle", fill=quiet)}
{label(1120, 122, "Live again", 18, 600, anchor="end", fill=live)}
{label(80, 212, "After 25 to 50 minutes the service can stop sending while the connection stays open.", 18, 400, "soft")}
{label(80, 240, "Only a new connection brings the data back, so the integration opens one.", 18, 400, "soft")}
"""
    return document(
        1200,
        280,
        "After 60 seconds of silence the integration opens a new connection",
        body,
        theme,
    )


def main() -> None:
    """Write all images."""
    icon = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">{icon_shapes()}</svg>\n'
    (IMAGES / "icon.svg").write_text(icon, encoding="utf-8")
    for name, draw in (
        ("hero", hero),
        ("how-it-works", how_it_works),
        ("phases", phases),
        ("watchdog", watchdog),
    ):
        for mode, theme in THEMES.items():
            path = IMAGES / f"{name}-{mode}.svg"
            path.write_text(draw(theme), encoding="utf-8")


if __name__ == "__main__":
    main()
