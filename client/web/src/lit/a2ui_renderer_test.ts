// Copyright 2026 Google LLC
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import './index';

import {Context} from '@a2ui/lit/v0_9';
import {ContextConsumer, ContextProvider} from '@lit/context';
import {html, LitElement, type TemplateResult} from 'lit';

import {type DefaultMarkdownRenderer, getDefaultMarkdownRenderer, setDefaultMarkdownRenderer} from './default_markdown_renderer';

function attachAncestorMarkdownProvider(host: LitElement):
    ContextProvider<typeof Context.markdown> {
  return new ContextProvider(host, {
    context: Context.markdown,
    initialValue: async (value: string) => `<ancestor>${value}</ancestor>`,
  });
}

class MarkdownContextConsumer extends LitElement {
  private readonly consumer = new ContextConsumer(this, {
    context: Context.markdown,
    subscribe: true,
    callback:
        () => {
          this.requestUpdate();
        },
  });

  get receivedRenderer(): DefaultMarkdownRenderer|undefined {
    return this.consumer.value;
  }

  protected override render(): TemplateResult {
    return html`<slot></slot>`;
  }
}

if (!customElements.get('test-markdown-context-consumer')) {
  customElements.define(
      'test-markdown-context-consumer', MarkdownContextConsumer);
}

class AncestorMarkdownProvider extends LitElement {
  constructor() {
    super();
    attachAncestorMarkdownProvider(this);
  }

  protected override render(): TemplateResult {
    return html`<slot></slot>`;
  }
}

if (!customElements.get('test-ancestor-markdown-provider')) {
  customElements.define(
      'test-ancestor-markdown-provider', AncestorMarkdownProvider);
}

describe('MAUIProviders Markdown context', () => {
  let container: HTMLElement;
  let originalRenderer: ReturnType<typeof getDefaultMarkdownRenderer>;

  beforeEach(() => {
    originalRenderer = getDefaultMarkdownRenderer();
    container = document.createElement('div');
    document.body.appendChild(container);
  });

  afterEach(() => {
    container.remove();
    setDefaultMarkdownRenderer(originalRenderer);
  });

  async function mountProvidersWithConsumer():
      Promise<MarkdownContextConsumer> {
    const providers = document.createElement('maui-providers');
    const consumer = document.createElement('test-markdown-context-consumer') as
        MarkdownContextConsumer;
    providers.appendChild(consumer);
    container.appendChild(providers);
    await consumer.updateComplete;
    return consumer;
  }

  it('registers a default Markdown renderer when importing the main entrypoint',
     async () => {
       const consumer = await mountProvidersWithConsumer();

       expect(getDefaultMarkdownRenderer()).toBeDefined();
       expect(typeof consumer.receivedRenderer).toBe('function');
     });

  it('forwards markdown and options to the registered default renderer',
     async () => {
       const customSpy =
           jasmine.createSpy<DefaultMarkdownRenderer>('customMarkdownRenderer')
               .and.resolveTo('<b>rendered</b>');
       setDefaultMarkdownRenderer(customSpy);

       const consumer = await mountProvidersWithConsumer();
       const options = {tagClassMap: {p: ['body-copy']}};
       const result = await consumer.receivedRenderer!('**hi**', options);

       expect(customSpy).toHaveBeenCalledOnceWith('**hi**', options);
       expect(result).toBe('<b>rendered</b>');
     });

  it('leaves Context.markdown unprovided when default renderer is unset so ancestor context passes through',
     async () => {
       setDefaultMarkdownRenderer(undefined);
       const ancestor =
           document.createElement('test-ancestor-markdown-provider') as
           AncestorMarkdownProvider;
       const providers = document.createElement('maui-providers');
       const consumer =
           document.createElement('test-markdown-context-consumer') as
           MarkdownContextConsumer;
       providers.appendChild(consumer);
       ancestor.appendChild(providers);
       container.appendChild(ancestor);

       await consumer.updateComplete;
       const rendered = await consumer.receivedRenderer!('hello');

       expect(rendered).toBe('<ancestor>hello</ancestor>');
     });

  it('provides undefined when both default renderer and ancestor context are absent',
     async () => {
       setDefaultMarkdownRenderer(undefined);

       const consumer = await mountProvidersWithConsumer();

       expect(consumer.receivedRenderer).toBeUndefined();
     });
});
