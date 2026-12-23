# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unit tests for template_tool.py ADK tools."""

import pathlib
from types import SimpleNamespace
import unittest
from unittest import mock

from a2a.types import DataPart
from google.adk.tools.tool_context import ToolContext

import agent
import template_registry
import template_tool

BaseTemplateTool = template_tool.BaseTemplateTool
RenderTextOnlyTemplateTool = template_tool.RenderTextOnlyTemplateTool
TemplateToolset = template_tool.TemplateToolset
STATE_RENDERED_A2UI_PARTS = template_tool.STATE_RENDERED_A2UI_PARTS


def _make_bundle_tool(name: str, **kwargs):
  bundle = template_registry.TemplateRegistry().get_bundle(name)
  assert bundle is not None
  return BaseTemplateTool.from_bundle(bundle, **kwargs)


def _create_catalog():
  extension_path = (
      pathlib.Path(__file__).parent
      / "shared"
      / "schema"
      / "maps_catalog_extension.json"
  )
  return agent.MergedCatalogProvider(
      agent.VERSION_0_9, str(extension_path)
  ).load()


class MockToolContext:

  def __init__(self):
    self.state = {}
    self.actions = SimpleNamespace()


class TestTemplateTools(unittest.IsolatedAsyncioTestCase):
  """Unit tests for ADK template tools."""

  def setUp(self):
    super().setUp()
    self.catalog = _create_catalog()
    self.tool_context = MockToolContext()

  async def test_render_local_search_template_success(self):
    tool = _make_bundle_tool(
        "local_search", catalog=self.catalog, max_list_size=3
    )

    args = {
        "heading": "Nearby Places",
        "summary": "Here are 2 coffee shops.",
        "places": [
            {
                "placeId": "ChIJ111",
                "name": "Espresso Vivace",
                "lat": 47.6200,
                "lng": -122.3200,
            },
            {
                "placeId": "ChIJ222",
                "name": "Milstead & Co.",
                "lat": 47.6400,
                "lng": -122.3500,
            },
        ],
    }

    result = await tool.run_async(args=args, tool_context=self.tool_context)

    self.assertEqual(result["status"], "success")
    self.assertEqual(result["template"], "local_search")
    self.assertIn("surface_id", result)

    # Verify session state was populated with A2A parts
    self.assertIn(STATE_RENDERED_A2UI_PARTS, self.tool_context.state)
    parts = self.tool_context.state[STATE_RENDERED_A2UI_PARTS]
    self.assertEqual(len(parts), 3)

    create_surface_data = parts[0].root.data["createSurface"]
    self.assertTrue(
        create_surface_data["surfaceId"].startswith("local-search-surface-")
    )

    update_components = parts[1].root.data["updateComponents"]["components"]
    heading_comp = next(
        comp for comp in update_components if comp["id"] == "heading-text"
    )
    self.assertEqual(heading_comp["text"], "### Nearby Places")
    map_comp = next(comp for comp in update_components if comp["id"] == "map")
    self.assertEqual(len(map_comp["markers"]), 2)

    update_data_model = parts[2].root.data["updateDataModel"]["value"]
    self.assertEqual(len(update_data_model["places"]), 2)

  async def test_render_local_search_template_with_heading(self):
    tool = _make_bundle_tool(
        "local_search", catalog=self.catalog, max_list_size=3
    )

    args = {
        "heading": "Top Coffee Shops in Seattle",
        "summary": "Here are 2 coffee shops.",
        "places": [
            {
                "placeId": "ChIJ111",
                "name": "Espresso Vivace",
                "lat": 47.6200,
                "lng": -122.3200,
            },
        ],
    }

    result = await tool.run_async(args=args, tool_context=self.tool_context)
    self.assertEqual(result["status"], "success")

    parts = self.tool_context.state[STATE_RENDERED_A2UI_PARTS]
    update_components = parts[1].root.data["updateComponents"]["components"]
    heading_comp = next(
        comp for comp in update_components if comp["id"] == "heading-text"
    )
    self.assertEqual(heading_comp["text"], "### Top Coffee Shops in Seattle")

  async def test_render_local_search_template_validation_failure(self):
    tool = _make_bundle_tool("local_search", catalog=self.catalog)

    # Missing mandatory places
    args = {
        "heading": "Places without places list",
        "summary": "Places without places list",
    }

    result = await tool.run_async(args=args, tool_context=self.tool_context)
    self.assertIn("error", result)
    self.assertIn("Validation failed for tool", result["error"])

  async def test_render_local_search_template_missing_heading_validation_failure(
      self,
  ):
    tool = _make_bundle_tool("local_search", catalog=self.catalog)

    # Missing mandatory heading
    args = {
        "summary": "Places without heading",
        "places": [{"placeId": "1", "name": "P1", "lat": 1.0, "lng": 2.0}],
    }

    result = await tool.run_async(args=args, tool_context=self.tool_context)
    self.assertIn("error", result)
    self.assertIn("Validation failed for tool", result["error"])

  async def test_render_directions_template_success(self):
    tool = _make_bundle_tool("directions", catalog=self.catalog)

    args = {
        "heading": "Driving directions from San Francisco to Oakland",
        "summary": "Commute is 30 minutes.",
        "routes": [{
            "origin": {
                "lat": 37.7749,
                "lng": -122.4194,
                "label": "San Francisco",
                "placeId": "ChIJ_SF",
            },
            "destination": {
                "lat": 37.8044,
                "lng": -122.2712,
                "label": "Oakland",
                "placeId": "ChIJ_OAK",
            },
        }],
        "travel_mode": "driving",
    }

    result = await tool.run_async(args=args, tool_context=self.tool_context)

    self.assertEqual(result["status"], "success")
    self.assertEqual(result["template"], "directions")

    self.assertIn(STATE_RENDERED_A2UI_PARTS, self.tool_context.state)
    parts = self.tool_context.state[STATE_RENDERED_A2UI_PARTS]
    self.assertEqual(len(parts), 3)

    update_components = parts[1].root.data["updateComponents"]["components"]
    root_comp = next(comp for comp in update_components if comp["id"] == "root")
    self.assertEqual(
        root_comp["children"], ["heading-text", "map", "summary-text"]
    )
    heading_comp = next(
        comp for comp in update_components if comp["id"] == "heading-text"
    )
    self.assertEqual(
        heading_comp["text"],
        "### Driving directions from San Francisco to Oakland",
    )
    map_comp = next(comp for comp in update_components if comp["id"] == "map")
    self.assertEqual(map_comp["travelMode"], "driving")
    self.assertEqual(len(map_comp["routes"]), 1)

  async def test_render_directions_template_missing_heading_fails(self):
    tool = _make_bundle_tool("directions", catalog=self.catalog)

    args = {
        "summary": "Commute is 30 minutes.",
        "routes": [{
            "origin": {"lat": 37.7749, "lng": -122.4194, "label": "A"},
            "destination": {"lat": 37.8044, "lng": -122.2712, "label": "B"},
        }],
        "travel_mode": "driving",
    }

    result = await tool.run_async(args=args, tool_context=self.tool_context)
    self.assertIn("error", result)
    self.assertIn("Validation failed for tool", result["error"])

  async def test_render_directions_template_invalid_travel_mode_fails(self):
    tool = _make_bundle_tool("directions", catalog=self.catalog)

    args = {
        "summary": "Commute",
        "routes": [{
            "origin": {"lat": 37.7, "lng": -122.4, "label": "A"},
            "destination": {"lat": 37.8, "lng": -122.3, "label": "B"},
        }],
        "travel_mode": "ROCKET_SHIP",  # Invalid mode
    }

    result = await tool.run_async(args=args, tool_context=self.tool_context)
    self.assertIn("error", result)

  async def test_render_text_only_template_success(self):
    tool = RenderTextOnlyTemplateTool(catalog=self.catalog)

    args = {
        "text": "Hello world from text-only template.",
    }

    result = await tool.run_async(args=args, tool_context=self.tool_context)

    self.assertEqual(result["status"], "success")
    self.assertEqual(result["template"], "text_only")

    self.assertIn(STATE_RENDERED_A2UI_PARTS, self.tool_context.state)
    parts = self.tool_context.state[STATE_RENDERED_A2UI_PARTS]
    self.assertEqual(len(parts), 2)
    text_comp = parts[1].root.data["updateComponents"]["components"][1]
    self.assertEqual(text_comp["text"], "Hello world from text-only template.")

  async def test_template_toolset_returns_tools(self):
    toolset = TemplateToolset(catalog=self.catalog, max_list_size=3)
    tools = await toolset.get_tools()

    self.assertEqual(len(tools), len(toolset.template_registry.bundles) + 1)
    tool_names = [t.name for t in tools]
    self.assertIn("render_local_search_template", tool_names)
    self.assertIn("render_directions_template", tool_names)
    self.assertIn("render_text_only_template", tool_names)

  async def test_template_toolset_defaults_to_maps_catalog_id(self):
    toolset = TemplateToolset(catalog=self.catalog)
    tools = await toolset.get_tools()

    for tool in tools:
      with self.subTest(tool=tool.name):
        self.assertEqual(tool.catalog_id, "a2ui://maps-agentic-ui-catalog.json")

  async def test_template_toolset_propagates_catalog_id(self):
    """A host names its catalog once; every tool in the set must honor it."""
    host_catalog = "https://example.test/host_catalog.json"
    toolset = TemplateToolset(catalog=self.catalog, catalog_id=host_catalog)
    tools = await toolset.get_tools()

    self.assertEqual(len(tools), len(toolset.template_registry.bundles) + 1)
    for tool in tools:
      with self.subTest(tool=tool.name):
        self.assertEqual(tool.catalog_id, host_catalog)

  async def test_template_toolset_with_tool_filter(self):
    toolset = TemplateToolset(
        catalog=self.catalog,
        max_list_size=3,
        tool_filter=[
            "render_local_search_template",
            "render_text_only_template",
        ],
    )
    tools = await toolset.get_tools()

    self.assertEqual(len(tools), 2)
    tool_names = [t.name for t in tools]
    self.assertEqual(
        tool_names,
        ["render_local_search_template", "render_text_only_template"],
    )

  def test_tool_declarations_valid(self):
    tool_ls = _make_bundle_tool("local_search", catalog=self.catalog)
    decl_ls = tool_ls._get_declaration()
    self.assertIsNotNone(decl_ls)
    self.assertEqual(decl_ls.name, "render_local_search_template")

    tool_dir = _make_bundle_tool("directions", catalog=self.catalog)
    decl_dir = tool_dir._get_declaration()
    self.assertIsNotNone(decl_dir)
    self.assertEqual(decl_dir.name, "render_directions_template")

    tool_text = RenderTextOnlyTemplateTool(catalog=self.catalog)
    decl_text = tool_text._get_declaration()
    self.assertIsNotNone(decl_text)
    self.assertEqual(decl_text.name, "render_text_only_template")

  async def test_toolset_tool_descriptions_match_manifest(self):
    toolset = TemplateToolset()
    tools = {tool.name: tool.description for tool in await toolset.get_tools()}
    for bundle in toolset.template_registry.bundles.values():
      tool_name = bundle.render_tool_name
      self.assertIn(tool_name, tools)
      self.assertEqual(tools[tool_name], bundle.effective_tool_description)
    self.assertIn("render_text_only_template", tools)


class TestOnRenderedHook(unittest.IsolatedAsyncioTestCase):
  """The opt-in hook replaces the session-state handoff; the default doesn't."""

  _TEXT_ARGS = {"text": "hello", "surface_id": "text-only-surface-fixed"}

  def setUp(self):
    super().setUp()
    self.tool_context = MockToolContext()
    self.calls = []

  def _record(self, tool_context, messages, data):
    self.calls.append((tool_context, messages, data))

  async def test_hook_receives_messages_and_data(self):
    tool = RenderTextOnlyTemplateTool(on_rendered=self._record)

    result = await tool.run_async(
        args=dict(self._TEXT_ARGS), tool_context=self.tool_context
    )

    self.assertEqual(result["status"], "success")
    self.assertEqual(len(self.calls), 1)
    tool_context, messages, data = self.calls[0]
    self.assertIs(tool_context, self.tool_context)
    self.assertTrue(messages)
    for message in messages:
      self.assertIsInstance(message, dict)
    self.assertEqual(
        messages[0]["createSurface"]["surfaceId"], "text-only-surface-fixed"
    )
    self.assertEqual(data["text"], "hello")

  async def test_hook_messages_match_default_parts(self):
    hooked = RenderTextOnlyTemplateTool(on_rendered=self._record)
    await hooked.run_async(
        args=dict(self._TEXT_ARGS), tool_context=self.tool_context
    )
    default_context = MockToolContext()
    await RenderTextOnlyTemplateTool().run_async(
        args=dict(self._TEXT_ARGS), tool_context=default_context
    )

    default_parts = default_context.state[STATE_RENDERED_A2UI_PARTS]
    self.assertEqual(
        self.calls[0][1], [part.root.data for part in default_parts]
    )

  async def test_hook_suppresses_state_handoff(self):
    tool = RenderTextOnlyTemplateTool(on_rendered=self._record)

    await tool.run_async(
        args=dict(self._TEXT_ARGS), tool_context=self.tool_context
    )

    self.assertEqual(self.tool_context.state, {})

  async def test_default_still_writes_state(self):
    await RenderTextOnlyTemplateTool().run_async(
        args=dict(self._TEXT_ARGS), tool_context=self.tool_context
    )

    self.assertIn(STATE_RENDERED_A2UI_PARTS, self.tool_context.state)
    self.assertIn(
        template_tool.STATE_RENDERED_A2UI_DATA, self.tool_context.state
    )

  async def test_hook_failure_returns_error(self):
    def failing_hook(tool_context, messages, data):
      del tool_context, messages, data
      raise RuntimeError("sink unavailable")

    tool = RenderTextOnlyTemplateTool(on_rendered=failing_hook)

    with self.assertLogs(template_tool.logger, level="ERROR"):
      result = await tool.run_async(
          args=dict(self._TEXT_ARGS), tool_context=self.tool_context
      )

    self.assertIn("error", result)
    self.assertIn("sink unavailable", result["error"])
    self.assertEqual(self.tool_context.state, {})

  async def test_hook_not_called_when_validation_fails(self):
    tool = _make_bundle_tool("local_search", on_rendered=self._record)

    result = await tool.run_async(
        args={"summary": "missing required fields"},
        tool_context=self.tool_context,
    )

    self.assertIn("error", result)
    self.assertEqual(self.calls, [])

  async def test_toolset_propagates_hook_to_every_tool(self):
    toolset = TemplateToolset(on_rendered=self._record)
    tools = await toolset.get_tools()

    self.assertEqual(len(tools), len(toolset.template_registry.bundles) + 1)
    for tool in tools:
      with self.subTest(tool=tool.name):
        self.assertEqual(tool.on_rendered, self._record)

  async def test_toolset_defaults_to_no_hook(self):
    for tool in await TemplateToolset().get_tools():
      with self.subTest(tool=tool.name):
        self.assertIsNone(tool.on_rendered)


class TestBundleHandOff(unittest.IsolatedAsyncioTestCase):
  """The tool hands its bundle to the merger instead of a fresh lookup."""

  async def test_from_bundle_passes_its_bundle_to_the_merger(self):
    """from_bundle() tools forward their bundle to merge_template."""
    bundle = template_registry.TemplateRegistry().get_bundle("local_search")
    assert bundle is not None
    tool = BaseTemplateTool.from_bundle(bundle)
    args = {
        "heading": "Nearby Places",
        "summary": "Here is a coffee shop.",
        "places": [{
            "placeId": "ChIJ111",
            "name": "Espresso Vivace",
            "lat": 47.62,
            "lng": -122.32,
        }],
    }

    with mock.patch.object(
        template_tool, "merge_template", wraps=template_tool.merge_template
    ) as merge:
      result = await tool.run_async(args=args, tool_context=MockToolContext())

    self.assertEqual(result["status"], "success")
    self.assertIs(merge.call_args.kwargs["bundle"], bundle)

  async def test_from_bundle_clamps_max_list_size_and_on_rendered_data(self):
    """Tests that from_bundle caps max_list_size and on_rendered data."""
    captured = []
    tool = _make_bundle_tool(
        "local_search",
        max_list_size=10,
        on_rendered=lambda _ctx, _msgs, data: captured.append(data),
    )
    self.assertEqual(tool.max_list_size, 5)

    places = [
        {
            "placeId": f"ChIJ{i}",
            "name": f"Place {i}",
            "lat": 47.6 + i * 0.01,
            "lng": -122.3,
        }
        for i in range(8)
    ]
    result = await tool.run_async(
        args={
            "heading": "8 Places",
            "summary": "Here are places.",
            "places": places,
        },
        tool_context=MockToolContext(),
    )
    self.assertEqual(result["status"], "success")
    self.assertEqual(len(captured), 1)
    self.assertEqual(len(captured[0]["places"]), 5)
    self.assertEqual(len(captured[0]["markers"]), 5)


if __name__ == "__main__":
  unittest.main()
