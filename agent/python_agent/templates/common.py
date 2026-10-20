# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Shared schema models and primitive types for MAUI template bundles."""

import re
from typing import Annotated, Any, Literal, get_args

import pydantic

_PlacePrimaryTypeLiteral = Literal[
    "food_and_drink",
    "outdoor",
    "retail",
    "gas_station",
    "ev",
    "bank",
    "lodging",
    "emergency",
    "entertainment",
    "airport",
    "parking",
    "generic",
]

_VALID_PLACE_PRIMARY_TYPES: frozenset[str] = frozenset(
    get_args(_PlacePrimaryTypeLiteral)
)


def _coerce_place_primary_type(value: Any) -> Any:
  """Coerces unrecognized placePrimaryType strings to 'generic'.

  Args:
    value: Raw field value passed to Pydantic validation.

  Returns:
    The normalized category string or 'generic' for string inputs, or the
    original value unchanged when it is not a string (including None).
  """
  if not isinstance(value, str):
    return value
  normalized = value.lower().strip()
  return normalized if normalized in _VALID_PLACE_PRIMARY_TYPES else "generic"


PlacePrimaryType = Annotated[
    _PlacePrimaryTypeLiteral,
    pydantic.BeforeValidator(_coerce_place_primary_type),
]


def normalize_name_and_label(data: dict[str, Any]) -> dict[str, Any]:
  """Synchronizes 'name' and 'label' fields when one is omitted."""
  if "name" not in data and "label" in data:
    data["name"] = data["label"]
  if "label" not in data and "name" in data:
    data["label"] = data["name"]
  return data


def normalize_markdown_text(text: str) -> str:
  """Normalizes escaped newlines and markdown bullet list boundaries."""
  text = text.replace("\\n", "\n")
  text = re.sub(r"([^\s*])[ \t]+(\*\s+)", r"\1\n\2", text)
  text = re.sub(r"(?m)^((?!\s*[*-]\s+)[^\n]+)\n([*-]\s+)", r"\1\n\n\2", text)
  return text


class Pin(pydantic.BaseModel):
  """Representation of a Map Pin."""

  lat: float = pydantic.Field(description="Latitude coordinate")
  lng: float = pydantic.Field(description="Longitude coordinate")
  label: str = pydantic.Field(
      description=(
          "Descriptive display label string (e.g. name of address, business, or"
          " landmark)"
      )
  )
  # Note: Using camelCase field name to match frontend A2UI requirements.
  placeId: str | None = pydantic.Field(  # pylint: disable=invalid-name
      default=None, description="Optional Google Maps Place ID"
  )
  placePrimaryType: PlacePrimaryType | None = pydantic.Field(  # pylint: disable=invalid-name
      default=None,
      description=(
          "Optional primary POI category type string. Use 'generic' for"
          " geopolitical or non-POI places (cities, towns, neighborhoods,"
          " regions, countries, addresses)."
      ),
  )

  @pydantic.model_validator(mode="before")
  @classmethod
  def normalize_label(cls, data: Any) -> Any:
    """Normalizes the pin label.

    If 'label' is missing but 'name' is present, copies 'name' to 'label'.
    If 'label' is still empty, defaults to 'Location' to ensure
    the UI always has a valid string to render for the marker (avoiding raw
    Place IDs).

    Args:
      data: The input dictionary before validation.

    Returns:
      The normalized dictionary.
    """
    if isinstance(data, dict):
      normalize_name_and_label(data)
      if not data.get("label"):
        data["label"] = "Location"
    return data


__all__ = [
    "Pin",
    "PlacePrimaryType",
    "normalize_markdown_text",
    "normalize_name_and_label",
]
