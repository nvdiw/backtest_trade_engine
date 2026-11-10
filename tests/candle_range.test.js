const {test}=require('node:test');
const assert=require('node:assert/strict');
const {analyzeRange,validDate}=require('../candle_ui/compute.js');
test('range input rejects nonexistent, reversed, unavailable and empty dates',()=>{
  assert.equal(validDate('2024-02-29'),true);
  assert.equal(validDate('2025-02-29'),false);
  const base={raw_candles:{rows:[['2025-01-01T00:00:00+00:00'],['2025-01-03T00:00:00+00:00']]}};
  assert.throws(()=>analyzeRange(base,'2025-01-03','2025-01-01'),/شروع/);
  assert.throws(()=>analyzeRange(base,'2024-12-31','2025-01-03'),/موجود/);
  assert.throws(()=>analyzeRange(base,'2025-01-02','2025-01-02'),/هیچ کندل/);
  assert.throws(()=>analyzeRange(base,'2025-02-30','2025-03-01'),/معتبر/);
});
