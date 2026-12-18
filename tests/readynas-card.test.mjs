import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

// The production JS is a browser module, with no third-party build dependency.
globalThis.HTMLElement = class {};
globalThis.customElements = { get: () => undefined, define: () => {} };
globalThis.window = {};
const source = await readFile(new URL("../custom_components/readynaslocal/www/readynas-card.js", import.meta.url), "utf8");
const { normaliseConfig, resolveEntities, buildCard } = await import(
  "data:text/javascript;base64," + Buffer.from(source).toString("base64")
);

const prefix = "readynas_nas.example";
function row(entity_id, unique_id, more = {}) {
  return { entity_id, unique_id, device_id: "nas1", platform: "readynaslocal", config_entry_id: "entry1", ...more };
}
const registry = [
  row("switch.renamed_power", prefix + "_power"),
  row("binary_sensor.renamed_health", "entry1_health_status"),
  row("sensor.renamed_cpu", prefix + "_cpu_temp"),
  row("sensor.renamed_fan", prefix + "_fan_speed"),
  row("sensor.renamed_model", prefix + "_model"),
  row("sensor.renamed_uptime", prefix + "_uptime"),
  row("sensor.renamed_utilisation", prefix + "_volume_data_used_percentage"),
  row("sensor.renamed_capacity", prefix + "_volume_data_capacity_gb"),
  row("sensor.renamed_free", prefix + "_volume_data_free_gb"),
  row("sensor.archive_percentage", prefix + "_volume_archive_2026_used_percentage"),
  row("sensor.archive_free", prefix + "_volume_archive_2026_free_gb"),
  row("sensor.unrelated", prefix + "_volume_data_used_percentage", { device_id: "nas2" }),
  row("sensor.other_integration", prefix + "_volume_data_capacity_gb", { platform: "other" }),
];

test("registry identity survives renaming and selects the correct device and volume", () => {
  const e = resolveEntities(registry, "nas1");
  assert.equal(e.power, "switch.renamed_power");
  assert.equal(e.health, "binary_sensor.renamed_health");
  assert.equal(e.cpu, "sensor.renamed_cpu");
  assert.equal(e.fan, "sensor.renamed_fan");
  assert.equal(e.percentage, "sensor.renamed_utilisation");
  assert.equal(e.capacity, "sensor.renamed_capacity");
  assert.equal(e.free, "sensor.renamed_free");
  assert.equal(e.volume, "data");
  assert.deepEqual(e.volumes, ["archive_2026", "data"]);
  assert.equal(resolveEntities(registry, "nas1", "archive_2026").free, "sensor.archive_free");
  assert.equal(resolveEntities(registry, "nas1", "missing").free, undefined);
  assert.equal(resolveEntities(registry, "missing"), null);
});

test("discovery handles partial/offline device and disabled entities", () => {
  const offline = [registry[0], registry[1], registry[2]];
  const e = resolveEntities(offline, "nas1");
  assert.equal(e.power, "switch.renamed_power");
  assert.equal(e.percentage, undefined);
  assert.equal(e.model, undefined);
  const disabled = registry.map(e => e.entity_id === "switch.renamed_power"
    ? { ...e, disabled_by: "user" } : e);
  assert.equal(resolveEntities(disabled, "nas1").power, undefined);
  assert.equal(resolveEntities(disabled, "nas1").health, "binary_sensor.renamed_health");
  assert.equal(resolveEntities(registry.slice(1), "nas1").cpu, "sensor.renamed_cpu");
});

test("native cards and shutdown confirmation match the template", () => {
  const e = resolveEntities(registry, "nas1");
  const c = normaliseConfig({ device_id: "nas1" });
  const plan = buildCard(c, e, "ReadyNAS-1");
  assert.equal(plan.type, "vertical-stack");
  assert.deepEqual(plan.cards.map(c => c.type), ["heading", "grid", "gauge", "grid", "statistics-graph"]);
  const [on, off] = plan.cards[1].cards;
  assert.equal(on.conditions[0].state, "on");
  assert.equal(off.conditions[0].state_not, "on");
  assert.equal(on.card.icon_tap_action.perform_action, "switch.turn_off");
  assert.equal(on.card.icon_tap_action.target.entity_id, "switch.renamed_power");
  assert.match(on.card.icon_tap_action.confirmation.text, /ReadyNAS-1/);
  assert.equal(off.card.icon_tap_action.perform_action, "switch.turn_on");
  assert.equal(off.card.icon_tap_action.confirmation, undefined);
  assert.deepEqual(plan.cards[2].severity, { green: 0, yellow: 80, red: 95 });
  assert.equal(plan.cards[4].entities[0].entity, "sensor.renamed_free");
  assert.equal(plan.cards[4].days_to_show, 90);
});

test("options, thresholds, history and missing values", () => {
  const e = resolveEntities(registry, "nas1");
  const plan = buildCard(normaliseConfig({
    show_heading: false, show_power: false, show_health: false, show_system: false,
    warning_threshold: 75, critical_threshold: 90, days_to_show: 30,
  }), e, "NAS");
  assert.deepEqual(plan.cards.map(c => c.type), ["gauge", "grid", "statistics-graph"]);
  assert.equal(plan.cards[2].days_to_show, 30);
  assert.deepEqual(plan.cards[0].severity, { green: 0, yellow: 75, red: 90 });
  const noConfirm = buildCard(normaliseConfig({ confirm_shutdown: false }), e, "NAS");
  assert.equal(noConfirm.cards[1].cards[0].card.icon_tap_action.confirmation, undefined);
  const offline = buildCard(normaliseConfig({}), resolveEntities(registry.slice(0, 3), "nas1"), "NAS");
  assert.deepEqual(offline.cards.map(c => c.type), ["heading", "grid"]);
  assert.throws(() => normaliseConfig({ warning_threshold: 95, critical_threshold: 80 }));
  assert.throws(() => normaliseConfig({ days_to_show: 0 }));
  assert.throws(() => normaliseConfig({ confirm_shutdown: "false" }));
});

test("card picker registered", () => {
  assert.equal(window.customCards[0].type, "readynas-card");
});
