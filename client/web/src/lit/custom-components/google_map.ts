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

import {A2uiController, A2uiLitElement} from '@a2ui/lit/v0_9';
import {structuralStyles} from '@a2ui/web_core/v0_8';
import {ComponentApi, DynamicNumberSchema, DynamicStringSchema} from '@a2ui/web_core/v0_9';
import {ContextConsumer} from '@lit/context';
import {adoptStyles, css, html, LitElement, nothing, PropertyValues} from 'lit';
import {customElement, property} from 'lit/decorators.js';
import {styleMap} from 'lit/directives/style-map.js';
import {z} from 'zod';

import {AnchorMarker} from './anchor_marker';
import {attributionIdsContext, attributionIdsConverter, resolveAttributionIds} from './attribution';
import {loadMapsLibrary} from './maps_api_loader';
import {MarkerElementOptions, PLACE_PIN_MARKER_STYLES, PlacePinMarker} from './place_pin_marker';

const sheet = new CSSStyleSheet();
sheet.replaceSync(structuralStyles);

enum UIStrings {
  MAP_VIEW = 'Map View',
}

interface RouteLike {
  origin: Partial<MapPinProps>;
  destination: Partial<MapPinProps>;
}

function isFiniteCoordinate < T extends {
  lat?: number;
  lng?: number
}
> (
      point: T|null|undefined,
      ): point is T&{
  lat: number;
  lng: number
}
{
  return !!point && typeof point.lat === 'number' &&
      Number.isFinite(point.lat) && typeof point.lng === 'number' &&
      Number.isFinite(point.lng);
}

function formatRouteEndpoint(pin: Partial<MapPinProps>): string {
  const raw = typeof pin.placeId === 'string' ? pin.placeId.trim() : '';
  const placeId = raw.replace(/^places\//, '').trim();
  if (placeId) {
    return `places/${placeId}`;
  }
  if (isFiniteCoordinate(pin)) {
    return `${pin.lat},${pin.lng}`;
  }
  return '';
}

function getRouteKey(
    route: RouteLike,
    travelMode: string|null|undefined,
    ): string {
  return `${formatRouteEndpoint(route.origin)}|${
      formatRouteEndpoint(route.destination)}|${travelMode ?? ''}`;
}

let nextMarkerId = 0;

const LatLngSchema = z.object({
                        lat: DynamicNumberSchema,
                        lng: DynamicNumberSchema,
                      }).strict();

const DynamicLatLngSchema = z.union([
  LatLngSchema,
  z.object({path: z.string()}).strict(),
]);

const MapPinSchema = z.object({
                        lat: DynamicNumberSchema,
                        lng: DynamicNumberSchema,
                        label: DynamicStringSchema,
                        placeId: DynamicStringSchema.optional(),
                        placePrimaryType: DynamicStringSchema.optional(),
                      }).strict();

const AnchorMarkerSchema = z.union([
  MapPinSchema.extend({
    label: DynamicStringSchema.optional(),
  }),
  z.object({path: z.string()}).strict(),
]);

/** Declared so Closure Compiler does not rename MapPin schema keys. */
export declare interface MapPinProps {
  lat: number;
  lng: number;
  label?: string;
  placeId?: string;
  placePrimaryType?: string;
}

/** Declared so Closure Compiler does not rename GoogleMap schema keys. */
export declare interface GoogleMapProps {
  center?: {lat: number; lng: number};
  zoom?: number;
  tilt?: number;
  heading?: number;
  mode?: 'roadmap'|'satellite';
  anchorMarker?: MapPinProps;
  markers?: MapPinProps[];
  origin?: {lat: number; lng: number};
  destination?: {lat: number; lng: number};
  travelMode?: 'driving'|'walking'|'bicycling'|'transit';
  routes?: Array<{origin: MapPinProps; destination: MapPinProps}>;
}

interface MarkerInput {
  position?: google.maps.LatLngLiteral;
  label?: string|null;
  zIndex?: number|null;
  collisionBehavior?: google.maps.CollisionBehavior;
}

/** A2UI GoogleMap interface. */
export const GoogleMapApi = {
  name: 'GoogleMap',
  schema:
      z.object({
         center: DynamicLatLngSchema.describe('The center point of the map.')
                     .optional(),
         zoom: DynamicNumberSchema.describe('The zoom level.').optional(),
         tilt: DynamicNumberSchema.describe('The tilt angle.').optional(),
         heading: DynamicNumberSchema.describe('The heading angle.').optional(),
         mode: z.enum(['roadmap', 'satellite'])
                   .default('roadmap')
                   .describe('The map mode.')
                   .optional(),
         anchorMarker:
             AnchorMarkerSchema.describe('The anchor marker location.')
                 .optional(),
         markers: z.array(MapPinSchema).describe('List of markers.').optional(),
         origin: DynamicLatLngSchema.describe('Origin for routes.').optional(),
         destination:
             DynamicLatLngSchema.describe('Destination for routes.').optional(),
         travelMode: z.enum(['driving', 'walking', 'bicycling', 'transit'])
                         .describe('Travel mode for routes.')
                         .optional(),
         routes: z.array(z.object({
                    origin: MapPinSchema,
                    destination: MapPinSchema,
                  }))
                     .describe('Array of routes.')
                     .optional(),
       }).strict(),
} satisfies ComponentApi;

declare global {
  interface Map3DElement {
    center: {lat: number, lng: number, altitude?: number};
    range: number;
    tilt: number;
    heading: number;
    maxTilt: number;
  }
}

interface ResolvedMarker {
  lat: number;
  lng: number;
  label: string;
  placePrimaryType?: string;
  collisionBehavior?: google.maps.CollisionBehavior;
}

/** A2UI Custom Component for GoogleMap */
@customElement('a2ui-googlemap')
export class GoogleMap extends A2uiLitElement<typeof GoogleMapApi> {
  static override shadowRootOptions: ShadowRootInit = {
    ...LitElement.shadowRootOptions,
    mode: 'closed',
  };

  // Force Lit renderer to respect shadowRootOptions.
  protected override createRenderRoot(): ShadowRoot {
    const renderRoot = this.attachShadow(
        (this.constructor as typeof LitElement).shadowRootOptions,
    );
    adoptStyles(
        renderRoot,
        (this.constructor as typeof LitElement).elementStyles,
    );
    return renderRoot;
  }

  /**
   * Maps JS API usage attribution IDs to send in addition to MAUI's own ID,
   * e.g. to identify the product embedding MAUI.
   */
  @property({
    attribute: 'additional-attribution-ids',
    converter: attributionIdsConverter,
  })
  additionalAttributionIds: readonly string[] = [];

  /** Attribution IDs provided by an ancestor `<maui-providers>`. */
  private readonly attributionIdsConsumer = new ContextConsumer(this, {
    context: attributionIdsContext,
    subscribe: true,
  });

  /** The comma-separated `internal-usage-attribution-ids` value. */
  private get attributionIds(): string {
    return resolveAttributionIds(
               this.attributionIdsConsumer.value,
               this.additionalAttributionIds,
               )
        .join(',');
  }

  get map3dElement(): HTMLElement&Map3DElement {
    return this.renderRoot.querySelector('gmp-map-3d') as HTMLElement &
        Map3DElement;
  }

  protected override createController() {
    return new A2uiController(this, GoogleMapApi);
  }

  private markers: HTMLElement[] = [];
  private prevCenter: {lat: number; lng: number}|null = null;
  private prevMarkers: unknown = null;
  private prevRoutes: unknown = null;
  private maps3dLoadPromise: Promise<google.maps.Maps3DLibrary|null>|null =
      null;
  private routesLoadPromise: Promise<google.maps.RoutesLibrary|null>|null =
      null;
  private routesLoaded = false;
  private readonly failedRouteKeys = new Set<string>();
  private markerUpdateSeq = 0;
  private colorScheme: 'LIGHT'|'DARK'|null = null;
  private themeObserver?: MutationObserver;
  private colorSchemeMediaQuery?: MediaQueryList;
  private readonly syncColorScheme = () => {
    if (!this.isConnected) return;
    const raw = getComputedStyle(this).colorScheme || '';
    const tokens =
        raw.toLowerCase().split(/\s+/).filter((t) => t && t !== 'only');
    let next: 'LIGHT'|'DARK'|null = null;
    if (tokens.length === 1 && tokens[0] === 'dark') {
      next = 'DARK';
    } else if (tokens.length === 1 && tokens[0] === 'light') {
      next = 'LIGHT';
    }
    if (this.colorScheme !== next) {
      this.colorScheme = next;
      this.requestUpdate();
    }
  };

  private ensureMaps3DLoaded(): Promise<google.maps.Maps3DLibrary|null> {
    if (!this.maps3dLoadPromise) {
      this.maps3dLoadPromise = loadMapsLibrary('maps3d').catch((err) => {
        console.error('Failed to load Google Maps 3D library:', err);
        return null;
      });
    }
    return this.maps3dLoadPromise;
  }

  private ensureRoutesLoaded(): Promise<google.maps.RoutesLibrary|null> {
    if (!this.routesLoadPromise) {
      this.routesLoadPromise = (async () => {
        await this.ensureMaps3DLoaded();
        try {
          const routesLib = await loadMapsLibrary('routes');
          this.routesLoaded = true;
          this.requestUpdate();
          return routesLib;
        } catch (err) {
          this.routesLoadPromise = null;
          console.error('Failed to load Google Maps Routes library:', err);
          return null;
        }
      })();
    }
    return this.routesLoadPromise;
  }

  override connectedCallback(): void {
    super.connectedCallback();

    // Initiate loading of the Maps 3D library.
    void this.ensureMaps3DLoaded();
    this.syncColorScheme();
    this.colorSchemeMediaQuery =
        window.matchMedia?.('(prefers-color-scheme: dark)');
    this.colorSchemeMediaQuery?.addEventListener(
        'change', this.syncColorScheme);
    this.themeObserver = new MutationObserver(this.syncColorScheme);
    const observeOpts: MutationObserverInit = {
      attributes: true,
      attributeFilter: ['class', 'style', 'data-theme'],
    };
    if (document.documentElement) {
      this.themeObserver.observe(document.documentElement, observeOpts);
    }
    if (document.body) {
      this.themeObserver.observe(document.body, observeOpts);
    }
  }

  override disconnectedCallback(): void {
    this.colorSchemeMediaQuery?.removeEventListener(
        'change', this.syncColorScheme);
    this.colorSchemeMediaQuery = undefined;
    this.themeObserver?.disconnect();
    this.themeObserver = undefined;
    super.disconnectedCallback();
  }

  static override styles = [
    sheet,
    PLACE_PIN_MARKER_STYLES,
    css`
      :host {
        display: block;
        width: 100%;
      }
      gmp-map-3d {
        height: 100%;
        display: block;
        width: 100%;
      }
      /*
       * Place pin markers theme themselves with light-dark(), which resolves
       * against the CSS color-scheme inherited from the map. Mirror an explicit
       * map-level color scheme onto that property; when the map is left at its
       * default (FOLLOW_SYSTEM), the markers inherit the host page's scheme.
       */
      gmp-map-3d[color-scheme="DARK" i] {
        color-scheme: dark;
      }
      gmp-map-3d[color-scheme="LIGHT" i] {
        color-scheme: light;
      }
    `,
  ];

  getCenter() {
    const props = this.controller.props;
    if (!props || !props.center) return {lat: 0, lng: 0};

    const center = props.center;

    const lat = center.lat ?? (center as any).latitude ?? 0;
    const lng = center?.lng ?? (center as any).longitude ?? 0;
    return {lat: lat as number, lng: lng as number};
  }

  private resolveMarkers(): ResolvedMarker[] {
    const props = this.controller.props;
    if (!props || !props.markers) return [];

    const markers = props.markers;

    function filterMarkerFn(marker: any): boolean {
      return !!marker.lat || !!marker.lng || !!marker.label;
    }

    if (Array.isArray(markers)) {
      return markers
          .map(
              (marker: any) => ({
                lat: marker.lat ?? 0 as number,
                lng: marker.lng ?? 0 as number,
                label: (marker.label ?? '') as string,
                placePrimaryType: marker.placePrimaryType as string | undefined,
                collisionBehavior: marker.collisionBehavior as
                        google.maps.CollisionBehavior |
                    undefined,
              }))
          .filter(filterMarkerFn)
          .sort((a, b) => b.lat - a.lat);
    }

    return [];
  }

  private isActiveRouteKey(routeKey: string): boolean {
    const props = this.controller.props;
    const routes = props?.routes;
    if (!props || !routes) return false;
    return routes.some(
        (route: RouteLike) =>
            getRouteKey(route, props.travelMode) === routeKey);
  }

  private handleRouteError(routeKey: string, event: Event): void {
    const target = event.currentTarget;
    if (!(target instanceof Element) || !target.isConnected ||
        !this.isActiveRouteKey(routeKey)) {
      return;
    }
    if (this.failedRouteKeys.has(routeKey)) return;
    this.failedRouteKeys.add(routeKey);
    void this.updateMarkers();
  }

  private handleRouteLoad(routeKey: string, event: Event): void {
    const target = event.currentTarget;
    if (!(target instanceof Element) || !target.isConnected) return;
    if (!this.failedRouteKeys.delete(routeKey)) return;
    void this.updateMarkers();
  }

  override updated(changedProperties: PropertyValues): void {
    super.updated(changedProperties);
    const props = this.controller.props;
    if (!props) return;

    const markers = props.markers;
    const routes = props.routes;

    if (routes && routes.length > 0) {
      // Start loading the routes library if routes are provided. The route
      // component will perform the actual wait.
      void this.ensureRoutesLoaded();
    }

    let failedRoutesPruned = false;
    if (this.failedRouteKeys.size > 0) {
      const activeRouteKeys = new Set(
          (routes ??
           []).map((route: RouteLike) => getRouteKey(route, props.travelMode)),
      );
      for (const key of this.failedRouteKeys) {
        if (!activeRouteKeys.has(key)) {
          this.failedRouteKeys.delete(key);
          failedRoutesPruned = true;
        }
      }
    }

    if (markers !== this.prevMarkers || routes !== this.prevRoutes ||
        failedRoutesPruned) {
      this.prevMarkers = markers;
      this.prevRoutes = routes;
      void this.updateMarkers();
    }
  }

  private async updateMarkers() {
    const seq = ++this.markerUpdateSeq;
    await this.ensureMaps3DLoaded();
    if (seq !== this.markerUpdateSeq) return;

    const props = this.controller.props;
    if (!props || !this.map3dElement) return;

    const markers = this.resolveMarkers();
    const anchorMarker = props.anchorMarker;
    const routes = props.routes || [];

    const failedRoutes = routes.filter(
        (route: RouteLike) =>
            this.failedRouteKeys.has(getRouteKey(route, props.travelMode)));
    if (failedRoutes.length > 0) {
      const seen = new Set(
          markers.map(
              (m) => `${m.lat.toFixed(6)},${m.lng.toFixed(6)},${m.label}`),
      );
      for (const route of failedRoutes) {
        for (const pin of [route.origin, route.destination]) {
          if (!isFiniteCoordinate(pin)) continue;
          const label = pin.label ?? '';
          const key = `${pin.lat.toFixed(6)},${pin.lng.toFixed(6)},${label}`;
          if (seen.has(key)) continue;
          seen.add(key);
          markers.push({
            lat: pin.lat,
            lng: pin.lng,
            label,
            placePrimaryType: pin.placePrimaryType,
          });
        }
      }
      markers.sort((a, b) => b.lat - a.lat);
    }

    const elements = markers.map(
        ({lat, lng, label, placePrimaryType}) => new PlacePinMarker({
                                                   position: {lat, lng},
                                                   label,
                                                   placePrimaryType,
                                                 }).getElement());

    if (anchorMarker && !routes.length) {
      const {lat, lng} = anchorMarker as MapPinProps;
      const anchor = new AnchorMarker({
                       position: {lat, lng},
                       label: anchorMarker.label as string,
                     }).getElement();
      // <gmp-marker>s stack in DOM order, so place the anchor among the
      // north-to-south sorted pins.
      const index = markers.findIndex((pin) => pin.lat <= lat);
      elements.splice(index === -1 ? elements.length : index, 0, anchor);
    }

    this.markers.forEach((marker) => marker.remove());
    this.markers = elements;
    for (const element of elements) {
      this.map3dElement.appendChild(element);
    }
  }

  override render() {
    const props = this.controller.props;
    if (!props) return nothing;

    const center = this.getCenter();
    const lat = center.lat ?? (center as any).latitude;
    const lng = center.lng ?? (center as any).longitude;

    let zoom = props.zoom ?? 8;
    if (zoom > 16) {
      zoom = 16;
    }
    const heading = props.heading ?? 0;
    const mode = (props.mode ?? 'roadmap').toUpperCase() as
        google.maps.maps3d.MapModeString;

    let tilt = props.tilt ?? 0;
    if (mode !== 'SATELLITE') {
      tilt = 0;
    }

    const routes = props.routes || [];

    const style = {
      'width': '100%',
      'aspect-ratio': '8 / 5',
      'margin-bottom': '16px',
      'border-radius': '16px',
      'overflow': 'hidden',
      'border':
          '1px solid var(--gmp-mat-color-outline-decorative, light-dark(#ccc, #333))',
    };

    // gmp-map-3d accepts a "lat,lng,alt" string attribute via a custom
    // converter stripped from its .d.ts declarations.
    // tslint:disable-next-line:no-any
    const centerAttr = `${lat},${lng},0` as any;

    return html`
      <section aria-label="${UIStrings.MAP_VIEW}" style=${styleMap(style)}>
        ${routes.length > 0 && !this.routesLoaded ? nothing : html`<gmp-map-3d
          center=${centerAttr}
          tilt="${tilt}"
          mode="${mode}"
          max-tilt=${mode === 'ROADMAP' ? '0' : nothing}
          heading="${heading}"
          color-scheme=${this.colorScheme ?? nothing}
          map-id="2d6e1a27a57efe3c9479f6fc"
          internal-usage-attribution-ids="${this.attributionIds}"
        >${routes.map((route: RouteLike) => {
      const origin = formatRouteEndpoint(route.origin);
      const destination = formatRouteEndpoint(route.destination);
      const routeKey = getRouteKey(route, props.travelMode);
      return html`
          <gmp-route-3d
            origin=${origin || nothing}
            destination=${destination || nothing}
            travel-mode="${props.travelMode || nothing}"
            autofits-camera
            internal-usage-attribution-ids="${this.attributionIds}"
            @gmp-load=${(event: Event) => {
        this.handleRouteLoad(routeKey, event);
      }}
            @gmp-error=${(event: Event) => {
        this.handleRouteError(routeKey, event);
      }}
          ></gmp-route-3d>`;
    })}
        </gmp-map-3d>`}
      </section>
    `;
  }
}

/** A2UI Definition for GoogleMap component */
export const A2uiGoogleMap = {
  ...GoogleMapApi,
  tagName: 'a2ui-googlemap',
};
