"""Identity and visually checked source anchors for a public PDF sample."""

from __future__ import annotations

from dataclasses import dataclass

CASE_NAME = "latex-multicolumn"
SOURCE_SHA256 = "bdb495e95b3e1afae95013099dc59b0cea047f1fa70f677ee9cb33f10faa1c6c"
SOURCE_URL = (
    "https://github.com/py-pdf/sample-files/blob/"
    "f661fe2192f07716d454a6804657e01405fc55e5/026-latex-multicolumn/multicolumn.pdf"
)
SOURCE_LICENSE = "CC-BY-SA-4.0"
SCOPE = "eight selected text anchors, reading order, and two headings in a public native-text PDF"


@dataclass(frozen=True)
class Anchor:
    id: str
    page: int
    bbox: tuple[int, int, int, int]
    text: str
    heading: bool = False


# Ordered by reading the rendered source. Regions use top-origin PDF points.
ANCHORS = (
    Anchor("title", 1, (155, 153, 456, 171), "Two-Column Document with Lorem Ipsum", heading=True),
    Anchor("date", 1, (264, 209, 347, 222), "January 3, 2024"),
    Anchor("abstract-heading", 1, (72, 244, 134, 260), "Abstract", heading=True),
    Anchor(
        "abstract-text", 1, (72, 270, 301, 293),
        "This is a sample document with two columns filled with Lorem Ipsum text.",
    ),
    Anchor("left-column-tail", 1, (72, 641, 301, 675), "Nulla malesuada porttitor diam. Donec felis erat,"),
    Anchor("right-column-start", 1, (310, 248, 540, 261), "pellentesque ante. Phasellus adipiscing semper elit."),
    Anchor("second-page-start", 2, (72, 126, 236, 137), "lacus vel est. Curabitur consectetuer."),
    Anchor("second-page-tail", 2, (310, 545, 540, 675), "sem dictum tortor, vel consectetuer odio sem sed wisi."),
)
