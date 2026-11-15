/**
 * Summary resource for Evon Smart Home MCP Server
 */

import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { RESOURCE_URIS } from "../constants.js";
import {
  fetchLightsWithState,
  fetchBlindsWithState,
  fetchClimateWithState,
  fetchHomeStatesWithInfo,
  fetchRadiatorsWithState,
} from "../helpers.js";

export function registerSummaryResources(server: McpServer): void {
  server.resource(
    RESOURCE_URIS.SUMMARY,
    "Summary of all Evon devices and their current state",
    async () => {
      // Same helpers as the per-type resources (sanitised IDs, one instance list).
      // A device whose read failed carries `error` and counts as unknown.
      const [lights, blinds, climates, homeStates, radiators] = await Promise.all([
        fetchLightsWithState(),
        fetchBlindsWithState(),
        fetchClimateWithState(),
        fetchHomeStatesWithInfo(),
        fetchRadiatorsWithState(),
      ]);

      const lightsOn = lights.filter((l) => !l.error && l.isOn).length;
      // Evon position: 0 = fully open, 100 = fully closed
      const blindsOpen = blinds.filter((b) => !b.error && b.position < 50).length;
      const temperatures = climates
        .filter((c) => !c.error && c.actualTemperature != null)
        .map((c) => c.actualTemperature as number);
      const totalTemp = temperatures.reduce((sum, t) => sum + t, 0);
      const tempCount = temperatures.length;
      const currentHomeState = homeStates.find((s) => !s.error && s.active)?.name ?? "unknown";
      const radiatorsOn = radiators.filter((r) => !r.error && r.isOn).length;

      const summary = {
        homeState: currentHomeState,
        lights: { total: lights.length, on: lightsOn },
        blinds: { total: blinds.length, open: blindsOpen },
        climate: {
          total: climates.length,
          averageTemperature: tempCount > 0 ? Math.round((totalTemp / tempCount) * 10) / 10 : null,
        },
        bathroomRadiators: { total: radiators.length, on: radiatorsOn },
      };

      return {
        contents: [{
          uri: RESOURCE_URIS.SUMMARY,
          mimeType: "application/json",
          text: JSON.stringify(summary, null, 2),
        }],
      };
    }
  );
}
