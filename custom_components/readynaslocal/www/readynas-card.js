/** ReadyNAS card: compose native Lovelace cards; no direct NAS requests. */
const DOMAIN = "readynaslocal";
const DEFAULTS = {
  show_heading: true, show_power: true, show_health: true, show_system: true,
  show_storage: true, show_history: true, confirm_shutdown: true,
  warning_threshold: 80, critical_threshold: 95, days_to_show: 90,
};
const LABELS = {
  device_id: "ReadyNAS device", name: "Name override", volume: "Volume (blank = automatic)",
  show_heading: "Device heading", show_power: "Power control",
  show_health: "Health status", show_system: "Model, uptime, CPU and fan",
  show_storage: "Utilisation, capacity and free space", show_history: "Free-space history",
  confirm_shutdown: "Confirm shutdown", warning_threshold: "Warning (%)",
  critical_threshold: "Critical (%)", days_to_show: "History (days)",
};

export function normaliseConfig(config) {
  const c = { ...DEFAULTS, ...config };
  for (const k of Object.keys(DEFAULTS)) {
    if (c[k] === undefined || c[k] === null) c[k] = DEFAULTS[k];
    if (typeof DEFAULTS[k] === "boolean" && typeof c[k] !== "boolean") {
      throw new Error(LABELS[k] + " must be true or false");
    }
  }
  const { warning_threshold: w, critical_threshold: r, days_to_show: d } = c;
  if (!Number.isFinite(w) || !Number.isFinite(r) || w <= 0 || r <= w || r > 100) {
    throw new Error("Use 0 < warning < critical <= 100");
  }
  if (!Number.isInteger(d) || d < 1 || d > 365) {
    throw new Error("History must be between 1 and 365 days");
  }
  for (const k of ["device_id", "name", "volume"]) {
    if (c[k] != null && typeof c[k] !== "string") throw new Error(LABELS[k] + " must be text");
  }
  return c;
}

export function resolveEntities(registry, deviceId, requestedVolume) {
  // Unique IDs belong to the integration, not the user-editable entity IDs.
  const entries = registry.filter(e => e.device_id === deviceId && e.platform === DOMAIN);
  const domain = e => e.entity_id.split(".")[0];
  const baseEntry = [
    ["switch", "_power"], ["sensor", "_cpu_temp"], ["sensor", "_fan_speed"],
  ].map(([d, suffix]) => {
    const entry = entries.find(e => domain(e) === d &&
      e.unique_id?.startsWith("readynas_") && e.unique_id.endsWith(suffix));
    return entry && { prefix: entry.unique_id.slice(0, -suffix.length), entry };
  }).find(Boolean);
  if (!baseEntry) return null;

  const { prefix, entry } = baseEntry;
  const enabled = entries.filter(e => !e.disabled_by);
  const find = (d, id) => enabled.find(e => domain(e) === d && e.unique_id === id)?.entity_id;
  const get = (d, suffix) => find(d, prefix + "_" + suffix);
  const volumePrefix = prefix + "_volume_";
  const metrics = ["used_percentage", "capacity_gb", "free_gb"];
  const volumes = new Set();
  for (const e of enabled) {
    if (domain(e) !== "sensor" || !e.unique_id?.startsWith(volumePrefix)) continue;
    for (const metric of metrics) {
      const suffix = "_" + metric;
      if (e.unique_id.endsWith(suffix)) {
        const volume = e.unique_id.slice(volumePrefix.length, -suffix.length);
        if (volume) volumes.add(volume);
      }
    }
  }
  const names = [...volumes].sort();
  const volume = requestedVolume?.trim() || (volumes.has("data") ? "data" : names[0]);
  const health = enabled.find(e => domain(e) === "binary_sensor" &&
    e.config_entry_id === entry.config_entry_id &&
    e.unique_id === entry.config_entry_id + "_health_status")?.entity_id;
  return {
    power: get("switch", "power"), health,
    model: get("sensor", "model"), uptime: get("sensor", "uptime"),
    cpu: get("sensor", "cpu_temp"), fan: get("sensor", "fan_speed"),
    volumes: names, volume,
    percentage: volume && get("sensor", "volume_" + volume + "_used_percentage"),
    capacity: volume && get("sensor", "volume_" + volume + "_capacity_gb"),
    free: volume && get("sensor", "volume_" + volume + "_free_gb"),
  };
}

const tile = (entity, name, extra = {}) => ({
  type: "tile", entity, name, tap_action: { action: "more-info" },
  icon_tap_action: { action: "more-info" }, ...extra,
});
const grid = cards => ({ type: "grid", columns: 2, square: false, cards });

export function buildCard(c, e, name) {
  const cards = [];
  if (c.show_heading) cards.push({ type: "heading", heading: name, heading_style: "title", icon: "mdi:nas" });
  const system = [];
  if (c.show_power && e.power) {
    // Explicit actions prevent a late confirmation from toggling a now-off NAS.
    // Conditional native cards handle live state changes without rebuilding history.
    for (const on of [true, false]) {
      const action = {
        action: "perform-action", perform_action: on ? "switch.turn_off" : "switch.turn_on",
        target: { entity_id: e.power },
      };
      if (on && c.confirm_shutdown) action.confirmation = { text: "Are you sure you want to shut down " + name + "?" };
      system.push({
        type: "conditional",
        conditions: [{ condition: "state", entity: e.power, ...(on ? { state: "on" } : { state_not: "on" }) }],
        card: tile(e.power, name, { icon_tap_action: action }),
      });
    }
  }
  if (c.show_health && e.health) system.push(tile(e.health, "Health Status"));
  if (c.show_system) {
    for (const [key, label] of [["model", "Model"], ["uptime", "Uptime"], ["cpu", "CPU Temp"], ["fan", "Fan Speed"]]) {
      if (e[key]) system.push(tile(e[key], label));
    }
  }
  if (system.length) cards.push(grid(system));
  if (c.show_storage) {
    if (e.percentage) cards.push({
      type: "gauge", entity: e.percentage, name: "Volume utilisation",
      min: 0, max: 100, needle: true,
      severity: { green: 0, yellow: c.warning_threshold, red: c.critical_threshold },
    });
    const sizes = [];
    if (e.capacity) sizes.push(tile(e.capacity, "Capacity", { icon: "mdi:database" }));
    if (e.free) sizes.push(tile(e.free, "Free space", { icon: "mdi:database-check" }));
    if (sizes.length) cards.push(grid(sizes));
  }
  if (c.show_history && e.free) cards.push({
    type: "statistics-graph", title: "Free space",
    entities: [{ entity: e.free, name: "Free space" }],
    days_to_show: c.days_to_show, period: "day", chart_type: "line",
    stat_types: ["mean", "min", "max"],
  });
  return { type: "vertical-stack", cards };
}

// One registry request per frontend connection/registry revision, shared by
// all cards. Registry changes trigger rediscovery, not NAS polling.
const registryCache = new WeakMap();
function registryFor(hass) {
  const key = hass.connection;
  const revision = hass.entities;
  const previous = registryCache.get(key);
  if (previous && previous.revision === revision &&
      (!previous.failed || Date.now() < previous.retryAt)) return previous.promise;
  const entry = { revision, failed: false };
  entry.promise = hass.callWS({ type: "config/entity_registry/list" }).then(list =>
    list.filter(e => e.platform === DOMAIN)
  ).catch(error => {
    entry.failed = true;
    entry.retryAt = Date.now() + 30000;
    throw error;
  });
  registryCache.set(key, entry);
  return entry.promise;
}

class ReadyNASCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = ":host{display:block} ha-card{padding:16px} .notice{color:var(--secondary-text-color);margin:8px 0}";
    this._root = document.createElement("div");
    this.shadowRoot.append(style, this._root);
  }

  static getStubConfig(hass) {
    const entity = Object.values(hass?.entities || {}).find(e => e.platform === DOMAIN && e.device_id);
    return { ...DEFAULTS, ...(entity ? { device_id: entity.device_id } : {}) };
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "device_id", required: true, selector: { device: { filter: [{ integration: DOMAIN }] } } },
        { name: "name", selector: { text: {} } },
        { name: "volume", selector: { text: {} } },
        ...Object.keys(DEFAULTS).filter(k => typeof DEFAULTS[k] === "boolean").map(name =>
          ({ name, default: DEFAULTS[name], selector: { boolean: {} } })),
        { name: "warning_threshold", default: 80, selector: { number: { min: 1, max: 99, mode: "box" } } },
        { name: "critical_threshold", default: 95, selector: { number: { min: 2, max: 100, mode: "box" } } },
        { name: "days_to_show", default: 90, selector: { number: { min: 1, max: 365, mode: "box" } } },
      ],
      computeLabel: field => LABELS[field.name],
      computeHelper: field => field.name === "volume" ? "Leave blank for data or the first discovered volume. Enter the exact volume name to override." : undefined,
    };
  }

  setConfig(config) {
    this._config = normaliseConfig(config);
    this._sync();
  }

  set hass(hass) {
    this._hass = hass;
    if (this._child) this._child.hass = hass;
    this._sync();
  }

  getCardSize() {
    return this._child?.getCardSize?.() ?? 12;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  _sync() {
    if (!this._config || !this._hass) return;
    if (!this._config.device_id) {
      this._message("Select a ReadyNAS device in the card editor.");
      return;
    }
    const request = registryFor(this._hass);
    if (request !== this._request) {
      this._request = request;
      request.then(registry => {
        if (request !== this._request) return;
        this._registry = registry;
        this._render();
      }).catch(error => {
        if (request !== this._request) return;
        this._registry = undefined;
        this._message("Could not read the Home Assistant entity registry: " + error.message);
      });
    }
    if (this._registry) this._render();
    else if (!this._signature) this._message("Discovering ReadyNAS entities…");
  }

  _message(text) {
    const signature = "message:" + text;
    if (this._signature === signature) return;
    this._signature = signature;
    this._child = undefined;
    const card = document.createElement("ha-card");
    card.textContent = text;
    this._root.replaceChildren(card);
  }

  _render() {
    const c = this._config;
    if (!c.device_id) return;
    const e = resolveEntities(this._registry, c.device_id, c.volume);
    if (!e) {
      this._message("No ReadyNAS entities found for this device. Check the integration and selected device.");
      return;
    }
    const device = this._hass.devices?.[c.device_id];
    const name = c.name?.trim() || device?.name_by_user || device?.name || "ReadyNAS";
    const config = buildCard(c, e, name);
    const notice = (c.show_storage || c.show_history) && !e.percentage && !e.capacity && !e.free
      ? (c.volume ? "Volume not discovered: " + c.volume + ". Available volumes: " + (e.volumes.join(", ") || "none")
                  : "Storage entities will appear after the first successful NAS poll.")
      : "";
    const signature = JSON.stringify([config, notice]);
    if (signature === this._signature) return;
    if (!config.cards.length && !notice) {
      this._message("No enabled ReadyNAS entities match the selected display options.");
      return;
    }
    this._signature = signature;
    // A changed device or entity mapping must not leave the previous power
    // control actionable while asynchronous native card loading is pending.
    this._child = undefined;
    this._root.replaceChildren();
    // Do not rebuild the statistics card on unrelated state changes.
    this._build(config, notice, signature);
  }

  async _build(config, notice, signature) {
    try {
      const helpers = await window.loadCardHelpers();
      if (this._signature !== signature) return;
      const children = [];
      let child;
      if (config.cards.length) {
        child = helpers.createCardElement(config);
        child.hass = this._hass;
        children.push(child);
      }
      if (notice) {
        const message = document.createElement("ha-card");
        message.className = "notice";
        message.textContent = notice;
        children.push(message);
      }
      this._child = child;
      this._root.replaceChildren(...children);
    } catch (error) {
      if (this._signature === signature) this._message("Could not build ReadyNAS card: " + error.message);
    }
  }
}

if (!customElements.get("readynas-card")) {
  customElements.define("readynas-card", ReadyNASCard);
}
window.customCards = window.customCards || [];
if (!window.customCards.some(card => card.type === "readynas-card")) {
  window.customCards.push({
    type: "readynas-card", name: "ReadyNAS", preview: true,
    description: "Power, health, storage utilisation and history for a ReadyNAS device.",
    documentationURL: "https://github.com/simontuckwell/home-assistant-readynaslocal#dashboard-card",
  });
}
