"""AI Records colours, shared by Qt controls, painted rows and Markdown."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    bg: str
    rail: str
    ink: str
    muted: str
    border: str
    accent: str
    active: str
    hover: str
    panel: str
    outline: str
    hit: str
    button: str = "#AB174F"
    coral: str = "#EA3B51"


LIGHT = Palette(
    bg="#FFFFFF", rail="#FAF8F9", ink="#141D31", muted="#646677", border="#E8E5EB",
    accent="#AB174F", active="#FCE6EE", hover="#FEF2F5", panel="#FFF3F6",
    outline="#EDABC2", hit="#FFC6D6",
)
DARK = Palette(
    bg="#191A23", rail="#14151D", ink="#F3F2F7", muted="#B5B4C4", border="#363642",
    accent="#FF91B1", active="#51243A", hover="#332230", panel="#392330",
    outline="#9D506B", hit="#843050", button="#BB2455",
)


def palette(dark):
    return DARK if dark else LIGHT
