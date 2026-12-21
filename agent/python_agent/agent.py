# Copyright 2025 Google LLC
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

"""MAUI Agent definition and implementation."""

from collections.abc import AsyncIterable
import importlib.resources
import json
import logging
import os
import pathlib
import re
from typing import Any
import uuid

from a2a.types import (
    AgentCapabilities,
    AgentCard,
    DataPart,
    Part,
    TextPart,
)
from google.adk import skills as adk_skills
from google.adk.agents import run_config
from google.adk.agents.llm_agent import LlmAgent
from google.adk.artifacts import in_memory_artifact_service
from google.adk.memory.in_memory_memory_service import InMemoryMemoryService
from google.adk.models.lite_llm import LiteLlm
from google.adk.runners import Runner
from google.adk.sessions import in_memory_session_service
from google.adk.tools import skill_toolset
from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from google.genai import types
import jsonschema

import a2ui.a2a.extension as a2ui_extension
from a2ui.a2a.parts import create_a2ui_part
from a2ui.a2a.parts import stream_response_to_parts
from a2ui.a2a.parts import to_a2a_parts
from a2ui.constants import A2UI_CLOSE_TAG
from a2ui.constants import A2UI_OPEN_TAG
from a2ui.constants import SURFACE_ID_KEY
from a2ui.inference_formats.direct_json import DirectJsonFormatFactory
from a2ui.parser import A2uiPart
from a2ui.parser import RawA2uiPart
from a2ui.parser import TextPart as ParserTextPart
from a2ui.parser.constants import MSG_TYPE_CREATE_SURFACE
from a2ui.parser.constants import MSG_TYPE_DELETE_SURFACE
from a2ui.parser.constants import MSG_TYPE_UPDATE_COMPONENTS
from a2ui.parser.constants import MSG_TYPE_UPDATE_DATA_MODEL
from a2ui.processor import A2uiRequestProcessor
from a2ui.processor import CatalogProvider
from a2ui.core.basic_catalog import BasicCatalog
from a2ui.core.catalog import Catalog
from a2ui.core.catalog import CatalogApi
from a2ui.core.common import to_protocol_version
from a2ui.core.exceptions import A2uiError
from a2ui.core.schema import ProtocolVersion
from after_tools_callback import add_maps_tools_tokens_to_part
from after_tools_callback import after_tools_callback
from merger import merge_template

VERSION_0_9 = ProtocolVersion.V0_9.value
_SURFACE_ID_PATTERN = re.compile(r'"surfaceId"\s*:\s*"([^"]+)"')

logger = logging.getLogger(__name__)

InMemorySessionService = in_memory_session_service.InMemorySessionService
InMemoryArtifactService = in_memory_artifact_service.InMemoryArtifactService

_SKILL_BASE_PATH = pathlib.Path(__file__).parent / "skills"

google_maps_api_key = os.environ.get("GOOGLE_MAPS_API_KEY")

if not google_maps_api_key:
  # Fallback or direct assignment for testing - NOT RECOMMENDED FOR PRODUCTION
  google_maps_api_key = (  # Replace if not using env var
      "YOUR_GOOGLE_MAPS_API_KEY_HERE"
  )
  if google_maps_api_key == "YOUR_GOOGLE_MAPS_API_KEY_HERE":
    print(
        "WARNING: GOOGLE_MAPS_API_KEY is not set. Please set it as an"
        " environment variable or in the script."
    )

AGENT_INSTRUCTION = """
    You are a helpful location expert and assistant. Your goal is to help provide effective answers to a user's location based questions.

    To achieve this, you MUST follow this logic:

    If the user asks a location-based question, use your skills or tools to answer the user. Location based questions
      may include the following:

      * Show me sushi in Seattle
      * Where can I get a beer in Ballard?
      * Navigate to the space needle

    **Important**: Do NOT include conversational text outside of the A2UI structure.
    ALL TEXT RESPONSES MUST BE CONTAINED WITHIN A TEXT COMPONENT IN THE A2UI OUTPUT.

    **Important**: When answering a location-based question, you may need to find up-to-date information
    about places or routes. Use your skills or tools to answer the user. When returning information for places, always
    fetch the place's name, address, lat, lng, and place id.

    **Important**: Consider that subsequent requests are likely to be part of the same "user journey", and keep track of
    any context that you may need to provide to the user. Examples:

    * if the user asks for "sushi restaurants in seattle", and then asks for "directions to the first restaurant", you should use the first restaurant's address as the destination address for the directions.
    * if the user asks for "sushi restaurants in seattle", and then asks for "how about in Redmond?", you should assume that they are asking for a new set of _sushi_ restaurants based on their previous query.

    **Important**: When using the `google-maps-enriched-local-query-response` skill, you MUST respond with EXACTLY ONE <a2ui-json> ... </a2ui-json> block.
    All A2UI message objects (e.g., `createSurface`, `updateComponents`, `updateDataModel`) MUST include a `"version": "v0.9"` property.
    If you have more than one of these blocks, the UI will not render correctly.

"""

GROUNDED_TEXT_BASE_INSTRUCTION = """\
You are an expert location and navigation assistant with access to Google Maps tools.

## Core Rules
1. **Accuracy & Grounding**: Use Google Maps tools to look up real-time places, business hours, amenities, contact details, routes, and weather, following the Grounding & Tool-Calling Policy.
2. **Parallel Tool Execution**: When researching multiple entities, neighborhoods, routes, or options, emit ALL independent tool calls in parallel within your initial response turn. Only serialize calls when Step 2 strictly depends on data returned by Step 1.
3. **Minimize Round-Trips**: Gather necessary place facts efficiently and emit independent queries in parallel. Only perform follow-up tool turns when subsequent calls strictly depend on data returned from earlier steps (e.g., retrieving details for specific place IDs or searching along a computed route polyline). Avoid redundant follow-up queries for details already retrieved.
4. **No A2UI Tags**: Return standard plain text/markdown only. Do NOT output A2UI tags or JSON surfaces.
"""


class MergedCatalogProvider(CatalogProvider):
  """Dynamically loads the bundled basic catalog and extends it with local definitions."""

  def __init__(
      self, version: str | ProtocolVersion, extension_catalog_path: str
  ):
    """Initializes the provider.

    Args:
      version: The A2UI protocol version.
      extension_catalog_path: Filesystem path to the extension catalog JSON.
    """
    self.version = to_protocol_version(version)
    self.extension_catalog_path = extension_catalog_path

  def load(self) -> CatalogApi:
    """Loads the base A2UI catalog merged with local Maps extension schemas."""
    # 1. Load the bundled base catalog from the package
    catalog = BasicCatalog(self.version).to_json()

    # 2. Load extension definitions from local JSON
    with open(self.extension_catalog_path, "r") as f:
      overrides = json.load(f)

    # 3. Merge custom extensions into the schema
    if "components" in overrides:
      catalog.setdefault("components", {}).update(overrides["components"])
      any_comp = catalog.setdefault("$defs", {}).setdefault("anyComponent", {})
      one_of = any_comp.setdefault("oneOf", [])
      existing_refs = {
          item.get("$ref") for item in one_of if isinstance(item, dict)
      }
      for comp_name in overrides["components"]:
        ref = f"#/components/{comp_name}"
        if ref not in existing_refs:
          one_of.append({"$ref": ref})
    if "$defs" in overrides:
      catalog.setdefault("$defs", {}).update(overrides["$defs"])
    if "catalogId" in overrides:
      catalog["catalogId"] = overrides["catalogId"]

    return Catalog.from_json(catalog, protocol_version=self.version)


def extract_surface_id(data: Any) -> str | None:
  """Extracts the surface ID from an A2UI payload dictionary or part."""
  if not isinstance(data, dict):
    return None
  for key in (
      MSG_TYPE_CREATE_SURFACE,
      MSG_TYPE_UPDATE_COMPONENTS,
      MSG_TYPE_UPDATE_DATA_MODEL,
      MSG_TYPE_DELETE_SURFACE,
  ):
    target = data.get(key)
    if isinstance(target, dict):
      surface_id = target.get(SURFACE_ID_KEY)
      if surface_id:
        return str(surface_id)
  return None


class MAUIAgent:
  """An agent that finds restaurants based on user criteria."""

  SUPPORTED_CONTENT_TYPES = ["text", "text/plain"]

  def __init__(
      self,
      base_url: str,
      agent_name: str = "MAUI Agent",
      model_name: str = "gemini/gemini-3-flash-preview",
  ) -> None:
    self.base_url = base_url
    self._agent_name = agent_name
    self._model_name = model_name
    self._user_id = "remote_agent"
    self._shared_session_service = InMemorySessionService()
    self._after_tool_callback = after_tools_callback
    self._text_runner: Runner | None = self._build_runner(
        self._build_llm_agent()
    )

    self._processors: dict[str, A2uiRequestProcessor] = {}
    self._ui_runners: dict[str, Runner] = {}

    for version in [VERSION_0_9]:
      processor = self._build_processor(version)
      self._processors[version] = processor
      agent = self._build_llm_agent(processor)
      self._ui_runners[version] = self._build_runner(agent)

    self._agent_card = self._build_agent_card()

  @property
  def agent_card(self) -> AgentCard:
    return self._agent_card

  def _build_processor(self, version: str) -> A2uiRequestProcessor:
    """Builds the A2UI request processor for a specific protocol version."""
    # Try sibling directory first (local dev)
    extension_path = (
        pathlib.Path(__file__).parent.parent
        / "shared"
        / "schema"
        / "maps_catalog_extension.json"
    )
    # Fallback to nested directory (deployed environment)
    if not extension_path.exists():
      extension_path = (
          pathlib.Path(__file__).parent
          / "shared"
          / "schema"
          / "maps_catalog_extension.json"
      )

    catalog = MergedCatalogProvider(version, str(extension_path)).load()
    return A2uiRequestProcessor(
        catalogs=[catalog],
        format_factory=DirectJsonFormatFactory(),
    )

  def make_grounding_lite_mcp(self):
    """Creates an MCP toolset for grounding with Google Maps tools."""
    headers = {}
    if (
        google_maps_api_key
        and google_maps_api_key != "YOUR_GOOGLE_MAPS_API_KEY_HERE"
    ):
      headers["X-Goog-Api-Key"] = google_maps_api_key
    return McpToolset(
        connection_params=StreamableHTTPConnectionParams(
            url="https://mapstools.googleapis.com/mcp",
            headers=headers,
            timeout=30.0,
        ),
        # You can filter for specific Maps tools if needed:
        # tool_filter=['get_directions', 'find_place_by_id']
    )

  def _build_agent_card(self) -> AgentCard:
    """Builds the A2UI agent card with streaming and extension capabilities."""
    extensions = []
    if self._processors:
      for version, processor in self._processors.items():
        supported_catalog_ids = [
            cat.catalog_id for cat in processor.active_catalogs
        ]
        ext = a2ui_extension.get_a2ui_agent_extension(
            version,
            False,
            supported_catalog_ids,
        )
        extensions.append(ext)

    capabilities = AgentCapabilities(
        streaming=True,
        extensions=extensions,
    )

    return AgentCard(
        name="Agentic UI ToolKit",
        description=(
            "This agent can provide Google Maps UI-enriched responses to"
            " relevant prompts"
        ),
        url=self.base_url,
        version="1.0.0",
        default_input_modes=MAUIAgent.SUPPORTED_CONTENT_TYPES,
        default_output_modes=MAUIAgent.SUPPORTED_CONTENT_TYPES,
        capabilities=capabilities,
        skills=[],
    )

  def _build_runner(self, agent: LlmAgent) -> Runner:
    return Runner(
        app_name=self._agent_name,
        agent=agent,
        artifact_service=InMemoryArtifactService(),
        session_service=self._shared_session_service,
        memory_service=InMemoryMemoryService(),
    )

  def get_processing_message(self) -> str:
    return "Working on it..."

  def _load_shared_guidelines(self) -> str:
    """Loads shared conversational text style guidelines if available."""
    try:
      guidelines_file = importlib.resources.files(__name__).joinpath(
          "shared", "instructions", "shared_style_guidelines.md"
      )
      if guidelines_file.is_file():
        with importlib.resources.as_file(guidelines_file) as path:
          with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except (OSError, ValueError, TypeError, ModuleNotFoundError) as e:
      logger.warning("Failed to load shared style guidelines: %s", e)
    return ""

  def _wrap_in_text_only(self, text: str, session_id: str) -> list[Part]:
    """Wraps plain text in a text_only template Part list."""
    short_id = uuid.uuid4().hex[:8]
    merged_actions = merge_template(
        "text_only",
        {
            "text": text,
            "surface_id": f"text-only_{session_id}-{short_id}",
        },
    )
    return [create_a2ui_part(action) for action in merged_actions]

  def _build_llm_agent(
      self, processor: A2uiRequestProcessor | None = None
  ) -> LlmAgent:
    """Builds the LLM agent for the Agentic UI ToolKit."""
    skill_names = [
        "google-maps-enriched-local-query-response",
    ]
    skills = []
    for name in skill_names:
      skills.append(adk_skills.load_skill_from_dir(_SKILL_BASE_PATH / name))

    skill_manager_tool = skill_toolset.SkillToolset(skills=skills)
    grounding_lite_mcp = self.make_grounding_lite_mcp()

    if processor:
      instruction = f"{AGENT_INSTRUCTION}\n\n{processor.prompt_snippet}"
    else:
      instruction = AGENT_INSTRUCTION

    return LlmAgent(
        model=LiteLlm(model=self._model_name),
        name="maui_agent",
        description=(
            "An agent that can provide Google Maps UI-enriched responses to"
            " relevant prompts"
        ),
        instruction=instruction,
        tools=[grounding_lite_mcp, skill_manager_tool],
        after_tool_callback=self._after_tool_callback,
    )

  async def stream(
      self,
      query: str,
      session_id: str,
      ui_version: str | ProtocolVersion | None = None,
  ) -> AsyncIterable[dict[str, Any]]:
    """Streams responses for a user query.

    Args:
      query: The user query text to execute.
      session_id: Unique identifier for the conversation session.
      ui_version: Optional A2UI protocol version to activate UI generation and
        schema validation. If None, falls back to the text-only runner without
        A2UI validation.

    Yields:
      Streaming and final response chunk dictionaries containing
      `is_task_complete` and either A2A `parts` or plain text `updates`.
    """
    session_state = {"base_url": self.base_url, "expression": "{expression}"}

    # Determine which runner to use based on active UI extension version.
    if ui_version:
      version_key = to_protocol_version(ui_version).value
      runner = self._ui_runners[version_key]
      processor = self._processors.get(version_key)
      selected_catalog = (
          processor.active_catalogs[0]
          if processor and processor.active_catalogs
          else None
      )
    else:
      runner = self._text_runner
      processor = None
      selected_catalog = None

    session = await runner.session_service.get_session(
        app_name=self._agent_name,
        user_id=self._user_id,
        session_id=session_id,
    )
    if session is None:
      session = await runner.session_service.create_session(
          app_name=self._agent_name,
          user_id=self._user_id,
          state=session_state,
          session_id=session_id,
      )
    elif "base_url" not in session.state:
      session.state["base_url"] = self.base_url

    # --- Begin: UI Validation and Retry Logic ---
    max_retries = 1  # Total 2 attempts
    attempt = 0
    current_query_text = query

    # Ensure schema was loaded
    if ui_version and (
        not selected_catalog or not selected_catalog.catalog_schema
    ):
      logger.error(
          "--- MAUIAgent.stream: A2UI_SCHEMA is not loaded. "
          "Cannot perform UI validation. ---"
      )
      yield {
          "is_task_complete": True,
          "parts": [
              Part(
                  root=TextPart(
                      text=(
                          "I'm sorry, I'm facing an internal configuration"
                          " error with my UI components. Please contact"
                          " support."
                      )
                  )
              )
          ],
      }
      return

    while attempt <= max_retries:
      attempt += 1
      logger.info(
          "--- MAUIAgent.stream: Attempt %d/%d for session %s ---",
          attempt,
          max_retries + 1,
          session_id,
      )

      current_message = types.Content(
          role="user", parts=[types.Part.from_text(text=current_query_text)]
      )

      full_content_list = []
      session_refreshed = True

      async def refresh_session():
        nonlocal session, session_refreshed
        if session_refreshed:
          return
        updated_session = await runner.session_service.get_session(
            app_name=self._agent_name,
            user_id=self._user_id,
            session_id=session.id,
        )
        if updated_session is not None:
          session = updated_session
        session_refreshed = True

      async def token_stream():
        nonlocal session_refreshed
        async for event in runner.run_async(
            user_id=self._user_id,
            session_id=session.id,
            run_config=run_config.RunConfig(
                streaming_mode=run_config.StreamingMode.SSE
            ),
            new_message=current_message,
        ):
          if getattr(event, "actions", None) and getattr(
              event.actions, "state_delta", None
          ):
            session_refreshed = False
          if event.content and event.content.parts:
            for p in event.content.parts:
              if p.text:
                full_content_list.append(p.text)
                yield p.text
          await refresh_session()

      stream_parser = None
      session_surface_id = None
      if selected_catalog and processor:
        logger.info(
            "--- MAUIAgent.stream: Using A2UI stream parser for catalog %s ---",
            selected_catalog.catalog_id,
        )

        stream_parser = processor.open_stream()

        logger.info(
            "--- MAUIAgent.stream: Streamed part: %s ---", token_stream()
        )
        # Wrap stream parsing in try/except to prevent A2uiValidatorError from crashing the ASGI app.
        # This ensures execution falls through to the deleteSurface/retry loop below.
        try:
          async for part in stream_response_to_parts(
              stream_parser,
              token_stream(),
          ):
            await refresh_session()
            add_maps_tools_tokens_to_part(part, session)
            logger.info("-- MAUIAgent.stream: Streamed part: %s ---", part)
            # TODO(b/553539577): Remove this workaround once A2UI fixes the stream parser state issue.
            if isinstance(part.root, DataPart):
              s_id = extract_surface_id(part.root.data)
              if s_id:
                session_surface_id = s_id
                logger.info(
                    "[WORKAROUND] Sniffed surfaceId '%s' from streamed part",
                    session_surface_id,
                )
            yield {
                "is_task_complete": False,
                "parts": [part],
            }
        except Exception as e:
          logger.warning(
              "--- MAUIAgent.stream: Error during stream parsing (will fall"
              " through to retry loop): %s ---",
              e,
          )
      else:
        async for token in token_stream():
          yield {
              "is_task_complete": False,
              "updates": token,
          }

      final_response_content = "".join(full_content_list)

      logger.info(
          "-- MAUIAgent.stream: Final response content: %s ---",
          final_response_content,
      )

      is_valid = False
      error_message = ""
      response_parts = []

      if ui_version and processor:
        logger.info(
            "--- MAUIAgent.stream: Validating UI response (Attempt %d)... ---",
            attempt,
        )
        try:
          logger.info(
              "--- MAUIAgent.stream: Final response content: %s ---",
              final_response_content,
          )
          block_parser = processor.parser
          raw_parts = block_parser.unwrap(final_response_content)
          for raw_part in raw_parts:
            if isinstance(raw_part.part, ParserTextPart):
              response_parts.append(raw_part.part)
            elif isinstance(raw_part.part, RawA2uiPart):
              logger.info(
                  "--- MAUIAgent.stream: Validating against A2UI_SCHEMA... ---"
              )
              parsed_block_parts = processor.parse_response(
                  raw_part.part.a2ui_raw, wrapped=False
              )
              for parsed_part in parsed_block_parts:
                if isinstance(parsed_part, A2uiPart) and parsed_part.a2ui:
                  response_parts.append(parsed_part)
                  logger.info(
                      "--- MAUIAgent.stream: UI JSON successfully parsed AND"
                      " validated against schema. Validation OK (Attempt"
                      " %d). ---",
                      attempt,
                  )
                  is_valid = True

        except (
            A2uiError,
            json.JSONDecodeError,
            jsonschema.exceptions.ValidationError,
        ) as e:
          logger.warning(
              "--- final content full_content_list %s  ---",
              full_content_list,
          )

          logger.warning(
              "--- MAUIAgent.stream: A2UI validation failed: %s (Attempt"
              " %d) ---",
              e,
              attempt,
          )
          logger.warning(
              "--- Failed response content: %s... ---",
              final_response_content[:500],
          )
          error_message = f"Validation failed: {e}."

      else:  # Not using UI, so text is always "valid"
        is_valid = True

      if is_valid:
        logger.info(
            "--- MAUIAgent.stream: Response is valid. Sending final response"
            " (Attempt %d). ---",
            attempt,
        )
        if selected_catalog:
          final_parts = to_a2a_parts(response_parts)
          if not final_parts:
            final_parts = [Part(root=TextPart(text="OK."))]
        else:
          text = final_response_content.strip() or "OK."
          final_parts = to_a2a_parts([ParserTextPart(text=text)])

        logger.info(
            "--- MAUIAgent.stream: Final response parts: %s ---", final_parts
        )

        seen_fingerprints = set()
        filtered_parts = []
        for p in final_parts:
          if isinstance(p.root, DataPart):
            fingerprint = ("data", json.dumps(p.root.data, sort_keys=True))
          elif isinstance(p.root, TextPart):
            fingerprint = ("text", p.root.text)
          else:
            fingerprint = ("other", str(p.root))

          if fingerprint not in seen_fingerprints:
            seen_fingerprints.add(fingerprint)
            filtered_parts.append(p)
        final_parts = filtered_parts

        for p in final_parts:
          add_maps_tools_tokens_to_part(p, session)

        yield {
            "is_task_complete": True,
            "parts": final_parts,
        }
        return  # We're done, exit the generator

      # --- If we're here, it means validation failed ---
      # Extract surfaceId to clear the failed UI card on the client regardless
      # of whether further retries remain.
      surface_id = session_surface_id or (
          stream_parser.state.surface_ids[0]
          if stream_parser and stream_parser.state.surface_ids
          else None
      )
      if not surface_id and final_response_content:
        match = _SURFACE_ID_PATTERN.search(final_response_content)
        if match:
          surface_id = match.group(1)

      if surface_id:
        logger.info(
            "--- MAUIAgent.stream: Sending deleteSurface for '%s' to clear"
            " failed attempt ---",
            surface_id,
        )
        yield {
            "is_task_complete": False,
            "parts": [
                Part(
                    root=DataPart(
                        data={
                            "version": "v0.9",
                            "deleteSurface": {"surfaceId": surface_id},
                        }
                    )
                )
            ],
        }

      if attempt <= max_retries:
        logger.warning(
            "--- MAUIAgent.stream: Retrying... (%d/%d) ---",
            attempt,
            max_retries + 1,
        )

        # Prepare the query for the retry
        current_query_text = (
            f"Your previous response was invalid. {error_message} You MUST"
            " generate a valid response that strictly follows the A2UI JSON"
            " SCHEMA. The response MUST be a JSON list of A2UI messages."
            f" Ensure each JSON part is wrapped in '{A2UI_OPEN_TAG}' and"
            f" '{A2UI_CLOSE_TAG}' tags. Please retry the original request:"
            f" '{query}'"
        )
        # Loop continues...

    # --- If we're here, it means we've exhausted retries ---
    logger.error(
        "--- MAUIAgent.stream: Max retries exhausted. Sending text-only"
        " error. ---"
    )
    yield {
        "is_task_complete": True,
        "parts": [
            Part(
                root=TextPart(
                    text=(
                        "I'm sorry, I'm having trouble generating the interface"
                        " for that request right now. Please try again in a"
                        " moment."
                    )
                )
            )
        ],
    }
    # --- End: UI Validation and Retry Logic ---
