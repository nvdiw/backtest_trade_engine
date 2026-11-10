"""Observer for the finite opportunity campaign; never starts optimizers."""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research import range_weighted_progress as observer

observer.P = ROOT / 'outputs/range_reversion/opportunity_control_20261026'
observer.base.P = observer.P
observer.base.V = ROOT / 'outputs/verification/range_opportunity_control_20261026'

if __name__ == '__main__':
    import json
    previous = 0.
    while True:
        state = observer.observe()
        if time.monotonic() - previous >= 55 or state['state'] in ('complete', 'failure_recorded'):
            print(json.dumps(state), flush=True)
            previous = time.monotonic()
        if state['state'] in ('complete', 'failure_recorded'):
            break
        time.sleep(15)
