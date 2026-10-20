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

"""Unit tests for shared template models and primitives."""

import typing
import unittest

import pydantic

from templates import common


class PinTest(unittest.TestCase):
  """Tests for the Pin model and its validators."""

  def test_pin_valid_construction(self):
    pin = common.Pin(
        lat=37.7749,
        lng=-122.4194,
        label="San Francisco",
        placeId="ChIJIQBpAG2ahYAR_6128GcTUEo",
        placePrimaryType="retail",
    )
    self.assertEqual(pin.lat, 37.7749)
    self.assertEqual(pin.lng, -122.4194)
    self.assertEqual(pin.label, "San Francisco")
    self.assertEqual(pin.placeId, "ChIJIQBpAG2ahYAR_6128GcTUEo")
    self.assertEqual(pin.placePrimaryType, "retail")

  def test_pin_normalizes_name_to_label_when_label_is_missing(self):
    data = {
        "lat": 47.6062,
        "lng": -122.3321,
        "name": "Pike Place Market",
    }
    pin = common.Pin.model_validate(data)
    self.assertEqual(pin.label, "Pike Place Market")

  def test_pin_defaults_to_location_when_label_and_name_are_empty(self):
    data = {
        "lat": 47.6062,
        "lng": -122.3321,
    }
    pin = common.Pin.model_validate(data)
    self.assertEqual(pin.label, "Location")

  def test_pin_preserves_explicit_label_even_if_name_is_present(self):
    data = {
        "lat": 47.6062,
        "lng": -122.3321,
        "label": "Custom Label",
        "name": "Ignored Name",
    }
    pin = common.Pin.model_validate(data)
    self.assertEqual(pin.label, "Custom Label")

  def test_pin_requires_coordinates(self):
    with self.assertRaises(pydantic.ValidationError):
      common.Pin.model_validate({"label": "Missing Coords"})


class PlacePrimaryTypeTest(unittest.TestCase):
  """Tests for the supported POI taxonomy."""

  def _supported_types(self) -> tuple[str, ...]:
    inner_literal = typing.get_args(common.PlacePrimaryType)[0]
    return typing.get_args(inner_literal)

  def test_matches_supported_taxonomy(self):
    # Pinned so that adding or removing a category is a deliberate edit that
    # also has to be mirrored in the client lookups and the agent skills.
    self.assertEqual(
        self._supported_types(),
        (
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
        ),
    )

  def test_pin_accepts_every_supported_type(self):
    for place_primary_type in self._supported_types():
      with self.subTest(placePrimaryType=place_primary_type):
        pin = common.Pin(
            lat=1.0,
            lng=2.0,
            label="Place",
            placePrimaryType=place_primary_type,
        )
        self.assertEqual(pin.placePrimaryType, place_primary_type)

  def test_pin_coerces_unrecognized_and_retired_types_to_generic(self):
    for place_primary_type in (
        "service",
        "closed",
        "transit",
        "train_station",
        "transit_station",
        "sushi_restaurant",
    ):
      with self.subTest(placePrimaryType=place_primary_type):
        pin = common.Pin(
            lat=1.0,
            lng=2.0,
            label="Place",
            placePrimaryType=place_primary_type,
        )
        self.assertEqual(pin.placePrimaryType, "generic")

  def test_pin_normalizes_case_and_whitespace_for_supported_types(self):
    pin = common.Pin(
        lat=1.0,
        lng=2.0,
        label="Place",
        placePrimaryType="  FOOD_AND_DRINK ",
    )
    self.assertEqual(pin.placePrimaryType, "food_and_drink")

  def test_pin_preserves_explicit_none_place_primary_type(self):
    pin = common.Pin(
        lat=1.0,
        lng=2.0,
        label="Place",
        placePrimaryType=None,
    )
    self.assertIsNone(pin.placePrimaryType)

  def test_place_primary_type_rejects_none_instead_of_coercing(self):
    adapter = pydantic.TypeAdapter(common.PlacePrimaryType)
    with self.assertRaisesRegex(
        pydantic.ValidationError, r"type=literal_error.*input_value=None"
    ):
      adapter.validate_python(None)

  def test_pin_rejects_non_string_place_primary_type(self):
    for invalid_value in (123, True, ["retail"], {"type": "retail"}):
      with self.subTest(placePrimaryType=invalid_value):
        with self.assertRaises(pydantic.ValidationError) as ctx:
          common.Pin(
              lat=1.0,
              lng=2.0,
              label="Place",
              placePrimaryType=invalid_value,
          )
        self.assertEqual(ctx.exception.errors()[0]["type"], "literal_error")

  def test_pin_json_schema_preserves_enum_constraint(self):
    schema = common.Pin.model_json_schema()
    prop_schema = schema["properties"]["placePrimaryType"]
    enum_branches = [
        branch["enum"]
        for branch in prop_schema.get("anyOf", [])
        if "enum" in branch
    ]
    self.assertEqual(enum_branches, [list(self._supported_types())])


class NormalizationHelpersTest(unittest.TestCase):
  """Tests for shared normalization helpers in common.py."""

  def test_normalize_name_and_label_copies_label_to_name(self):
    data = {"label": "Pike Place Market"}
    common.normalize_name_and_label(data)
    self.assertEqual(data["name"], "Pike Place Market")
    self.assertEqual(data["label"], "Pike Place Market")

  def test_normalize_name_and_label_copies_name_to_label(self):
    data = {"name": "Space Needle"}
    common.normalize_name_and_label(data)
    self.assertEqual(data["name"], "Space Needle")
    self.assertEqual(data["label"], "Space Needle")

  def test_normalize_markdown_text_unescapes_newlines_and_formats_bullets(self):
    raw = (
        "**Bistro One** is cozy.\\n* **The vibe**: Cozy. * **Logistics**: Easy."
    )
    normalized = common.normalize_markdown_text(raw)
    self.assertEqual(
        normalized,
        "**Bistro One** is cozy.\n\n* **The vibe**: Cozy.\n* **Logistics**:"
        " Easy.",
    )

  def test_normalize_markdown_text_preserves_indented_sub_bullets(self):
    raw = (
        "Intro overview.\\n* **Venue** (4.8★)\\n  * **Logistics**: 123 Main St,"
        " **0.4 miles** (**8 min walk**)"
    )
    normalized = common.normalize_markdown_text(raw)
    self.assertEqual(
        normalized,
        "Intro overview.\n\n* **Venue** (4.8★)\n  * **Logistics**: 123 Main St,"
        " **0.4 miles** (**8 min walk**)",
    )


if __name__ == "__main__":
  unittest.main()
