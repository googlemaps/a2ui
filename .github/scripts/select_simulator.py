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

"""Selects (or creates) an iPhone simulator for the active Xcode.

Picks the newest installed iOS runtime that the active Xcode can target, i.e.
whose major.minor version is at most that of the active Xcode's iOS Simulator
SDK (patch releases of that minor version are allowed). Runner images can
have runtimes installed for other (newer) Xcodes, which the active Xcode
rejects as a test destination.

Used by .github/workflows/ios-ci.yml (and shared with googlemaps-samples/a2ui).
On success, prints only the simulator UDID to stdout; all diagnostics go to
stderr.

Exit codes:
  0: Success; UDID printed to stdout.
  1: An `xcrun` invocation failed.
  2: No available iOS Simulator runtime usable by the active Xcode is installed.
  3: The selected iOS runtime has no iPhone device type to create a simulator.
  4: Unexpected error (e.g. malformed `simctl` output or SDK version);
     traceback on stderr.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import json
import re
import subprocess
import sys
import traceback
from typing import Any

# Preferred model, so the test device stays stable across runner image updates
# as long as the runtime supports it. Falls back to any iPhone otherwise.
PREFERRED_DEVICE_NAME = "iPhone 16"

EXIT_XCRUN_FAILED = 1
EXIT_NO_RUNTIME = 2
EXIT_NO_IPHONE_TYPE = 3
EXIT_UNEXPECTED = 4

_SDK_VERSION_RE = re.compile(r"\d+(\.\d+)*")

# Free-form JSON object parsed from `xcrun simctl list -j`.
JsonObject = Mapping[str, Any]


def log(message: str) -> None:
  """Writes a diagnostic message to stderr."""
  print(message, file=sys.stderr)


def xcrun(*args: str) -> str:
  """Runs `xcrun <args>` and returns stdout, exiting 1 on failure."""
  cmd = ["xcrun", *args]
  try:
    return subprocess.run(
        cmd, check=True, capture_output=True, text=True
    ).stdout
  except subprocess.CalledProcessError as e:
    log(f"`{' '.join(cmd)}` failed with exit code {e.returncode}:")
    log(e.stderr)
    sys.exit(EXIT_XCRUN_FAILED)


def simctl(*args: str) -> str:
  """Runs `xcrun simctl <args>` and returns stdout, exiting 1 on failure."""
  return xcrun("simctl", *args)


def version_key(version: str) -> tuple[int, ...]:
  """Parses a dotted version string into a sortable tuple of integers.

  Non-numeric components (e.g. "0b1" in a beta runtime) sort as 0. Beta
  runtimes are not expected on GitHub-hosted runners.

  Args:
    version: Dotted version string such as "18.5.1".

  Returns:
    Tuple of integer components for version comparison.
  """
  return tuple(
      int(part) if part.isdigit() else 0 for part in version.split(".")
  )


def major_minor(version: str) -> tuple[int, int]:
  """Returns the (major, minor) components of a dotted version string."""
  parts = version_key(version) + (0, 0)
  return (parts[0], parts[1])


def is_ios_runtime(runtime: JsonObject) -> bool:
  """Returns True if the simctl runtime entry is an available iOS runtime."""
  name = runtime.get("name", "")
  return bool(runtime.get("isAvailable")) and (
      runtime.get("platform") == "iOS"
      or (isinstance(name, str) and name.startswith("iOS"))
  )


def pick_existing_device(devices: Sequence[JsonObject]) -> JsonObject | None:
  """Picks an available iPhone simulator from existing runtime devices.

  Args:
    devices: Simulator device entries for a runtime from `simctl list -j`.

  Returns:
    The preferred available iPhone device if present, otherwise the first
    available iPhone device, or None if no available iPhone simulator exists.
  """
  iphones = [
      device
      for device in devices
      if device.get("isAvailable")
      and isinstance(device.get("name"), str)
      and device["name"].startswith("iPhone")
  ]
  for device in iphones:
    if device.get("name") == PREFERRED_DEVICE_NAME:
      return device
  return iphones[0] if iphones else None


def pick_device_type(runtime: JsonObject) -> JsonObject | None:
  """Picks a supported iPhone device type for creating a new simulator.

  Args:
    runtime: Runtime entry from `simctl list -j`.

  Returns:
    The preferred iPhone device type if supported by the runtime, otherwise the
    last listed iPhone device type (typically the newest model), or None if the
    runtime has no supported iPhone device types.
  """
  iphones = [
      device_type
      for device_type in runtime.get("supportedDeviceTypes", [])
      if device_type.get("productFamily") == "iPhone"
  ]
  for device_type in iphones:
    if device_type.get("name") == PREFERRED_DEVICE_NAME:
      return device_type
  # simctl lists device types oldest-first in practice (not documented), so
  # the last entry is normally the newest iPhone model.
  return iphones[-1] if iphones else None


def main() -> int:
  """Selects or creates a compatible iPhone simulator and prints its UDID.

  Returns:
    Process exit code (0 on success, or an EXIT_* error code).

  Raises:
    ValueError: If xcrun reports an unexpected iOS Simulator SDK version.
  """
  sdk_version = xcrun("--sdk", "iphonesimulator", "--show-sdk-version").strip()
  if not _SDK_VERSION_RE.fullmatch(sdk_version):
    raise ValueError(f"Unexpected iOS Simulator SDK version: {sdk_version!r}")
  max_version = major_minor(sdk_version)
  log(f"Active Xcode iOS Simulator SDK: {sdk_version}")

  data = json.loads(simctl("list", "-j"))
  runtimes = sorted(
      (
          runtime
          for runtime in data.get("runtimes", [])
          if is_ios_runtime(runtime)
          and major_minor(runtime.get("version", "0")) <= max_version
      ),
      key=lambda runtime: version_key(runtime.get("version", "0")),
      reverse=True,
  )
  if not runtimes:
    log(
        "No available iOS Simulator runtime usable by the active Xcode"
        f" (iOS {sdk_version} or older) is installed."
    )
    return EXIT_NO_RUNTIME
  runtime = runtimes[0]

  device = pick_existing_device(
      data.get("devices", {}).get(runtime["identifier"], [])
  )
  if device:
    log(f"Selected {device['name']} on {runtime['name']}")
    print(device["udid"])
    return 0

  device_type = pick_device_type(runtime)
  if not device_type:
    log(f"{runtime['name']} has no supported iPhone device type.")
    return EXIT_NO_IPHONE_TYPE
  # Named after the device type so that pick_existing_device reuses it on
  # later runs on the same machine.
  device_name = device_type.get("name", "iPhone")
  log(
      f"Creating {device_name} ({device_type['identifier']}) on"
      f" {runtime['name']}"
  )
  print(
      simctl(
          "create",
          device_name,
          device_type["identifier"],
          runtime["identifier"],
      ).strip()
  )
  return 0


if __name__ == "__main__":
  try:
    sys.exit(main())
  # Catch all unexpected failures at the CLI boundary so ios-ci.yml always
  # receives EXIT_UNEXPECTED and a diagnostic traceback on stderr.
  except Exception:  # pylint: disable=broad-exception-caught
    traceback.print_exc()
    sys.exit(EXIT_UNEXPECTED)
