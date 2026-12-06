/**
 * Bathroom radiator control tools for Evon Smart Home MCP Server
 */

import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { apiRequest, callMethod } from "../api-client.js";
import { fetchRadiatorsWithState, requireDevice } from "../helpers.js";
import type { BathroomRadiatorState } from "../types.js";

export function registerRadiatorTools(server: McpServer): void {
  server.tool(
    "list_bathroom_radiators",
    "List all bathroom radiators (electric heaters) with their current state",
    {},
    async () => {
      const radiatorsWithState = await fetchRadiatorsWithState();
      return {
        content: [{ type: "text", text: JSON.stringify(radiatorsWithState, null, 2) }],
      };
    }
  );

  server.tool(
    "bathroom_radiator_control",
    "Control a bathroom radiator (electric heater): on, off or toggle. When turned on, it runs for the configured duration (default 30 min).",
    {
      radiator_id: z.string().describe("The radiator instance ID (e.g., 'BathroomRadiator9506')"),
      action: z.enum(["on", "off", "toggle"]).describe("Action to perform"),
    },
    async ({ radiator_id, action }) => {
      const id = (await requireDevice(radiator_id, ["radiator"])).ID;
      const details = await apiRequest<BathroomRadiatorState>(`/instances/${id}`);
      const isCurrentlyOn = details.data.Output ?? false;
      const duration = details.data.EnableForMins ?? 30;

      let actionDesc: string;
      if (action === "on") {
        // SwitchOneTime is an explicit, idempotent "on" (restarts the timer when the
        // radiator already runs), as in the HA integration (api.py
        // turn_on_bathroom_radiator). Switch would toggle and could turn it off.
        await callMethod(id, "SwitchOneTime");
        actionDesc = `turned on for ${duration} minutes`;
      } else if (action === "off") {
        // There is no working explicit "off" (SwitchOff is acknowledged but ignored),
        // so toggle with Switch, and only when the radiator is on. The read-then-toggle
        // has a small race window; the HA integration accepts the same (switch.py).
        if (isCurrentlyOn) {
          await callMethod(id, "Switch");
          actionDesc = "turned off";
        } else {
          actionDesc = "already off";
        }
      } else {
        await callMethod(id, "Switch");
        actionDesc = isCurrentlyOn ? "turned off" : `turned on for ${duration} minutes`;
      }

      return {
        content: [{ type: "text", text: `Bathroom radiator ${id}: ${actionDesc}` }],
      };
    }
  );
}
