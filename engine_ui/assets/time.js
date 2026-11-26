(function (root) {
  'use strict';
  function parseUTC(value) {
    if (value instanceof Date) return value;
    let text = String(value).trim().replace(' ', 'T').replace(/(\.\d{3})\d+/, '$1');
    if (!/(Z|[+-]\d{2}:\d{2})$/i.test(text)) text += text.includes('T') ? 'Z' : 'T00:00:00Z';
    return new Date(text);
  }
  const api = {
    parseUTC,
    dateInput: value => parseUTC(value).toISOString().slice(0,19),
    shortDate: value => value ? parseUTC(value).toISOString().slice(0,10) : '—'
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.DeskTime = api;
})(globalThis);
