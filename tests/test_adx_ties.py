"""ADX must treat equal tick movements equally in PEPE and 1000PEPE units."""
from decimal import Decimal
import unittest
import numpy as np

from indicators import Indicator, adx_wilder
from tests.test_indicators import legacy_adx


def decimal_adx(high,low,close,period):
    alpha=Decimal(1)/Decimal(period);last_tr=last_plus=last_minus=last_adx=None
    output=[float('nan')]
    for i in range(1,len(close)):
        tr=max(high[i]-low[i],abs(high[i]-close[i-1]),abs(low[i]-close[i-1]))
        up=high[i]-high[i-1];down=low[i-1]-low[i]
        plus=up if up>down and up>0 else Decimal(0)
        minus=down if down>up and down>0 else Decimal(0)
        if last_tr is None:last_tr,last_plus,last_minus=tr,plus,minus
        else:
            last_tr=(1-alpha)*last_tr+alpha*tr
            last_plus=(1-alpha)*last_plus+alpha*plus
            last_minus=(1-alpha)*last_minus+alpha*minus
        # TR cancels from the DX directional ratio.
        total=last_plus+last_minus
        dx=100*abs(last_plus-last_minus)/total if total else Decimal(0)
        last_adx=dx if last_adx is None else (1-alpha)*last_adx+alpha*dx
        output.append(float(last_adx))
    return output


class ADXTickTieTests(unittest.TestCase):
    def test_wilder_seed_and_direction_on_flat_symmetric_and_rising_quotes(self):
        periods = 3
        steps = np.arange(10)
        for high, low, expected in (
                (np.ones(10), np.ones(10), 0.),
                ((1432 + 2 * steps) * 1e-8, (1421 - 2 * steps) * 1e-8, 0.),
                ((1432 + 3 * steps) * 1e-8, (1421 - 2 * steps) * 1e-8, 100.)):
            result = adx_wilder(high, low, (high + low) / 2, periods)
            self.assertTrue(np.isnan(result[:5]).all())
            np.testing.assert_allclose(result[5:], expected)

    def fixture(self):
        tick=Decimal('0.00000001');high=[Decimal('0.00001432')];low=[Decimal('0.00001421')]
        for i in range(1,80):
            up,down=((2,2) if i%3==0 else (3,1) if i%3==1 else (1,3))
            high.append(high[-1]+up*tick);low.append(low[-1]-down*tick)
        close=[(h+l)/2 for h,l in zip(high,low)]
        return high,low,close

    def test_equal_outside_moves_have_zero_directional_strength_at_all_scales(self):
        high=np.array([.00001432,.00001434,.00001436,.00001438])
        low=np.array([.00001421,.00001419,.00001417,.00001415]);close=(high+low)/2
        for factor in (1e-6,1.,1000.,1e9):
            actual=Indicator(close*factor).get_ADX(high*factor,low*factor,close*factor,3)
            np.testing.assert_allclose(actual[1:],0,atol=0,err_msg=str(factor))

    def test_quantized_market_matches_decimal_oracle_and_is_scale_invariant(self):
        high,low,close=self.fixture();expected=decimal_adx(high,low,close,7)
        high,low,close=(np.array([float(x) for x in values]) for values in (high,low,close))
        for factor in (1e-6,1.,1000.,1e9):
            actual=Indicator(close*factor).get_ADX(high*factor,low*factor,close*factor,7)
            np.testing.assert_allclose(actual,expected,rtol=1e-10,atol=1e-10,equal_nan=True,err_msg=str(factor))

    def test_one_tick_direction_difference_is_preserved(self):
        high=np.array([.00001432,.00001435,.00001438,.00001441])
        low=np.array([.00001421,.00001419,.00001417,.00001415]);close=(high+low)/2
        for factor in (1e-6,1.,1000.,1e9):
            actual=Indicator(close*factor).get_ADX(high*factor,low*factor,close*factor,3)
            np.testing.assert_allclose(actual[1:],100,rtol=1e-12,atol=1e-12)

    def test_legacy_mode_keeps_historical_float_tie_decisions(self):
        high,low,close=self.fixture()
        high,low,close=(np.array([float(x) for x in values])*1000 for values in (high,low,close))
        expected=legacy_adx(high,low,close,7)
        actual=Indicator(close,legacy_rounding=True).get_ADX(high,low,close,7)
        np.testing.assert_allclose(actual,expected,rtol=0,atol=0,equal_nan=True)
