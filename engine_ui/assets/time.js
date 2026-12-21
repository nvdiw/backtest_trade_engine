(function (root) {
  'use strict';
  function parseUTC(value) {
    if (value instanceof Date) return value;
    let text = String(value).trim().replace(' ', 'T').replace(/(\.\d{3})\d+/, '$1');
    if (!/(Z|[+-]\d{2}:\d{2})$/i.test(text)) text += text.includes('T') ? 'Z' : 'T00:00:00Z';
    return new Date(text);
  }
  function durationUTC(from, to) {
    const start = parseUTC(from), end = parseUTC(to);
    if (!(end > start)) return null;

    let months = (end.getUTCFullYear() - start.getUTCFullYear()) * 12 + end.getUTCMonth() - start.getUTCMonth();
    const anchor = new Date(start);
    const shiftMonths = count => {
      // Clamp dates such as January 31 to the last day of the target month.
      anchor.setUTCFullYear(start.getUTCFullYear(), start.getUTCMonth() + count + 1, 0);
      anchor.setUTCDate(Math.min(anchor.getUTCDate(), start.getUTCDate()));
    };
    shiftMonths(months);
    if (anchor > end) shiftMonths(--months);

    const minutes = Math.floor((end - anchor) / 60000);
    return {
      years: Math.floor(months / 12), months: months % 12, days: Math.floor(minutes / 1440),
      hours: Math.floor(minutes / 60) % 24, minutes: minutes % 60,
    };
  }
  const api = {
    parseUTC, durationUTC,
    dateInput: value => parseUTC(value).toISOString().slice(0,19),
    shortDate: value => value ? parseUTC(value).toISOString().slice(0,10) : '—'
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.DeskTime = api;
})(globalThis);
