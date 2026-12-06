// Tests for the Lovelace card served by the HA integration
// (custom_components/evon/www/evon-camera-recording-card.js). The card is a plain
// browser script, so it is loaded into a VM context with minimal DOM stand-ins.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const CARD_PATH = new URL("../custom_components/evon/www/evon-camera-recording-card.js", import.meta.url);

function loadCard(times = 1) {
  const defined = {};
  class FakeHTMLElement {
    attachShadow() {
      this.shadowRoot = { querySelector: () => null, innerHTML: "" };
      return this.shadowRoot;
    }
  }
  const ctx = {
    HTMLElement: FakeHTMLElement,
    customElements: {
      // Like the browser: defining the same tag twice throws.
      define: (name, cls) => {
        if (defined[name]) throw new Error(`"${name}" has already been defined`);
        defined[name] = cls;
      },
      get: (name) => defined[name],
    },
    addEventListener() {},
    removeEventListener() {},
    dispatchEvent() {},
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    console,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  // Wrapped in a function scope like an ES module (how HA loads Lovelace
  // resources), so a second load re-runs the file instead of a const clash.
  const source = `(function () {\n${readFileSync(CARD_PATH, "utf8")}\n})();`;
  for (let i = 0; i < times; i++) vm.runInContext(source, ctx);
  return defined;
}

function doorCard(callService) {
  const Card = loadCard()["evon-camera-recording-card"];
  const card = new Card();
  card.setConfig({ entity: "camera.door", door_button: "button.door_open" });
  card._hass = { states: { "button.door_open": { state: "unknown" } }, callService };
  return card;
}

test("open-door press still works after the card is detached during the feedback window", async () => {
  let presses = 0;
  const card = doorCard(async () => {
    presses += 1;
  });

  await card._openDoor();
  assert.equal(presses, 1);

  // Popup closed / view switched within the 3 s "Opening…" window.
  card.disconnectedCallback();

  await card._openDoor();
  assert.equal(presses, 2, "a detached-and-reattached card must accept the next press");
  card.disconnectedCallback();
});

test("double tap during the feedback window is still ignored", async () => {
  let presses = 0;
  const card = doorCard(async () => {
    presses += 1;
  });

  await card._openDoor();
  await card._openDoor();

  assert.equal(presses, 1);
  card.disconnectedCallback();
});

test("recording metadata is HTML-escaped before it reaches innerHTML", () => {
  const Card = loadCard()["evon-camera-recording-card"];
  const card = new Card();
  card.shadowRoot = {
    innerHTML: "",
    querySelector: () => ({ addEventListener() {} }),
    querySelectorAll: () => [],
  };
  card.setConfig({ entity: "camera.door" });
  const evil = '/evon/recordings/Door_x" onmouseover="alert(1)" x=".mp4';
  card._expandedVideo = evil;
  card._resolvedUrl = '/signed"><img src=x onerror=alert(2)>';
  card._hass = {
    states: {
      "camera.door": {
        state: "idle",
        attributes: {
          recent_recordings: [{ url: evil, timestamp: "<script>alert(3)</script>", size: "<b>1 KB</b>" }],
        },
      },
    },
  };
  card._render();
  const html = card.shadowRoot.innerHTML;
  assert.ok(!html.includes("onmouseover="), "the URL must not be written into an attribute raw");
  assert.ok(!html.includes("<script>"), "the timestamp must be escaped");
  assert.ok(!html.includes("<b>1 KB</b>"), "the size must be escaped");
  assert.ok(!html.includes("<img src=x"), "the signed URL must be escaped");
  assert.ok(html.includes("&lt;script&gt;alert(3)&lt;/script&gt;"));
});

test("loading the card resource twice does not throw (e.g. two ?v= URLs after a bump)", () => {
  const defined = loadCard(2);
  assert.ok(defined["evon-camera-recording-card"]);
  assert.ok(defined["evon-live-clock"]);
});

function recordingCard(callWS) {
  const Card = loadCard()["evon-camera-recording-card"];
  const card = new Card();
  card.setConfig({ entity: "camera.door" });
  card._render = () => {};
  card._hass = { states: {}, callWS };
  return card;
}

test("a slow sign reply for an earlier click does not replace the video of the current one", async () => {
  const pending = {};
  const card = recordingCard(
    (msg) => new Promise((resolve) => (pending[msg.path] = () => resolve({ path: `${msg.path}?authSig=x` })))
  );

  const first = card._toggleVideo("/evon/recordings/A.mp4");
  const second = card._toggleVideo("/evon/recordings/B.mp4");
  pending["/evon/recordings/B.mp4"]();
  await second;
  pending["/evon/recordings/A.mp4"](); // A's reply arrives last
  await first;

  assert.equal(card._expandedVideo, "/evon/recordings/B.mp4");
  assert.equal(card._resolvedUrl, "/evon/recordings/B.mp4?authSig=x");
});

function recordingState(recording, duration) {
  return {
    states: { "camera.door": { state: "idle", attributes: { recording, recording_duration: duration } } },
  };
}

test("the stopwatch keeps running after the popup is closed and reopened during a recording", () => {
  const Card = loadCard()["evon-camera-recording-card"];
  const card = new Card();
  card.setConfig({ entity: "camera.door" });
  card._render = () => {};

  card.hass = recordingState(true, 12.4);
  assert.ok(card._stopwatchInterval, "starts on the first recording state");

  card.disconnectedCallback(); // popup closed
  card.hass = recordingState(true, 40.2); // updates while detached
  card.connectedCallback(); // popup reopened

  try {
    assert.ok(card._stopwatchInterval, "must run again after reattach");
    assert.equal(card._stopwatchSeconds, 40);
  } finally {
    card.disconnectedCallback();
  }
});

function liveClock(attributes) {
  const Clock = loadCard()["evon-live-clock"];
  const clock = new Clock();
  clock._root = { textContent: "", style: {} };
  clock.setConfig({ entity: "camera.door" });
  // last_updated is "now": the clock must ignore it and use the frame time.
  clock.hass = { states: { "camera.door": { last_updated: new Date().toISOString(), attributes } } };
  return clock;
}

test("live clock shows the frame's capture time and age from image_last_updated", () => {
  const frame = new Date(Date.now() - 20_000);
  const clock = liveClock({ image_last_updated: frame.toISOString() });
  const p = (n) => String(n).padStart(2, "0");
  const hhmmss = `${p(frame.getHours())}:${p(frame.getMinutes())}:${p(frame.getSeconds())}`;

  assert.match(clock._root.textContent, new RegExp(`^${hhmmss} · (19|20|21)s ago$`));
  assert.equal(clock._root.style.color, "#ff8a80", "older than 15 s is red");
});

test("live clock colours: white up to 5 s, amber up to 15 s", () => {
  assert.equal(liveClock({ image_last_updated: new Date().toISOString() })._root.style.color, "#fff");
  const amber = liveClock({ image_last_updated: new Date(Date.now() - 10_000).toISOString() });
  assert.equal(amber._root.style.color, "#ffd54f");
});

test("live clock without a frame says so instead of showing the wall clock", () => {
  assert.equal(liveClock({})._root.textContent, "no frame");
});

test("the stopwatch does not start on reattach when nothing is recording", () => {
  const Card = loadCard()["evon-camera-recording-card"];
  const card = new Card();
  card.setConfig({ entity: "camera.door" });
  card._render = () => {};
  card.hass = recordingState(false, undefined);

  card.connectedCallback();

  assert.equal(card._stopwatchInterval, null);
  card.disconnectedCallback();
});
