/* Offline data decoding; no fetch, CDN or server, including file:// pages. */
(function (root) {
  'use strict';
  async function decodeChartData(text, encoding = 'json') {
    if (encoding === 'gzip-base64') {
      if (typeof DecompressionStream !== 'function') throw new Error('Open this chart in an updated Chrome or Edge to decode the embedded data.');
      const binary = atob(text.trim()), bytes = new Uint8Array(binary.length);
      for (let i = 0; i < bytes.length; i++) bytes[i] = binary.charCodeAt(i);
      text = await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
    } else if (encoding !== 'json') throw new Error('Unknown chart data encoding: ' + encoding);
    const packed = JSON.parse(text);
    if (encoding !== 'gzip-base64') return packed;
    if (packed.format !== 'chart-workspace-v1' || !Array.isArray(packed.links)) throw new Error('Invalid chart data bundle.');
    const data = packed.data;
    for (const [path, source] of packed.links) {
      let parent = data, value = data;
      for (const key of path.slice(0, -1)) parent = parent[key];
      for (const key of source) value = value[key];
      if (!Array.isArray(value)) throw new Error('Invalid chart series reference.');
      parent[path.at(-1)] = value;
    }
    if (packed.equity_table) {
      const table = packed.equity_table;
      const lookup = path => path.reduce((value, key) => value[key], data);
      const capital = lookup(table.capital), equity = lookup(table.equity);
      if (!Number.isInteger(table.count) || table.count < 0 || !Array.isArray(capital) || !Array.isArray(equity) || capital.length !== table.count || equity.length !== table.count) throw new Error('Invalid equity table.');
      // The workspace uses the existing financial columns. Recreate legacy
      // rows only when an external reader explicitly asks for them.
      Object.defineProperty(data, 'equity', {enumerable: true, configurable: true, get() {
        const rows = Array.from({length: table.count}, (_, i) => [i, capital[i], equity[i]]);
        Object.defineProperty(data, 'equity', {value: rows, enumerable: true, configurable: true, writable: true});
        return rows;
      }});
    }
    return data;
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {decodeChartData};
  else root.decodeChartData = decodeChartData;
})(globalThis);
