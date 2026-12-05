"""Fish catalogue and hotel list, read from a Google Sheet (published as CSV) or local CSV files.

Fish sheet columns:   fish, marathi, cuts, active
    cuts = cleaning styles separated by "|" or ",", e.g. "Head cut | Full cut"
Hotels sheet columns: name, phone, active
    phone = hotel's WhatsApp number, with or without +91
"""
import csv
import io
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .config import settings

log = logging.getLogger(__name__)
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
OTHER = "Other"


@dataclass
class Fish:
    name: str
    marathi: str = ""
    cuts: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.name} ({self.marathi})" if self.marathi else self.name

    @property
    def is_other(self) -> bool:
        return self.name.lower() == OTHER.lower()


@dataclass
class Hotel:
    name: str
    phone: str


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10:          # Indian mobile without country code
        digits = "91" + digits
    return digits


def _truthy(v: str) -> bool:
    return (v or "yes").strip().lower() not in ("no", "n", "0", "false", "inactive")


def _rows(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in reader]


_cache: dict[str, tuple[float, list[dict]]] = {}


def _load(url: str, local_name: str) -> list[dict]:
    key = url or local_name
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < settings.SHEET_CACHE_SECONDS:
        return hit[1]
    rows = None
    if url:
        try:
            r = httpx.get(url, timeout=15, follow_redirects=True)
            r.raise_for_status()
            rows = _rows(r.text)
        except Exception as e:  # keep working with the last good copy
            log.warning("Could not read sheet %s: %s", url, e)
            if hit:
                return hit[1]
    if rows is None:
        rows = _rows((DATA_DIR / local_name).read_text(encoding="utf-8"))
    _cache[key] = (time.time(), rows)
    return rows


def clear_cache():
    _cache.clear()


def get_fish() -> list[Fish]:
    out = []
    for r in _load(settings.SHEET_FISH_CSV_URL, "fish.csv"):
        if not r.get("fish") or not _truthy(r.get("active", "")):
            continue
        cuts = [c.strip() for c in re.split(r"[|,]", r.get("cuts", "")) if c.strip()]
        out.append(Fish(r["fish"], r.get("marathi", ""), cuts))
    if not any(f.is_other for f in out):
        out.append(Fish(OTHER, "इतर", []))
    return out


def find_fish(name: str) -> Fish | None:
    for f in get_fish():
        if f.name.lower() == (name or "").lower():
            return f
    return None


def get_hotels() -> list[Hotel]:
    out = []
    for r in _load(settings.SHEET_HOTELS_CSV_URL, "hotels.csv"):
        phone = normalize_phone(r.get("phone", ""))
        if r.get("name") and phone and _truthy(r.get("active", "")):
            out.append(Hotel(r["name"], phone))
    return out


def hotel_by_phone(phone: str) -> Hotel | None:
    phone = normalize_phone(phone)
    for h in get_hotels():
        if h.phone == phone:
            return h
    return None
