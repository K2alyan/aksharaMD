"""Volatile, narrowly scoped consent. No deserialization of authority."""

import re
import time
from dataclasses import dataclass, field

from factory.policy import require

from .store import encode

# Count serialized bytes as a conservative bound for byte-backed input tokens.
MAX_INPUT = 12500
SENSITIVE = re.compile(
    r"@|://|[\\\\/]|\b(?:private|sensitive|confidential|patient|customer name|password|credential|personal|pay|publish|release|merge|spend|buy|email|send|contact|launch|deploy|execute|upload)\b|\d{6}",
    re.I,
)


@dataclass
class Session:
    until: float
    remaining: int = 5
    input_left: int = 24000
    last_key: str = ""
    seen: set[str] = field(default_factory=set)

    @classmethod
    def authorize(cls, read):
        reply = read(
            "Allow up to 5 ordinary /ask or same-session /follow turns in 15 minutes, 24000 input units total, to the pinned Claude subscription? Share your public question and relevant public + curated summaries only. No raw records. /end revokes. Use /once for one-off explicit approval. Type allow: "
        )
        require(reply.strip() == "allow", "Session authorization declined")
        return cls(time.monotonic() + 900)

    def eligible(self, obj: dict, packet: dict) -> bool:
        return (
            self.remaining > 0
            and time.monotonic() < self.until
            and obj["mode"] == "chat"
            and obj["budget"] == 1
            and obj["key"] not in self.seen
            and not SENSITIVE.search(obj["brief"])
            and len(encode(packet).encode()) <= self.input_left
            and all(c["classification"] in {"public", "curated"} for c in obj["evidence"].values())
        )

    def consume(self, obj: dict, packet: dict) -> None:
        require(self.eligible(obj, packet), "Session expired or out of scope")
        self.remaining -= 1
        self.input_left -= len(encode(packet).encode())
        self.seen.add(obj["key"])
        self.last_key = obj["key"]
