/**
 * WebSocket client for Evon Smart Home
 *
 * Logs go through console.warn (stderr) on purpose: the MCP stdio transport
 * carries JSON-RPC on stdout, so console.log would corrupt the protocol stream.
 *
 * Provides real-time communication with the Evon system via WebSocket.
 * Can be used alongside or instead of the HTTP API for:
 * - Real-time property value subscriptions
 * - Faster device control
 * - Batch property queries
 *
 * Discovered Device Types:
 * - Lights: SmartCOM.Light.DynamicRGBWLight, SmartCOM.Light.LightDim, Base.bLight
 * - Blinds: SmartCOM.Blind.Blind, Base.ehBlind, Base.bBlind
 * - Blind Groups: SmartCOM.Blind.BlindGroup
 * - Climate: SmartCOM.Clima.ClimateControl
 * - Home States: System.HomeState
 * - Bathroom Radiators: Heating.BathroomRadiator
 * - Switches/Inputs: Base.bSwitchUniversal, Base.bSwitch
 */

import { WebSocket } from "ws";
import { EVON_USERNAME, EVON_PASSWORD, requireEvonHost } from "./config.js";
import {
  API_TIMEOUT_MS,
  WS_DEVICE_CLASSES,
  WS_HEARTBEAT_INTERVAL_MS,
  WS_HEARTBEAT_RECONNECT_DELAY_MS,
  WS_PONG_TIMEOUT_MS,
} from "./constants.js";
import { performLogin } from "./auth.js";

// Re-export for convenience
export { WS_DEVICE_CLASSES };

// Property lists for each device type
export const WS_DEVICE_PROPERTIES = {
  LIGHT: [
    "ID", "Name", "Group", "Error", "IsOn", "Brightness", "ScaledBrightness",
    "DirectOn", "ColorTemp", "MinColorTemperature", "MaxColorTemperature",
    "IsWarmWhite", "Lock", "LightGroups", "Address", "Channel", "Line",
    "IsPowerSavingOn", "UseSwitchOnForTime", "LastingTimeSwitchOnFor", "PowerSavingLasting"
  ],
  BLIND: [
    "ID", "Name", "Group", "Error", "Position", "Angle", "Lock",
    "Address", "Channel", "OpenTime", "CloseTime", "TiltTime"
  ],
  CLIMATE: [
    "ID", "Name", "Group", "Error", "SetTemperature", "ActualTemperature",
    "Mode", "Humidity", "HeatingActive", "CoolingActive"
  ],
  HOME_STATE: ["ID", "Name", "Active", "Description"],
  BATHROOM_RADIATOR: [
    "ID", "Name", "Group", "Error", "Output", "NextSwitchPoint",
    "EnableForMins", "PermanentlyOn", "PermanentlyOff", "Deactivated"
  ],
  SWITCH: ["ID", "Name", "Group", "Error", "State", "Value"],
} as const;

// ============================================================================
// Types
// ============================================================================

export interface WsMessage {
  methodName: "CallWithReturn" | "Call";
  request: {
    args: unknown[];
    methodName: string;
    sequenceId: number;
    instanceId?: string;
  };
}

export interface WsResponse {
  type: "Connected" | "Event" | "Callback";
  payload: unknown;
  userData?: WsUserData;
}

export interface WsUserData {
  ID: string;
  Name: string;
  ClassName: string;
  Authorization: Array<{ Selector: string; CanView: boolean }>;
}

export interface PropertyValue {
  key: string;
  value: {
    Hidden: boolean;
    Name: string;
    Type: number;
    Value: unknown;
    IsStatic: boolean;
    SetReason: string;
    SetTime: string;
  };
}

export interface ValuesChangedTable {
  [key: string]: PropertyValue;
}

export interface DeviceInstance {
  ID: string;
  Name: string;
  ClassName?: string;
  Containername?: string;
  FullPath?: string;
  Group?: string;
}

export interface PropertySubscription {
  Instanceid: string;
  Properties: string[];
}

export type ValuesChangedCallback = (
  instanceId: string,
  properties: Record<string, unknown>
) => void;

// ============================================================================
// WebSocket Client Class
// ============================================================================

export class EvonWsClient {
  private ws: WebSocket | null = null;
  private token: string | null = null;
  private sequenceId = 1;
  private pendingRequests = new Map<
    number,
    { resolve: (value: unknown) => void; reject: (error: Error) => void; timeout: NodeJS.Timeout }
  >();
  private subscriptions = new Map<string, ValuesChangedCallback>();
  private connected = false;
  private userData: WsUserData | null = null;
  private disconnectRequested = false;
  private heartbeatTimer: NodeJS.Timeout | null = null;
  private pongTimer: NodeJS.Timeout | null = null;

  private host: string;
  private wsHost: string;

  constructor(host?: string) {
    this.host = host ?? requireEvonHost();
    this.wsHost = this.host.replace("http://", "ws://").replace("https://", "wss://");
  }

  // --------------------------------------------------------------------------
  // Connection Management
  // --------------------------------------------------------------------------

  /**
   * Connect to the Evon WebSocket server.
   * Automatically logs in via HTTP first to get a token.
   */
  private connectPromise: Promise<void> | null = null;

  async connect(): Promise<void> {
    this.disconnectRequested = false;
    if (this.connected && this.ws?.readyState === WebSocket.OPEN) {
      return;
    }

    // Deduplicate concurrent connect calls
    if (this.connectPromise) {
      return this.connectPromise;
    }

    this.connectPromise = this.performConnect();
    try {
      await this.connectPromise;
    } finally {
      this.connectPromise = null;
    }
  }

  private async performConnect(): Promise<void> {
    // Get token via HTTP login
    this.token = await this.login();

    // Reset connection-specific state
    this.resetConnectionState();

    // If disconnect was requested during login, abort early
    if (this.disconnectRequested) {
      throw new Error("Connection aborted by disconnect()");
    }

    // Detach and drop a previous socket: its late events (a closing handshake can take
    // up to 30 s) must not touch the new socket's state, and its pending requests can
    // never be answered on the new one (sequence ids restart at 1).
    this.detachSocket(new Error("WebSocket replaced by a new connection"));

    return new Promise((resolve, reject) => {
      const ws = new WebSocket(this.wsHost, "echo-protocol", {
        headers: {
          Origin: this.host,
          Cookie: `token=${this.token}; x-elocs-isrelay=false; x-elocs-token_in_cookie_only=0`,
        },
      });
      this.ws = ws;
      let settled = false;
      const fail = (error: Error) => {
        if (settled) return;
        settled = true;
        clearTimeout(timeout);
        reject(error);
      };

      const timeout = setTimeout(() => {
        fail(new Error("WebSocket connection timeout"));
        ws.close();
      }, API_TIMEOUT_MS);

      ws.on("message", (data) => {
        if (this.ws !== ws) return; // replaced socket

        // Abort if disconnect was called during connection setup
        if (this.disconnectRequested) {
          ws.close();
          fail(new Error("Connection aborted by disconnect()"));
          return;
        }

        const type = this.handleMessage(data.toString());

        // Resolve on the Connected handshake frame only
        if (!settled && type === "Connected") {
          settled = true;
          this.connected = true;
          clearTimeout(timeout);

          // Replace connection-phase error handler with runtime handler
          ws.removeAllListeners("error");
          ws.on("error", (error) => {
            if (this.ws !== ws) return;
            console.warn("WebSocket error:", error.message);
            this.connected = false;
            this.rejectAllPending(error);
          });

          resolve();
          this.startHeartbeat();

          // Restore server-side subscriptions after reconnect
          this.resubscribeAll().catch((err) => {
            console.warn("Resubscription after connect failed:", err);
          });
        }
      });

      ws.on("error", (error) => {
        fail(error);
      });

      ws.on("close", () => {
        fail(new Error("WebSocket closed before the Connected frame"));
        if (this.ws !== ws) return; // replaced socket
        this.stopHeartbeat();
        this.connected = false;
        this.rejectAllPending(new Error("WebSocket closed"));
      });
    });
  }

  /**
   * Stop listening to the current socket, terminate it and reject its pending requests.
   */
  private detachSocket(reason: Error): void {
    const old = this.ws;
    if (!old) return;
    this.ws = null;
    this.stopHeartbeat();
    this.connected = false;
    old.removeAllListeners();
    old.on("error", () => {}); // a late error must not become an uncaught exception
    old.terminate();
    this.rejectAllPending(reason);
  }

  /**
   * Close the WebSocket connection.
   */
  disconnect(): void {
    this.disconnectRequested = true;
    this.stopHeartbeat();
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
    this.connected = false;
    this.token = null;
    // The socket's close handler ignores a socket that is no longer this.ws, so
    // reject its pending requests here.
    this.rejectAllPending(new Error("WebSocket closed by disconnect()"));
  }

  // --------------------------------------------------------------------------
  // Liveness (issue #12)
  //
  // A half-open socket (network blip, controller reboot behind NAT) never emits
  // "close" by itself. Ping on an interval; if the pong does not arrive within
  // the grace period, terminate the socket so pending calls fail fast, and try
  // one reconnect. Later calls reconnect lazily via call() as before.
  // --------------------------------------------------------------------------

  private startHeartbeat(): void {
    this.stopHeartbeat();
    const ws = this.ws;
    if (!ws) {
      return;
    }
    ws.on("pong", () => this.clearPongTimer());
    this.heartbeatTimer = setInterval(() => {
      if (this.ws !== ws || ws.readyState !== WebSocket.OPEN) {
        this.stopHeartbeat();
        return;
      }
      ws.ping();
      this.clearPongTimer();
      this.pongTimer = setTimeout(() => this.onHeartbeatTimeout(ws), WS_PONG_TIMEOUT_MS);
      this.pongTimer.unref?.();
    }, WS_HEARTBEAT_INTERVAL_MS);
    this.heartbeatTimer.unref?.();
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
    this.clearPongTimer();
  }

  private clearPongTimer(): void {
    if (this.pongTimer) {
      clearTimeout(this.pongTimer);
      this.pongTimer = null;
    }
  }

  private onHeartbeatTimeout(ws: WebSocket): void {
    console.warn(`WebSocket heartbeat: no pong within ${WS_PONG_TIMEOUT_MS}ms, terminating connection`);
    this.stopHeartbeat();
    this.connected = false;
    ws.terminate();
    this.rejectAllPending(new Error("WebSocket heartbeat timeout"));
    if (this.disconnectRequested) {
      return;
    }
    const reconnectTimer = setTimeout(() => {
      if (this.disconnectRequested) {
        return;
      }
      this.connect().catch((error) => {
        console.warn("Reconnect after heartbeat timeout failed:", error);
      });
    }, WS_HEARTBEAT_RECONNECT_DELAY_MS);
    reconnectTimer.unref?.();
  }

  /**
   * Re-register all local subscriptions with the server.
   * Called after a successful reconnect to restore server-side state.
   */
  private async resubscribeAll(): Promise<void> {
    if (this.subscriptions.size === 0) {
      return;
    }

    const subs: PropertySubscription[] = Array.from(
      this.subscriptions.keys()
    ).map((instanceId) => ({
      Instanceid: instanceId,
      Properties: [],
    }));

    try {
      await this.call("RegisterValuesChanged", [true, subs, true, true]);
    } catch (error) {
      console.warn("Failed to resubscribe after reconnect:", error);
    }
  }

  /**
   * Check if connected.
   */
  isConnected(): boolean {
    return this.connected && this.ws?.readyState === WebSocket.OPEN;
  }

  /**
   * Get user data from connection.
   */
  getUserData(): WsUserData | null {
    return this.userData;
  }

  // --------------------------------------------------------------------------
  // Core Methods
  // --------------------------------------------------------------------------

  /**
   * Get all instances of a device class.
   */
  async getInstances(className: string): Promise<DeviceInstance[]> {
    const result = await this.call<DeviceInstance[]>("GetInstances", [className]);
    return result || [];
  }

  /**
   * Subscribe to property changes. Initial values arrive through the callback
   * (ValuesChanged); the returned object is always empty.
   */
  async registerValuesChanged(
    subscriptions: PropertySubscription[],
    callback?: ValuesChangedCallback
  ): Promise<Record<string, Record<string, unknown>>> {
    // Register callbacks
    if (callback) {
      for (const sub of subscriptions) {
        this.subscriptions.set(sub.Instanceid, callback);
      }
    }

    // Make the call - initial values come via ValuesChanged event
    await this.call("RegisterValuesChanged", [true, subscriptions, true, true]);

    // Return empty - values come via event
    return {};
  }

  /**
   * Unsubscribe from property changes.
   */
  async unregisterValuesChanged(instanceIds: string[]): Promise<void> {
    const subscriptions = instanceIds.map((id) => ({ Instanceid: id, Properties: [] }));
    await this.call("RegisterValuesChanged", [false, subscriptions, false, false]);

    for (const id of instanceIds) {
      this.subscriptions.delete(id);
    }
  }

  /**
   * Set a property value on a device.
   */
  async setValue(instanceId: string, property: string, value: unknown): Promise<void> {
    await this.call("SetValue", [`${instanceId}.${property}`, value]);
  }

  /**
   * Call a method on a device instance via WebSocket CallMethod.
   * Use fireAndForget for methods that don't send a MethodReturn response (e.g. climate).
   */
  async callMethod(
    instanceId: string,
    method: string,
    params: unknown[] = [],
    fireAndForget = false
  ): Promise<void> {
    if (fireAndForget) {
      await this.sendFireAndForget("CallMethod", [`${instanceId}.${method}`, params]);
    } else {
      await this.call("CallMethod", [`${instanceId}.${method}`, params]);
    }
  }

  /**
   * Get property values for multiple devices in a single call.
   * Returns values via the ValuesChanged event mechanism.
   */
  async getPropertyValues(
    subscriptions: PropertySubscription[]
  ): Promise<Record<string, Record<string, unknown>>> {
    return new Promise((resolve, reject) => {
      const results: Record<string, Record<string, unknown>> = {};
      const expectedIds = new Set(subscriptions.map((s) => s.Instanceid));

      // Save original callbacks so we can restore them on cleanup
      const originalCallbacks = new Map<string, ValuesChangedCallback | undefined>();
      for (const sub of subscriptions) {
        originalCallbacks.set(sub.Instanceid, this.subscriptions.get(sub.Instanceid));
      }

      const cleanup = () => {
        // Restore original callbacks or remove temp ones
        for (const [id, original] of originalCallbacks) {
          if (original) {
            this.subscriptions.set(id, original);
          } else {
            this.subscriptions.delete(id);
          }
        }
        // Unsubscribe server-side for IDs that had no prior subscription
        const idsToUnsub = [...originalCallbacks.entries()]
          .filter(([, original]) => !original)
          .map(([id]) => id);
        if (idsToUnsub.length > 0) {
          this.unregisterValuesChanged(idsToUnsub).catch(() => {});
        }
      };

      const timeout = setTimeout(() => {
        cleanup();
        const missingIds = [...expectedIds].filter((id) => !(id in results));
        console.warn(
          `getPropertyValues timeout: partial result returned. Missing instance IDs: ${missingIds.join(", ")}`
        );
        resolve(results);
      }, API_TIMEOUT_MS);

      // Temporary callback to capture values
      const tempCallback: ValuesChangedCallback = (instanceId, properties) => {
        results[instanceId] = { ...results[instanceId], ...properties };

        // Check if we have all expected instances
        if ([...expectedIds].every((id) => id in results)) {
          clearTimeout(timeout);
          cleanup();
          resolve(results);
        }
      };

      // Register temp callbacks (chain with existing if any)
      for (const sub of subscriptions) {
        const existing = originalCallbacks.get(sub.Instanceid);
        this.subscriptions.set(sub.Instanceid, (id, props) => {
          tempCallback(id, props);
          if (existing) existing(id, props);
        });
      }

      // Make the call
      this.call("RegisterValuesChanged", [true, subscriptions, true, true]).catch((err) => {
        clearTimeout(timeout);
        cleanup();
        reject(err);
      });
    });
  }

  // --------------------------------------------------------------------------
  // Device-Specific Helpers
  // --------------------------------------------------------------------------

  /**
   * Turn a light on or off.
   */
  async setLightOn(instanceId: string, on: boolean): Promise<void> {
    // SwitchOn/SwitchOff are the CallMethods the controller acts on; SetValue IsOn
    // is acknowledged but does not drive the hardware (docs/WEBSOCKET_API.md).
    await this.callMethod(instanceId, on ? "SwitchOn" : "SwitchOff", []);
  }

  /**
   * Set light brightness (0-100). Second argument is the transition time (0 = instant).
   */
  async setLightBrightness(instanceId: string, brightness: number): Promise<void> {
    await this.callMethod(instanceId, "BrightnessSetScaled", [Math.max(0, Math.min(100, brightness)), 0]);
  }

  /**
   * Move blind to position and angle via CallMethod MoveToPosition.
   * This is the only reliable WS method for blind control.
   * SetValue on Position does NOT move the hardware.
   */
  async moveBlindToPosition(instanceId: string, angle: number, position: number): Promise<void> {
    await this.callMethod(instanceId, "MoveToPosition", [
      Math.max(0, Math.min(100, angle)),
      Math.max(0, Math.min(100, position)),
    ]);
  }

  /**
   * Open a blind via CallMethod.
   */
  async openBlind(instanceId: string): Promise<void> {
    await this.callMethod(instanceId, "Open");
  }

  /**
   * Close a blind via CallMethod.
   */
  async closeBlind(instanceId: string): Promise<void> {
    await this.callMethod(instanceId, "Close");
  }

  /**
   * Stop a blind via CallMethod.
   */
  async stopBlind(instanceId: string): Promise<void> {
    await this.callMethod(instanceId, "Stop");
  }

  /**
   * Set climate target temperature for the current preset.
   * Uses fire-and-forget because climate methods don't send MethodReturn.
   */
  async setClimateTemperature(instanceId: string, temperature: number): Promise<void> {
    await this.callMethod(instanceId, "WriteCurrentSetTemperature", [temperature], true);
  }

  /**
   * Set climate preset mode.
   * Mode values: "comfort" | "eco" | "away"
   * Uses fire-and-forget because climate methods don't send MethodReturn.
   */
  async setClimateMode(instanceId: string, mode: "comfort" | "eco" | "away"): Promise<void> {
    const methodMap: Record<string, string> = {
      comfort: "WriteDayMode",
      eco: "WriteNightMode",
      away: "WriteFreezeMode",
    };
    await this.callMethod(instanceId, methodMap[mode], [], true);
  }

  /**
   * Activate a home state via CallMethod.
   */
  async activateHomeState(instanceId: string): Promise<void> {
    await this.callMethod(instanceId, "Activate");
  }

  /**
   * Turn bathroom radiator on for configured duration via CallMethod.
   */
  async setBathroomRadiatorOn(instanceId: string): Promise<void> {
    await this.callMethod(instanceId, "SwitchOneTime");
  }

  /**
   * Toggle bathroom radiator on/off via CallMethod.
   */
  async toggleBathroomRadiator(instanceId: string): Promise<void> {
    await this.callMethod(instanceId, "Switch");
  }

  // --------------------------------------------------------------------------
  // Internal Methods
  // --------------------------------------------------------------------------

  private rejectAllPending(error: Error): void {
    this.pendingRequests.forEach(({ reject, timeout }) => {
      clearTimeout(timeout);
      reject(error);
    });
    this.pendingRequests.clear();
  }

  private resetConnectionState(): void {
    this.sequenceId = 1;
  }

  private async sendFireAndForget(methodName: string, args: unknown[]): Promise<void> {
    if (!this.isConnected()) {
      await this.connect();
    }
    if (!this.ws) {
      throw new Error("WebSocket not connected");
    }
    const seq = this.sequenceId++;
    const message: WsMessage = {
      methodName: "CallWithReturn",
      request: {
        args,
        methodName,
        sequenceId: seq,
      },
    };
    this.ws.send(JSON.stringify(message));
  }

  private async login(): Promise<string> {
    return performLogin(this.host, EVON_USERNAME, EVON_PASSWORD);
  }

  private async call<T>(methodName: string, args: unknown[]): Promise<T | null> {
    if (!this.isConnected()) {
      await this.connect();
    }

    if (!this.isConnected()) {
      throw new Error("WebSocket not connected after connect");
    }

    try {
      return await this.callWithReturn<T>(methodName, args);
    } catch (error) {
      if (error instanceof Error && error.message === "WebSocket not connected") {
        this.connected = false;
        await this.connect();
        if (!this.isConnected()) {
          throw new Error("WebSocket not connected after reconnect", { cause: error });
        }
        return this.callWithReturn<T>(methodName, args);
      }
      throw error;
    }
  }

  private callWithReturn<T>(methodName: string, args: unknown[]): Promise<T | null> {
    return new Promise((resolve, reject) => {
      const seq = this.sequenceId++;
      const timeout = setTimeout(() => {
        this.pendingRequests.delete(seq);
        reject(new Error(`WebSocket call timeout: ${methodName}`));
      }, API_TIMEOUT_MS);

      this.pendingRequests.set(seq, {
        resolve: resolve as (value: unknown) => void,
        reject,
        timeout,
      });

      const message: WsMessage = {
        methodName: "CallWithReturn",
        request: {
          args,
          methodName,
          sequenceId: seq,
        },
      };

      if (!this.ws) {
        clearTimeout(timeout);
        this.pendingRequests.delete(seq);
        reject(new Error("WebSocket not connected"));
        return;
      }
      this.ws.send(JSON.stringify(message));
    });
  }

  /** Process one frame; returns its type ("Connected", "Event", "Callback") or null. */
  private handleMessage(data: string): string | null {
    try {
      const msg = JSON.parse(data);
      const [type, payload, extra] = msg as [string, unknown, unknown];

      if (type === "Connected") {
        // Extract user data
        const userData = (extra as { _userData?: WsUserData })?._userData;
        if (userData) {
          this.userData = userData;
        }
        return type;
      }

      if (type === "Event") {
        const event = payload as { methodName: string; args: unknown[] };
        if (event.methodName === "ValuesChanged") {
          this.handleValuesChanged(event.args[0] as { table: ValuesChangedTable });
        }
        return type;
      }

      if (type === "Callback") {
        const callback = payload as { sequenceId: number; methodName: string; args: unknown[] };
        const pending = this.pendingRequests.get(callback.sequenceId);
        if (pending) {
          clearTimeout(pending.timeout);
          this.pendingRequests.delete(callback.sequenceId);
          pending.resolve(callback.args?.[0] ?? null);
        }
        return type;
      }
      return null;
    } catch (error) {
      console.warn("Error parsing WebSocket message:", error);
      return null;
    }
  }

  private handleValuesChanged(data: { table: ValuesChangedTable }): void {
    if (!data?.table) return;

    // Group values by instance ID
    const grouped: Record<string, Record<string, unknown>> = {};

    for (const [key, entry] of Object.entries(data.table)) {
      const parts = key.split(".");
      const property = parts.pop();
      if (!property) {
        continue;
      }
      const instanceId = parts.join(".");

      if (!grouped[instanceId]) {
        grouped[instanceId] = {};
      }
      if (entry.value?.Value === undefined) {
        console.warn(`WS: ValuesChanged entry missing value for key ${key}`);
      }
      grouped[instanceId][property] = entry.value?.Value;
    }

    // Notify subscribers
    for (const [instanceId, properties] of Object.entries(grouped)) {
      const callback = this.subscriptions.get(instanceId);
      if (callback) {
        callback(instanceId, properties);
      }
    }
  }
}

// ============================================================================
// Singleton Instance
// ============================================================================

let wsClientInstance: EvonWsClient | null = null;

/**
 * Get the singleton WebSocket client instance.
 */
export function getWsClient(): EvonWsClient {
  if (!wsClientInstance) {
    wsClientInstance = new EvonWsClient();
  }
  return wsClientInstance;
}

// ============================================================================
// Convenience Functions
// ============================================================================

/**
 * Get all lights via WebSocket.
 */
export async function wsGetLights(): Promise<DeviceInstance[]> {
  const client = getWsClient();
  await client.connect();
  return client.getInstances("Base.bLight");
}

/**
 * Get all blinds via WebSocket.
 */
export async function wsGetBlinds(): Promise<DeviceInstance[]> {
  const client = getWsClient();
  await client.connect();
  return client.getInstances("Base.bBlind");
}

/**
 * Get light state via WebSocket.
 */
export async function wsGetLightState(
  instanceId: string
): Promise<{ isOn: boolean; brightness: number; name: string }> {
  const client = getWsClient();
  await client.connect();

  const values = await client.getPropertyValues([
    { Instanceid: instanceId, Properties: ["Name", "IsOn", "ScaledBrightness"] },
  ]);

  const props = values[instanceId] || {};
  return {
    name: (props.Name as string) || instanceId,
    isOn: (props.IsOn as boolean) ?? false,
    brightness: (props.ScaledBrightness as number) ?? 0,
  };
}

/**
 * Get blind state via WebSocket.
 */
export async function wsGetBlindState(
  instanceId: string
): Promise<{ position: number; angle: number; name: string }> {
  const client = getWsClient();
  await client.connect();

  const values = await client.getPropertyValues([
    { Instanceid: instanceId, Properties: ["Name", "Position", "Angle"] },
  ]);

  const props = values[instanceId] || {};
  return {
    name: (props.Name as string) || instanceId,
    position: (props.Position as number) ?? 0,
    angle: (props.Angle as number) ?? 0,
  };
}

/**
 * Control a light via WebSocket.
 */
export async function wsControlLight(
  instanceId: string,
  options: { on?: boolean; brightness?: number }
): Promise<void> {
  const client = getWsClient();
  await client.connect();

  const ops: Promise<void>[] = [];
  if (options.on !== undefined) {
    ops.push(client.setLightOn(instanceId, options.on));
  }
  if (options.brightness !== undefined) {
    ops.push(client.setLightBrightness(instanceId, options.brightness));
  }
  await Promise.all(ops);
}

/**
 * Control a blind via WebSocket using CallMethod MoveToPosition([angle, position]).
 * MoveToPosition always sets both values. When only position or angle is given, the
 * other one is read from the blind first (Position / Angle), so a position-only call
 * keeps the current tilt and vice versa; if that value cannot be read, the call throws
 * instead of sending 0 (angle 0 / position 0 = fully open). Pass both to skip the read.
 */
export async function wsControlBlind(
  instanceId: string,
  options: { position?: number; angle?: number; action?: "open" | "close" | "stop" }
): Promise<void> {
  const client = getWsClient();
  await client.connect();

  if (options.action === "open") {
    await client.openBlind(instanceId);
  } else if (options.action === "close") {
    await client.closeBlind(instanceId);
  } else if (options.action === "stop") {
    await client.stopBlind(instanceId);
  } else if (options.position !== undefined || options.angle !== undefined) {
    let { angle, position } = options;
    if (angle === undefined || position === undefined) {
      const values = await client.getPropertyValues([{ Instanceid: instanceId, Properties: ["Position", "Angle"] }]);
      const current = values[instanceId] ?? {};
      if (angle === undefined) {
        if (typeof current.Angle !== "number") {
          throw new Error(`Cannot read the current angle of ${instanceId}; pass both angle and position`);
        }
        angle = current.Angle;
      }
      if (position === undefined) {
        if (typeof current.Position !== "number") {
          throw new Error(`Cannot read the current position of ${instanceId}; pass both angle and position`);
        }
        position = current.Position;
      }
    }
    await client.moveBlindToPosition(instanceId, angle, position);
  }
}

/**
 * Get all climate zones via WebSocket.
 */
export async function wsGetClimateZones(): Promise<DeviceInstance[]> {
  const client = getWsClient();
  await client.connect();
  return client.getInstances(WS_DEVICE_CLASSES.CLIMATE);
}

/**
 * Get climate state via WebSocket.
 */
export async function wsGetClimateState(
  instanceId: string
): Promise<{ name: string; setTemperature: number; actualTemperature: number; mode: number }> {
  const client = getWsClient();
  await client.connect();

  const values = await client.getPropertyValues([
    { Instanceid: instanceId, Properties: ["Name", "SetTemperature", "ActualTemperature", "Mode"] },
  ]);

  const props = values[instanceId] || {};
  return {
    name: (props.Name as string) || instanceId,
    setTemperature: (props.SetTemperature as number) ?? 0,
    actualTemperature: (props.ActualTemperature as number) ?? 0,
    mode: (props.Mode as number) ?? 0,
  };
}

/**
 * Control climate via WebSocket using CallMethod (fire-and-forget).
 */
export async function wsControlClimate(
  instanceId: string,
  options: { temperature?: number; mode?: "comfort" | "eco" | "away" }
): Promise<void> {
  const client = getWsClient();
  await client.connect();

  if (options.mode !== undefined) {
    await client.setClimateMode(instanceId, options.mode);
  }
  if (options.temperature !== undefined) {
    await client.setClimateTemperature(instanceId, options.temperature);
  }
}

/**
 * Get all home states via WebSocket.
 */
export async function wsGetHomeStates(): Promise<DeviceInstance[]> {
  const client = getWsClient();
  await client.connect();
  return client.getInstances(WS_DEVICE_CLASSES.HOME_STATE);
}

/**
 * Get home state status via WebSocket.
 */
export async function wsGetHomeStateStatus(
  instanceId: string
): Promise<{ name: string; active: boolean }> {
  const client = getWsClient();
  await client.connect();

  const values = await client.getPropertyValues([
    { Instanceid: instanceId, Properties: ["Name", "Active"] },
  ]);

  const props = values[instanceId] || {};
  return {
    name: (props.Name as string) || instanceId,
    active: (props.Active as boolean) ?? false,
  };
}

/**
 * Activate a home state via WebSocket using CallMethod Activate.
 */
export async function wsActivateHomeState(instanceId: string): Promise<void> {
  const client = getWsClient();
  await client.connect();
  await client.activateHomeState(instanceId);
}

/**
 * Get all bathroom radiators via WebSocket.
 */
export async function wsGetBathroomRadiators(): Promise<DeviceInstance[]> {
  const client = getWsClient();
  await client.connect();
  return client.getInstances(WS_DEVICE_CLASSES.BATHROOM_RADIATOR);
}

/**
 * Get bathroom radiator state via WebSocket.
 */
export async function wsGetBathroomRadiatorState(
  instanceId: string
): Promise<{
  name: string;
  isOn: boolean;
  timerMinutes: number;
  permanentlyOn: boolean;
  permanentlyOff: boolean;
}> {
  const client = getWsClient();
  await client.connect();

  const values = await client.getPropertyValues([
    {
      Instanceid: instanceId,
      Properties: ["Name", "Output", "EnableForMins", "PermanentlyOn", "PermanentlyOff"],
    },
  ]);

  const props = values[instanceId] || {};
  return {
    name: (props.Name as string) || instanceId,
    isOn: (props.Output as boolean) ?? false,
    timerMinutes: (props.EnableForMins as number) ?? 0,
    permanentlyOn: (props.PermanentlyOn as boolean) ?? false,
    permanentlyOff: (props.PermanentlyOff as boolean) ?? false,
  };
}

/**
 * Control bathroom radiator via WebSocket using CallMethod.
 */
export async function wsControlBathroomRadiator(
  instanceId: string,
  options: { on?: boolean }
): Promise<void> {
  const client = getWsClient();
  await client.connect();

  if (options.on === true) {
    await client.setBathroomRadiatorOn(instanceId);
  } else if (options.on === false) {
    // SwitchOff is ignored by radiators, so "off" is a Switch toggle, which would turn
    // a radiator that is already off ON. Toggle only when it reports Output = true.
    const values = await client.getPropertyValues([{ Instanceid: instanceId, Properties: ["Output"] }]);
    if (values[instanceId]?.Output === true) {
      await client.toggleBathroomRadiator(instanceId);
    }
  }
}
