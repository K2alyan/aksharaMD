"""Source-authored table oracle from page 3 of the pinned LaTeX sample."""

from .public_case import SOURCE_LICENSE, SOURCE_SHA256, SOURCE_URL

__all__ = ["SOURCE_LICENSE", "SOURCE_SHA256", "SOURCE_URL"]

CASE_NAME = "latex-table"
SCOPE = "caption, header roles, and all five data rows in the page-3 LaTeX table"
SOURCE_REGION = {"page": 3, "bbox": [72, 131, 540, 226]}
CAPTION = "Table 1: EU Countries Information"
HEADERS = ("Country", "Population (millions)", "Area (km²)", "Capital", "Official Language")
ROWS = (
    ("Austria", "8.9", "83,879", "Vienna", "German"),
    ("Belgium", "11.5", "30,689", "Brussels", "Dutch, French, German"),
    ("Czech Republic", "10.7", "78,866", "Prague", "Czech"),
    ("Denmark", "5.8", "42,951", "Copenhagen", "Danish"),
    ("Finland", "5.5", "338,424", "Helsinki", "Finnish, Swedish"),
)
