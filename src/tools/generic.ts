/**
 * Generic tools for Evon Smart Home MCP Server
 */

import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { apiRequest, callMethod } from "../api-client.js";
import { deviceKindOf, getInstances, requireDevice, sanitizeId, type DeviceKind } from "../helpers.js";

/**
 * Methods the call_method tool may send, per device kind: the documented, working
 * canonical (WS-native) names from AGENTS.md / docs/WEBSOCKET_API.md. callMethod()
 * goes over HTTP and translates SwitchOn, SwitchOff, BrightnessSetScaled and
 * SetPosition to their Amzn* names. Deliberately absent:
 * - SetValue (raw property write) and SwitchOnFor (the intercom door opener);
 * - Switch on lights (AGENTS.md TRAP #2: may toggle instead of setting the state);
 *   on radiators it is the only working "off" and therefore allowed;
 * - MoveToPosition (WebSocket only; over HTTP use SetPosition / SetAngle).
 * Together with requireDevice() this keeps the model away from door openers,
 * alarm and logic objects.
 */
export const ALLOWED_METHODS_BY_KIND: Readonly<Record<DeviceKind, readonly string[]>> = {
  light: ["SwitchOn", "SwitchOff", "BrightnessSetScaled"],
  blind: ["Open", "Close", "Stop", "SetPosition", "SetAngle"],
  climate: ["WriteDayMode", "WriteNightMode", "WriteFreezeMode", "WriteCurrentSetTemperature"],
  radiator: ["SwitchOneTime", "Switch"],
};

const ALL_ALLOWED_METHODS = new Set(Object.values(ALLOWED_METHODS_BY_KIND).flat());

export function registerGenericTools(server: McpServer): void {
  server.tool(
    "list_apps",
    "List all available apps in the Evon Smart Home system",
    {},
    async () => {
      const result = await apiRequest<Array<{ fullName: string; displayName?: string; autoStart: boolean }>>("/apps");
      return {
        content: [{ type: "text", text: JSON.stringify(result.data, null, 2) }],
      };
    }
  );

  server.tool(
    "list_instances",
    "List all instances (devices, sensors, logic blocks) in the system",
    {
      filter: z
        .string()
        .optional()
        .describe("Filter instances by class name or device name"),
    },
    async ({ filter }) => {
      let instances = await getInstances();

      if (filter) {
        const lowerFilter = filter.toLowerCase();
        instances = instances.filter(
          (i) =>
            i.ClassName.toLowerCase().includes(lowerFilter) ||
            i.Name.toLowerCase().includes(lowerFilter)
        );
      }

      return {
        content: [{ type: "text", text: JSON.stringify(instances, null, 2) }],
      };
    }
  );

  server.tool(
    "get_instance",
    "Get detailed information about a specific instance",
    {
      instance_id: z.string().describe("The instance ID (e.g., 'SC1_M01.Light1')"),
    },
    async ({ instance_id }) => {
      const result = await apiRequest<Record<string, unknown>>(`/instances/${sanitizeId(instance_id)}`);
      return {
        content: [{ type: "text", text: JSON.stringify(result.data, null, 2) }],
      };
    }
  );

  server.tool(
    "get_property",
    "Get a specific property value of an instance",
    {
      instance_id: z.string().describe("The instance ID"),
      property: z.string().describe("The property name (e.g., 'IsOn', 'ScaledBrightness', 'Position')"),
    },
    async ({ instance_id, property }) => {
      const result = await apiRequest<unknown>(`/instances/${sanitizeId(instance_id)}/${sanitizeId(property)}`);
      return {
        content: [{ type: "text", text: JSON.stringify(result.data, null, 2) }],
      };
    }
  );

  server.tool(
    "call_method",
    "Call a documented method on a light (SwitchOn, SwitchOff, BrightnessSetScaled), blind (Open, Close, Stop, SetPosition, SetAngle), climate (WriteDayMode, WriteNightMode, WriteFreezeMode, WriteCurrentSetTemperature) or bathroom-radiator (SwitchOneTime, Switch) instance. Use specific tools (light_control, blind_control, climate_control) for common operations.",
    {
      instance_id: z.string().describe("The instance ID"),
      method: z.string().describe("The method name"),
      params: z.array(z.union([z.number(), z.string(), z.boolean()])).max(4).optional().describe("Parameters as an array of numbers, strings or booleans (at most 4)"),
    },
    async ({ instance_id, method, params }) => {
      if (!ALL_ALLOWED_METHODS.has(method)) {
        throw new Error(`Method "${method}" is not allowed. Allowed methods: ${[...ALL_ALLOWED_METHODS].sort().join(", ")}`);
      }
      const device = await requireDevice(instance_id, ["light", "blind", "climate", "radiator"]);
      const kind = deviceKindOf(device.ClassName) as DeviceKind;
      const allowed = ALLOWED_METHODS_BY_KIND[kind];
      if (!allowed.includes(method)) {
        throw new Error(`Method "${method}" is not allowed on a ${kind}. Allowed methods: ${allowed.join(", ")}`);
      }
      const result = await callMethod(device.ID, method, params);
      return {
        content: [{ type: "text", text: `Method ${method} called on ${instance_id}: ${result.statusText}` }],
      };
    }
  );
}
