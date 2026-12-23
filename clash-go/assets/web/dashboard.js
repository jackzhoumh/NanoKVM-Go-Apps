/**
 * Restricted dashboard adapters from MetaCubeXD v1.280.2 packages/ui.
 * Derived from utils/index.ts, Latency.vue and SubscriptionInfo.vue.
 * MIT license and copyright in LICENSE.
 */
export function filterProxiesByName(names, keyword) {
  const trimmed = keyword.trim().toLowerCase();
  if (!trimmed) return names;
  return names.filter((name) => name.toLowerCase().includes(trimmed));
}

export function classifyLatency(latency, thresholds) {
  if (latency > thresholds.high) return 'slow';
  if (latency > thresholds.medium) return 'medium';
  if (!latency) return 'not-connected';
  return 'good';
}

export function nodeList(members, labels, delays, keyword, order) {
  const display = (id) => labels[id]?.name || id;
  const matches = new Set(filterProxiesByName(members.map(display), keyword));
  const keys = members.filter((id) => matches.has(display(id)));
  if (order === 'name') keys.sort((a, b) => display(a).localeCompare(display(b)));
  if (order === 'latency') {
    const delay = (id) => delays[id]?.delay || Infinity;
    keys.sort((a, b) => delay(a) - delay(b));
  }
  return keys;
}

export function bytes(n) {
  if (!Number.isFinite(n)) return '未知';
  const i = Math.min(4, Math.floor(Math.log2(Math.max(1, n)) / 10));
  return (n / 1024 ** i).toFixed(i ? 1 : 0) + ' ' +
      ['B', 'KiB', 'MiB', 'GiB', 'TiB'][i];
}
