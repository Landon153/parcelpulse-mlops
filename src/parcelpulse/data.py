"""The same dispatch contract feeds training, batch prediction and the HTTP API."""

import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TypeVar

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Dispatch(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    parcel_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    dispatched_at: AwareDatetime
    distance_km: float = Field(gt=0, le=2000)
    promised_hours: float = Field(gt=0, le=168)
    queue_minutes: float = Field(ge=0, le=720)
    rain_mm: float = Field(ge=0, le=200)


class Delivery(Dispatch):
    delivered_at: AwareDatetime

    @model_validator(mode="after")
    def chronological(self):
        if self.delivered_at <= self.dispatched_at:
            raise ValueError("Delivery must follow dispatch")
        return self

    @property
    def late(self) -> bool:
        return self.delivered_at > self.dispatched_at + timedelta(hours=self.promised_hours)


T = TypeVar("T", bound=Dispatch)


def parse_rows(text: str, schema: type[T]) -> list[T]:
    rows = []
    seen = set()
    for number, line in enumerate(text.splitlines(), 1):
        try:
            row = schema.model_validate_json(line)
        except ValueError as exc:
            raise ValueError(f"Invalid record at line {number}: {exc}") from exc
        if row.parcel_id in seen:
            raise ValueError(f"Duplicate parcel at line {number}")
        seen.add(row.parcel_id)
        rows.append(row)
    if not rows:
        raise ValueError("Empty input")
    return rows


def simulate(directory: Path, seed: int = 17) -> None:
    """Create completed history and future dispatches, including a storm scenario."""
    directory.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    origin = datetime(2025, 1, 1, tzinfo=UTC)
    for part, size in (("history", 6000), ("dispatch", 500), ("storm", 500)):
        with (directory / f"{part}.jsonl").open("w", encoding="utf-8") as stream:
            for i in range(size):
                at = origin + timedelta(minutes=30 * i)
                distance = round(rng.uniform(10, 600), 2)
                promise = round(distance / 55 + rng.uniform(2, 9), 2)
                queue = rng.randint(0, 180)
                rain = round(rng.expovariate(0.13) + (22 if part == "storm" else 0), 2)
                row = Dispatch(
                    parcel_id=f"{part}-{seed}-{i}",
                    dispatched_at=at,
                    distance_km=distance,
                    promised_hours=promise,
                    queue_minutes=queue,
                    rain_mm=rain,
                ).model_dump(mode="json")
                if part == "history":
                    hours = (
                        distance / 55
                        + 1.5
                        + queue / 60
                        + rain * distance / 3600
                        + 1.5 * (rain > 10 and queue > 90)
                        + rng.gauss(0, 1.5)
                    )
                    row["delivered_at"] = (at + timedelta(hours=max(0.2, hours))).isoformat()
                stream.write(json.dumps(row) + "\n")
        origin += timedelta(minutes=30 * size, days=2)
