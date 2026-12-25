"""NEXUSWAVE-MONITORING - a small PDF writer for the reports: headings, notes and tables on landscape A4 pages.

Only the fonts a PDF reader already has, so nothing is embedded: Helvetica for the Latin alphabets and, for any text it
cannot write, the standard Japanese or Simplified Chinese font of the reader (also used for other scripts they hold).

Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>. GPL-3.0-or-later.
"""

from __future__ import annotations

import zlib
from collections.abc import Sequence
from dataclasses import dataclass, field

WIDTH, HEIGHT, MARGIN = 842, 595, 40
LINE = 14
SIZE = 9


@dataclass
class Section:
    heading: str
    columns: list[str]
    rows: list[list[str]]


@dataclass
class Document:
    title: str
    notes: list[str] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)


def _latin(text: str) -> bool:
    try:
        text.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


def _wide(character: str) -> bool:
    return ord(character) >= 0x2E80


def _width(text: str, size: float) -> float:
    """An estimate, a little generous, to cut what does not fit in its column."""
    return sum(1.0 if _wide(character) else 0.56 for character in text) * size


def _fit(text: str, size: float, room: float) -> str:
    text = " ".join(text.split())
    if _width(text, size) <= room:
        return text
    while text and _width(text + "..", size) > room:
        text = text[:-1]
    return text + ".."


def _text(x: float, y: float, text: str, size: float, bold: bool = False) -> bytes:
    if _latin(text):
        raw = text.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        font, shown = b"F2" if bold else b"F1", b"(" + raw + b")"
    else:
        # Characters outside the Basic Multilingual Plane do not exist in these fonts.
        safe = "".join(character if ord(character) <= 0xFFFF and not 0xD800 <= ord(character) <= 0xDFFF else "?"
                       for character in text)
        font, shown = b"F3", b"<" + safe.encode("utf-16-be").hex().encode() + b">"
    return b"BT /%s %.1f Tf %.1f %.1f Td %s Tj ET\n" % (font, size, x, y, shown)


class _Pages:
    def __init__(self) -> None:
        self.pages: list[list[bytes]] = []
        self.y = 0.0
        self.new()

    def new(self) -> None:
        self.pages.append([])
        self.y = HEIGHT - MARGIN

    def room(self, height: float) -> bool:
        if self.y - height >= MARGIN:
            return False
        self.new()
        return True

    def write(self, text: str, size: float = SIZE, bold: bool = False) -> None:
        self.room(size + 5)
        self.y -= size + 5
        self.pages[-1].append(_text(MARGIN, self.y, _fit(text, size, WIDTH - 2 * MARGIN), size, bold))

    def row(self, cells: Sequence[str], places: Sequence[tuple[float, float]], bold: bool = False) -> None:
        self.y -= LINE
        for cell, (x, room) in zip(cells, places, strict=True):
            self.pages[-1].append(_text(x, self.y, _fit(cell, SIZE, room - 6), SIZE, bold))

    def rule(self, shade: float = 0.8) -> None:
        self.pages[-1].append(b"%.2f G 0.5 w %d %.1f m %d %.1f l S 0 G\n" % (shade, MARGIN, self.y - 4, WIDTH - MARGIN, self.y - 4))


def _places(columns: Sequence[str], rows: Sequence[Sequence[str]]) -> list[tuple[float, float]]:
    """Each column gets room according to its longest text."""
    weights = [max(4.0, min(36.0, max(_width(row[index], 1) / 0.56 for row in [columns, *rows])))
               for index in range(len(columns))]
    scale = (WIDTH - 2 * MARGIN) / sum(weights)
    places, x = [], float(MARGIN)
    for weight in weights:
        places.append((x, weight * scale))
        x += weight * scale
    return places


def _lay_out(document: Document) -> list[list[bytes]]:
    pages = _Pages()
    pages.write(document.title, 15, True)
    for note in document.notes:
        pages.write(note)
    for section in document.sections:
        pages.room(LINE * 4)
        pages.y -= 6
        pages.write(section.heading, 11, True)
        if not section.rows:
            pages.write("-")
            continue
        places = _places(section.columns, section.rows)
        pages.row(section.columns, places, True)
        pages.rule(0.4)
        pages.y -= 3
        for row in section.rows:
            if pages.room(LINE):
                pages.row(section.columns, places, True)
                pages.rule(0.4)
                pages.y -= 3
            pages.row(row, places)
            pages.rule(0.9)
    return pages.pages


def render(document: Document, language: str = "en") -> bytes:
    """The bytes of a PDF of the document. The same document gives the same bytes."""
    pages = _lay_out(document)
    cid, encoding, ordering, supplement, widths = (
        ("HeiseiKakuGo-W5", "UniJIS-UCS2-H", "Japan1", 2, "[1 95 500]") if language == "ja"
        else ("STSong-Light", "UniGB-UCS2-H", "GB1", 2, "[1 95 500 814 939 500]"))
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # the page tree, filled below
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        f"<< /Type /Font /Subtype /Type0 /BaseFont /{cid} /Encoding /{encoding} /DescendantFonts [6 0 R] >>".encode(),
        (f"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /{cid} /CIDSystemInfo << /Registry (Adobe) "
         f"/Ordering ({ordering}) /Supplement {supplement} >> /FontDescriptor 7 0 R /DW 1000 /W {widths} >>").encode(),
        f"<< /Type /FontDescriptor /FontName /{cid} /Flags 4 /FontBBox [-200 -250 1200 950] /ItalicAngle 0 "
        "/Ascent 880 /Descent -120 /CapHeight 737 /StemV 90 >>".encode(),
    ]
    kids = []
    for number, content in enumerate(pages, 1):
        content.append(_text(WIDTH - MARGIN - 60, MARGIN - 18, f"{number} / {len(pages)}", 8))
        stream = zlib.compress(b"".join(content), 9)
        page = len(objects) + 1
        kids.append(f"{page} 0 R")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {WIDTH} {HEIGHT}] /Contents {page + 1} 0 R "
                       "/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> >>".encode())
        objects.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream" % (len(stream), stream))
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    out = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
    return bytes(out)
