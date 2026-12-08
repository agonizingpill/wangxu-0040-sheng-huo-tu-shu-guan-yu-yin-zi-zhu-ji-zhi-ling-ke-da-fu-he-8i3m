"""Typed ambiguity-sensitive measures for kiosk voice trials."""
from typing import Literal

from pydantic import BaseModel, Field

from domain.commands import INTENT, LOCALE

METRICS = ("words_per_min", "noise_db", "onset_ms", "repeat_prompt")


class Metrics(BaseModel):
    words_per_min: float = Field(ge=60, le=260, allow_inf_nan=False)
    noise_db: float = Field(ge=15, le=80, allow_inf_nan=False)
    onset_ms: float = Field(ge=0, le=1500, allow_inf_nan=False)
    repeat_prompt: bool
    understood: bool


class HistoricalTrial(Metrics):
    ref: str = Field(pattern=r"^[A-Z0-9-]{3,28}$")
    locale: str = Field(pattern=LOCALE)


class Trial(HistoricalTrial):
    intent: str = Field(pattern=INTENT)
    reader: str = Field(pattern=r"^[A-Z0-9-]{3,28}$")
    provenance: Literal["onsite", "synthetic"]


def vector(row):
    return [float(row[key]) for key in METRICS]
