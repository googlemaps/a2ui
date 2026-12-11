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

"""Tests for Native Vertex AI Intent Classifier."""

import unittest
from unittest import mock

from google.genai import types

import router
import template_registry


class VertexIntentClassifierTest(unittest.IsolatedAsyncioTestCase):

  def setUp(self):
    super().setUp()
    self.registry = template_registry.TemplateRegistry()
    self.mock_client = mock.MagicMock()
    self.classifier = router.VertexIntentClassifier(
        client=self.mock_client,
        registry=self.registry,
    )

  def test_constructor_validation(self):
    self.assertIsInstance(self.classifier, router.IntentClassifier)
    classifier = router.VertexIntentClassifier(
        client=self.mock_client,
        model_id="gemini/gemini-3.5-flash-lite",
    )
    self.assertEqual(classifier.model_id, "gemini-3.5-flash-lite")

  async def test_classify_with_parsed_response(self):
    mock_parsed = mock.MagicMock()
    mock_parsed.intent = "LOCAL_SEARCH"

    mock_response = mock.MagicMock()
    mock_response.parsed = mock_parsed
    mock_response.text = None

    self.mock_client.aio.models.generate_content = mock.AsyncMock(
        return_value=mock_response
    )

    intent = await self.classifier.classify("Coffee shops")
    self.assertEqual(intent, "LOCAL_SEARCH")

  async def test_classify_with_json_text_fallback(self):
    mock_response = mock.MagicMock()
    mock_response.parsed = None
    mock_response.text = '{"intent": "DIRECTIONS"}'

    self.mock_client.aio.models.generate_content = mock.AsyncMock(
        return_value=mock_response
    )

    intent = await self.classifier.classify("Directions to Central Park")
    self.assertEqual(intent, "DIRECTIONS")

  async def test_classify_thinking_budget_forwarding(self):
    classifier = router.VertexIntentClassifier(
        client=self.mock_client,
        thinking_budget=1024,
        registry=self.registry,
    )

    mock_parsed = mock.MagicMock()
    mock_parsed.intent = "TEXT_ONLY"

    mock_response = mock.MagicMock()
    mock_response.parsed = mock_parsed

    self.mock_client.aio.models.generate_content = mock.AsyncMock(
        return_value=mock_response
    )

    await classifier.classify("Hello")

    call_kwargs = self.mock_client.aio.models.generate_content.call_args[1]
    config = call_kwargs["config"]
    self.assertIsNotNone(config.thinking_config)
    self.assertEqual(config.thinking_config.thinking_budget, 1024)

  async def test_classify_temperature_is_zero(self):
    response = types.GenerateContentResponse(
        parsed=self.registry.router_classification(intent="TEXT_ONLY")
    )

    self.mock_client.aio.models.generate_content = mock.AsyncMock(
        return_value=response
    )

    await self.classifier.classify("Hello")

    call_kwargs = self.mock_client.aio.models.generate_content.call_args[1]
    config = call_kwargs["config"]
    self.assertEqual(config.temperature, 0.0)

  async def test_classify_empty_response_raises(self):
    mock_response = mock.MagicMock()
    mock_response.parsed = None
    mock_response.text = ""

    self.mock_client.aio.models.generate_content = mock.AsyncMock(
        return_value=mock_response
    )

    with self.assertRaises(ValueError):
      await self.classifier.classify("Test query")


if __name__ == "__main__":
  unittest.main()

