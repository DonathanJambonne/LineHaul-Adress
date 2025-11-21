"""Standardize logistics depot addresses using OpenStreetMap Nominatim."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

import pandas as pd
from geopy.exc import GeocoderServiceError, GeocoderTimedOut
from geopy.geocoders import Nominatim

try:  # Optional dependency for nicer progress indication.
    from tqdm import tqdm
except ImportError:  # pragma: no cover - tqdm is optional.
    tqdm = None

INPUT_PATH = "depots.xlsx"
OUTPUT_PATH = "depots_standardized.xlsx"
OUTPUT_CSV_PATH = "depots_standardized.csv"
USER_AGENT = "linehaul-depot-standardizer"
MAX_RETRIES = 3
SLEEP_SECONDS = 1


@dataclass
class GeocodeResult:
    """Structured geocoding result."""

    street: str = ""
    house_number: str = ""
    city: str = ""
    postcode: str = ""
    country: str = ""
    standardized_address: str = ""
    latitude: str = ""
    longitude: str = ""

    @classmethod
    def empty(cls) -> "GeocodeResult":
        """Return an empty geocoding result."""

        return cls()


def clean_raw_address(raw: str) -> str:
    """Lightly clean the raw address string before geocoding."""

    if not isinstance(raw, str):
        return ""

    cleaned = raw.strip()
    cleaned = re.split(r";", cleaned, maxsplit=1)[0]
    cleaned = re.sub(r"\s*\([^)]*\)", "", cleaned)
    return cleaned.strip()


def extract_street(address: Dict[str, str]) -> str:
    """Extract a street-like component from an address dictionary."""

    street_keys: Iterable[str] = (
        "road",
        "pedestrian",
        "footway",
        "residential",
        "cycleway",
        "path",
        "construction",
    )
    for key in street_keys:
        value = address.get(key)
        if value:
            return value
    return ""


def extract_city(address: Dict[str, str]) -> str:
    """Extract a city-like component from an address dictionary."""

    city_keys: Iterable[str] = (
        "city",
        "town",
        "village",
        "municipality",
        "suburb",
    )
    for key in city_keys:
        value = address.get(key)
        if value:
            return value
    return ""


def build_standardized_address(components: GeocodeResult) -> str:
    """Build a standardized address string from components."""

    street_part = " ".join(part for part in [components.street, components.house_number] if part)
    city_part = " ".join(part for part in [components.postcode, components.city] if part)
    segments = [segment for segment in [street_part, city_part, components.country] if segment]
    return ", ".join(segments)


def geocode_address(address: str, geolocator: Nominatim, cache: Dict[str, Optional[GeocodeResult]]) -> GeocodeResult:
    """Geocode an address with caching and retry logic."""

    if not address:
        return GeocodeResult.empty()

    if address in cache:
        cached = cache[address]
        return cached if cached else GeocodeResult.empty()

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            time.sleep(SLEEP_SECONDS)
            location = geolocator.geocode(address, addressdetails=True)
            if not location or not location.raw:
                continue

            raw_address: Dict[str, str] = location.raw.get("address", {})  # type: ignore[assignment]
            result = GeocodeResult(
                street=extract_street(raw_address),
                house_number=raw_address.get("house_number", ""),
                city=extract_city(raw_address),
                postcode=raw_address.get("postcode", ""),
                country=raw_address.get("country", ""),
                latitude=str(location.latitude or ""),
                longitude=str(location.longitude or ""),
            )
            result.standardized_address = build_standardized_address(result)
            cache[address] = result
            return result
        except (GeocoderTimedOut, GeocoderServiceError):
            if attempt == MAX_RETRIES:
                break

    cache[address] = None
    print(f"Geocoding failed for address: {address}")
    return GeocodeResult.empty()


def load_input_dataframe(path: str) -> pd.DataFrame:
    """Load the input addresses into a DataFrame."""

    if path.lower().endswith(".csv"):
        return pd.read_csv(path)
    return pd.read_excel(path)


def process_addresses(df: pd.DataFrame, geolocator: Nominatim) -> pd.DataFrame:
    """Process and standardize addresses within a DataFrame."""

    cache: Dict[str, Optional[GeocodeResult]] = {}
    results: List[GeocodeResult] = []

    iterator = df["raw_address"].fillna("").tolist()
    if tqdm:
        iterator = tqdm(iterator, desc="Geocoding addresses", unit="addr")

    for idx, raw in enumerate(iterator):
        cleaned = clean_raw_address(raw)
        result = geocode_address(cleaned, geolocator, cache)
        results.append(result)

        if not tqdm and (idx + 1) % 10 == 0:
            print(f"Processed {idx + 1} addresses")

    df = df.copy()
    df["street"] = [r.street for r in results]
    df["house_number"] = [r.house_number for r in results]
    df["city"] = [r.city for r in results]
    df["postcode"] = [r.postcode for r in results]
    df["country"] = [r.country for r in results]
    df["standardized_address"] = [r.standardized_address for r in results]
    df["latitude"] = [r.latitude for r in results]
    df["longitude"] = [r.longitude for r in results]
    return df


def save_outputs(df: pd.DataFrame) -> None:
    """Save DataFrame to Excel and CSV outputs."""

    df.to_excel(OUTPUT_PATH, index=False)
    df.to_csv(OUTPUT_CSV_PATH, index=False)


if __name__ == "__main__":
    locator = Nominatim(user_agent=USER_AGENT)
    input_df = load_input_dataframe(INPUT_PATH)
    processed_df = process_addresses(input_df, locator)
    save_outputs(processed_df)
    print(f"Saved results to {OUTPUT_PATH} and {OUTPUT_CSV_PATH}")
