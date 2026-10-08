/* Show startup progress and actionable errors instead of a silent empty shell. */
(function () {
  'use strict';
  const status = document.getElementById('chart-loading');
  function failed(error) {
    status.hidden = false; status.setAttribute('role', 'alert'); status.dataset.state = 'error';
    status.textContent = 'نمایش چارت انجام نشد. / Chart error: ' + (error?.message || String(error)) + '\nRefresh the page. The adjacent chart.png and chart.data.json also contain this run.';
  }
  window.addEventListener('error', event => failed(event.error || event.message));
  window.addEventListener('unhandledrejection', event => failed(event.reason));
  requestAnimationFrame(async () => {
    try {
      const source = document.getElementById('chart-data');
      const data = await decodeChartData(source.textContent, source.dataset.encoding || 'json');
      if (!Array.isArray(data.times) || !Array.isArray(data.panels) || !data.candles || !Array.isArray(data.events)) throw new Error('Missing candle, panel or execution data. Regenerate the chart with the strategy command.');
      source.textContent = ''; // Release the encoded input after decoding.
      startChartWorkspace(data);
      requestAnimationFrame(() => { if (status.dataset.state !== 'error') status.hidden = true; });
    } catch (error) { failed(error); }
  });
})();
