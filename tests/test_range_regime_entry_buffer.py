"""The optional confidence buffer only tightens existing causal range entry."""
import unittest

from strategies.range_reversion import strategy as plugin
from strategies.range_reversion.config import build_strategy_config


class RangeEntryBufferTests(unittest.TestCase):
    def test_buffer_requires_existing_regime_and_limits_confidence(self):
        with self.assertRaises(ValueError):
            build_strategy_config({'regime_entry_buffer': 5.})
        with self.assertRaises(ValueError):
            build_strategy_config({'use_regime_policy': True, 'regime_entry_buffer': 41.})

        cfg=build_strategy_config({'use_rejection_entry':True,'use_rejection_structure':True,
            'use_regime_policy':True,
            'regime_enter_threshold':60.,'regime_exit_threshold':30.,
            'regime_entry_buffer':10.})

        class Stub:
            def __init__(self, confidence):
                self.cfg=cfg
                self.regime_masks={'long':[True], 'short':[True]}
                self.f={'range_confidence':[confidence]}
            def rejection_signal(self, i, side):
                return (side,'accepted',{})

        below=Stub(69.999)
        accepted=Stub(70.)
        self.assertIsNone(plugin.RangeReversionStrategy.signal_for_side(below,0,'long'))
        self.assertEqual(plugin.RangeReversionStrategy.signal_for_side(accepted,0,'long')[1],'accepted')

    def test_zero_buffer_preserves_legacy_regime_gate(self):
        cfg=build_strategy_config({'use_rejection_entry':True,'use_rejection_structure':True,
            'use_regime_policy':True,
            'regime_enter_threshold':60.,'regime_exit_threshold':30.,
            'regime_entry_buffer':0.})
        class Stub:
            def __init__(self):
                self.cfg=cfg;self.regime_masks={'long':[True],'short':[True]};self.f={'range_confidence':[60.]}
            def rejection_signal(self,i,side):return (side,'accepted',{})
        self.assertEqual(plugin.RangeReversionStrategy.signal_for_side(Stub(),0,'long')[1],'accepted')


if __name__=='__main__':
    unittest.main()
