"""Golden equivalence checks for optimizations that must preserve exact results."""
import hashlib
import json
import unittest

import numpy as np

from optimizer_learning import ExtraTreesSurrogate
from pulse_features import entry_filter_reason
from pulse_strategy_config import build_strategy_config, side_value


class ExactSpeedTests(unittest.TestCase):
    def test_tree_structure_matches_pre_optimization_golden_models(self):
        # Captured from the original implementation before partition reuse.
        expected = {
            0: '590ea25af7b93a06f48e6b0f66893d063e6cfaf64c902f275847060a19438a38',
            7: '8ec2fc3a2ffacf619f9741c13d8da985abd3c2eeeaecee305feeddc81a8b7119',
            42: 'd663937be4f0581b9b8322c6bb209f04586f4c6a96ed319b0e61269b1f4a5812',
        }
        x = [[i % 2, i % 5, (i * 7) % 11] for i in range(100)]
        y = [float((i * 13) % 17) for i in range(100)]
        for seed, digest in expected.items():
            model = ExtraTreesSurrogate(n_trees=3, max_depth=6, min_leaf=2, seed=seed).fit(x, y)
            actual = hashlib.sha256(json.dumps(model.trees, separators=(',', ':')).encode()).hexdigest()
            self.assertEqual(actual, digest)

    def test_resolved_settings_keep_zero_override_and_inheritance(self):
        cfg = build_strategy_config({'min_close_location': .8, 'long_min_close_location': 0.0,
                                     'short_breakout_buffer_atr': .4})
        keys = [k[5:] for k in cfg.__dataclass_fields__ if k.startswith('long_') and k[5:] in cfg.__dataclass_fields__]
        arrays = [np.array([v]) for v in (110., 112., 100., 105., 115., 2.)]
        quality = {k: np.array([1.]) for k in ('efficiency', 'relative_volume', 'atr_expansion')}
        for side in ('long', 'short'):
            settings = {k: side_value(cfg, side, k) for k in keys}
            self.assertEqual(entry_filter_reason(cfg, side, 0, *arrays, quality),
                             entry_filter_reason(cfg, side, 0, *arrays, quality, settings=settings))
        self.assertEqual(side_value(cfg, 'long', 'min_close_location'), 0)
        self.assertEqual(side_value(cfg, 'short', 'min_close_location'), .8)


if __name__ == '__main__':
    unittest.main()
