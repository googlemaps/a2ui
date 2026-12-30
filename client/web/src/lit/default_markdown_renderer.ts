/*
 Copyright 2026 Google LLC

 Licensed under the Apache License, Version 2.0 (the "License");
 you may not use this file except in compliance with the License.
 You may obtain a copy of the License at

      https://www.apache.org/licenses/LICENSE-2.0

 Unless required by applicable law or agreed to in writing, software
 distributed under the License is distributed on an "AS IS" BASIS,
 WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 See the License for the specific language governing permissions and
 limitations under the License.
 */

import type * as Types from '@a2ui/web_core/types/types';

/**
 * Signature for the default Markdown renderer supplied by `<maui-providers>`.
 */
export type DefaultMarkdownRenderer = (
    markdown: string,
    options?: Types.MarkdownRendererOptions,
    ) => Promise<string>;

let defaultMarkdownRenderer: DefaultMarkdownRenderer|undefined;

/**
 * Registers the default Markdown renderer for `<maui-providers>` (internal
 * package-entrypoint hook; can retire in favor of `@a2ui/web_core`'s
 * `setMarkdownRenderer` once `package.json` updates `@a2ui/web_core` to
 * `>=0.12.0`).
 */
export function setDefaultMarkdownRenderer(
    renderer: DefaultMarkdownRenderer|undefined,
    ): void {
  defaultMarkdownRenderer = renderer;
}

/** Returns the currently registered default Markdown renderer, if any. */
export function getDefaultMarkdownRenderer(): DefaultMarkdownRenderer|
    undefined {
  return defaultMarkdownRenderer;
}
