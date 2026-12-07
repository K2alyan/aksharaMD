"""Pinned source and predeclared checks for the USGS Federal Register notice."""

CASE_NAME = "usgs-fr-2025-12869"
SOURCE_SHA256 = "bf69ab88624c30e192a68e70fedefd77456a74cec0ea495c27c26281633a8f6d"
SOURCE_URL = "https://www.govinfo.gov/content/pkg/FR-2025-07-10/pdf/2025-12869.pdf"
SOURCE_LICENSE = "U.S. Government work (target USGS notice)"
SCOPE = "nine source-authored checks on the USGS notice and its boundary with the following NPS notice"

DOCKET = r"\bGX25GH00COM0000\b"
DOC_ID = r"\bFR Doc\.\s+2025-12869\b"
TITLE = "Public Meeting of the National Volcano Early Warning System Advisory Committee"
NEIGHBOR_TITLE = r"Notice of Intended Repatriation:\s*Ball State University,\s*Muncie,\s*IN\b"
AGENCY = r"\bAGENCY\s*:\s*U\.S\. Geological Survey, Interior\."
ACTION = r"\bACTION\s*:\s*Notice of public meeting\."
SUMMARY = r"\bSUMMARY\s*:"
SUMMARY_SPAN = (
    "to announce that a Federal Advisory Committee meeting of the National Volcano Early Warning System "
    "Advisory Committee (NVEWSAC) will meet as noted below."
)
DATES = r"\bDATES\s*:"
ADDRESSES = r"\bADDRESSES\s*:"
# ADDRESSES contains an inline cross-reference to the contact section.
# Close the field at its heading, skipping that reference.
FURTHER_INFORMATION = r"\bFOR FURTHER INFORMATION\b(?!\s+(?:CONTACT\s+)?section\b)"
CONTACT = r"\bFOR FURTHER INFORMATION CONTACT\s*:"
EMAIL_LABEL = r"\bby email at\s+"
CONTACT_EMAIL = "gmayberry@usgs.gov"
PHONE_LABEL = r"\bby telephone at\s+"
CONTACT_PHONE = "(703) 648-6711"
SUPPLEMENTARY = r"\bSUPPLEMENTARY INFORMATION\b"
AGENDA = r"\bAgenda Topics\s*:"
ACCESSIBILITY = r"\bMeeting Accessibility\s*/\s*Special Accommodations\s*:"
DISCLOSURE = r"\bPublic Disclosure of Comments\s*:"
SIGNATURE = r"\bGari Mayberry,\s*USGS,\s*Program Coordinator,\s*Volcano Hazards,\s*Natural Hazards Mission Area\."
OPEN_TO_PUBLIC = "The meetings are open to the public."
TOPICS = (
    "USGS and the Volcano Hazards Program",
    "Volcano Science Center and the USGS observatory system",
    "Policy updates",
    "Plan development progress",
    "Public comments",
)

NOON = r"(?:noon|12(?::00)?\s*p\.\s*m\.)"
THREE_PM = r"3(?::00)?\s*p\.\s*m\."
EASTERN = r"(?:Eastern Daylight Time|EDT)"
WINDOW = rf"\s*,?\s*(?:from\s+)?{NOON}\s*(?:to|-|until)\s*{THREE_PM}"
JULY_29 = r"\b(?:Tuesday,?\s+)?July 29,?\s+2025\b"
JULY_30 = r"\b(?:Wednesday,?\s+)?July 30,?\s+2025\b"
DATED_DAY = r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\b"
SCHEDULE = rf"{JULY_29}{WINDOW}(?:\s+{EASTERN})?\s*,?\s*and\s+(?:on\s+)?{JULY_30}{WINDOW}\s+{EASTERN}\b"
REGISTRATION = r"\bregister for the meeting no later than\s+"
DEADLINE = rf"{REGISTRATION}July 24,?\s+2025\b"
REPATRIATION = r"\brepatriation of the cultural items\b.{0,120}?\bmay occur on or after\s+"
REPATRIATION_DATE = rf"{REPATRIATION}August 11,?\s+2025\b"
NEIGHBOR_DATE = r"\bAugust 11,?\s+2025\b"

P1_NOTICE = {"page": 1, "printed_page": 30662, "region": "lower right, USGS docket and notice"}
P1_SUMMARY = {"page": 1, "printed_page": 30662, "bbox": [399, 692, 561, 742]}
P2_DATES = {"page": 2, "printed_page": 30663, "region": "upper left, USGS DATES and ADDRESSES"}
P2_EMAIL = {"page": 2, "printed_page": 30663, "bbox": [45, 232, 208, 252]}
P2_PHONE = {"page": 2, "printed_page": 30663, "bbox": [45, 242, 208, 262]}
P2_AGENDA = {"page": 2, "printed_page": 30663, "region": "left column, supplementary information and agenda"}
P2_DISCLOSURE = {"page": 2, "printed_page": 30663, "region": "middle column, public disclosure and USGS signature"}
P2_NEIGHBOR = {"page": 2, "printed_page": 30663, "region": "middle to right, National Park Service notice"}
