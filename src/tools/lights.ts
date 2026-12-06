/**
 * Light control tools for Evon Smart Home MCP Server
 */

import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { apiRequest, callMethod, isHttpRejection } from "../api-client.js";
import { DEVICE_CLASSES } from "../constants.js";
import { getInstances, filterLightDevices, controlAllDevices, fetchLightsWithState, requireDevice } from "../helpers.js";
import type { LightState } from "../types.js";

export function registerLightTools(server: McpServer): void {
  server.tool(
    "list_lights",
    "List all lights with their current state",
    {},
    async () => {
      const lightsWithState = await fetchLightsWithState();
      return {
        content: [{ type: "text", text: JSON.stringify(lightsWithState, null, 2) }],
      };
    }
  );

  server.tool(
    "light_control",
    "Control a light (turn on, off, toggle, or set brightness)",
    {
      light_id: z.string().describe("The light instance ID"),
      action: z.enum(["on", "off", "toggle", "brightness"]).describe("Action to perform"),
      brightness: z.number().int().min(0).max(100).optional().describe("Brightness level (0-100)"),
    },
    async ({ light_id, action, brightness }) => {
      const id = (await requireDevice(light_id, ["light"])).ID;
      let method: string;
      let params: unknown[] = [];

      switch (action) {
        case "on":
          method = "SwitchOn";
          break;
        case "off":
          method = "SwitchOff";
          break;
        case "toggle": {
          const state = await apiRequest<LightState>(`/instances/${id}`);
          method = state.data.IsOn ? "SwitchOff" : "SwitchOn";
          break;
        }
        case "brightness":
          if (brightness == null) throw new Error("brightness parameter is required for brightness action");
          method = "BrightnessSetScaled";
          params = [brightness];
          break;
        default:
          throw new Error(`Unknown light action: ${action as string}`);
      }

      await callMethod(id, method, params);
      return {
        content: [{ type: "text", text: `Light ${light_id}: ${action}${brightness !== undefined ? ` (${brightness}%)` : ""}` }],
      };
    }
  );

  server.tool(
    "light_control_all",
    "Control all lights at once",
    {
      action: z.enum(["on", "off"]).describe("Turn all lights on or off"),
    },
    async ({ action }) => {
      // One controller group command — what the Evon web app's "all lights off/on"
      // buttons send — instead of one request per light (the controller executes a
      // session's requests serially, so a burst of per-light calls is slow).
      const groupMethod = action === "off" ? "SwitchAllOff" : "SwitchAllOn";
      try {
        await callMethod(DEVICE_CLASSES.LIGHT_ALL, groupMethod);
        return {
          content: [{ type: "text", text: `Turned ${action} all lights (${DEVICE_CLASSES.LIGHT_ALL}.${groupMethod})` }],
        };
      } catch (error: unknown) {
        // Fall back to one call per light only when the controller answered with an
        // HTTP error (e.g. 404: no group object), i.e. it provably did not run the
        // group command. After a timeout or connection error the command may already
        // be executing (the controller works serially, AGENTS.md Note #6); re-sending
        // every light would only pile onto the queue.
        if (!isHttpRejection(error)) {
          throw error;
        }
        const errorMsg = error instanceof Error ? error.message : String(error);
        const instances = await getInstances();
        const lights = filterLightDevices(instances);
        const method = action === "off" ? "SwitchOff" : "SwitchOn";
        const results = await controlAllDevices(lights, method);

        return {
          content: [
            {
              type: "text",
              text: `Group command failed (${errorMsg}); turned ${action} ${lights.length} lights individually:\n${results.join("\n")}`,
            },
          ],
        };
      }
    }
  );
}
