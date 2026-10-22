"""Range entry/exit and stop intent; shared engine owns sizing and settlement."""
from pathlib import Path
import math

from strategies._shared.backtest import prepare_research_backtest, indicator_warmup
from strategies._shared.lifecycle import ResearchStrategy
from strategy_workspace import output_session
from strategies.range_reversion.config import (
    build_strategy_config, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES,
)

IDENTIFIER = 'strategies.range_reversion.strategy:run'
OUTPUT_SLUG = 'range_reversion'
DISPLAY_NAME = 'Range Reversion'
DATA_FILE = Path(__file__).resolve().parents[2] / 'data_candle/btc_15m_data_2018_to_2026.csv'
TIMEFRAME = '15m'


class RangeReversionStrategy(ResearchStrategy):
    def box_stop_reference(self, i, side):
        buffer = self.cfg.box_stop_buffer_atr*self.value('atr', i)
        return (self.value('range_lower', i)-buffer if side == 'long'
                else self.value('range_upper', i)+buffer)

    def on_start(self, features):
        super().on_start(features)
        self.entry_midpoint = None
        if self.cfg.use_oscillator_entry:
            from strategies.range_reversion.features import prepare_oscillator_features
            self.f.update(prepare_oscillator_features(self.market, self.cfg))
            half_width = (self.f['bb_upper']-self.f['bb_middle'])*self.cfg.entry_band_fraction
            self.f.update(entry_lower=self.f['bb_middle']-half_width,
                          entry_upper=self.f['bb_middle']+half_width)
        if self.cfg.use_box_entry:
            from strategies.range_reversion.features import prepare_box_features
            self.f.update(prepare_box_features(self.market, self.cfg.box_period))
        if self.cfg.use_daily_range_filter:
            from strategies.range_reversion.features import prepare_daily_regime_features
            self.f.update(prepare_daily_regime_features(self.market, self.cfg.daily_adx_period,
                                                       self.cfg.daily_efficiency_period))

    def box_signal(self, i, side):
        if not self.ready(i, ('atr', 'range_upper', 'range_lower', 'range_middle', 'range_efficiency')):
            return None
        cfg = self.cfg
        lower, upper, middle, atr = (self.value(key, i) for key in
                                     ('range_lower', 'range_upper', 'range_middle', 'atr'))
        width = upper-lower
        if width < cfg.min_box_width_atr*atr or self.value('range_efficiency', i) > cfg.max_box_efficiency:
            return None
        close, opening = self.market['close_prices'][i], self.market['open_prices'][i]
        if side == 'long':
            edge = lower + cfg.box_edge_fraction*width
            confirmed = (lower-cfg.max_box_overshoot_atr*atr <= self.market['low_prices'][i] <= edge
                         and edge < close < middle and close > opening)
        else:
            edge = upper - cfg.box_edge_fraction*width
            confirmed = (edge <= self.market['high_prices'][i] <= upper+cfg.max_box_overshoot_atr*atr
                         and middle < close < edge and close < opening)
        distance = abs(middle-close)
        stop_distance = (abs(close-self.box_stop_reference(i, side)) if cfg.use_box_stop
                         else atr*cfg.stop_atr_mult)
        reward_r = distance/stop_distance
        if (not confirmed or distance/close*100 < cfg.min_target_percent
                or (cfg.use_reward_filter and reward_r < cfg.min_reward_r)):
            return None
        checks = dict(range_lower=lower, range_upper=upper,
            range_middle=middle, range_efficiency=self.value('range_efficiency', i),
            reward_r=reward_r, target_distance_percent=distance/close*100)
        if cfg.use_box_stop:
            checks.update(range_stop_reference=self.box_stop_reference(i, side),
                          signal_stop_distance=stop_distance)
        return side, 'box_edge_rejection', checks

    def signal_for_side(self, i, side):
        if self.cfg.use_daily_range_filter:
            if (not self.ready(i, ('daily_adx', 'daily_efficiency'))
                    or self.value('daily_adx', i) > self.cfg.daily_max_adx
                    or self.value('daily_efficiency', i) > self.cfg.daily_max_efficiency):
                return None
        if self.cfg.use_oscillator_entry:
            return self.oscillator_signal(i, side)
        if self.cfg.use_box_entry:
            return self.box_signal(i, side)
        if not self.ready(i, ('atr', 'bb_lower', 'bb_upper', 'bb_middle'), side):
            return None
        close = self.market['close_prices']
        inside = self.value('bb_lower', i) <= close[i] <= self.value('bb_upper', i)
        returned = (close[i - 1] < self.value('bb_lower', i - 1) if side == 'long'
                    else close[i - 1] > self.value('bb_upper', i - 1))
        # A re-entry that already crossed the mean has no remaining target.
        target_ahead = (close[i] < self.value('bb_middle', i) if side == 'long'
                        else close[i] > self.value('bb_middle', i))
        if not (inside and returned and target_ahead):
            return None
        cfg = self.cfg
        checks = {'prior_close_outside_band': True, 'close_returned_inside': True,
                  'middle_band_ahead': True}
        if cfg.use_range_filter:
            if i < cfg.slope_lookback or not self.ready(i, ('adx',)):
                return None
            old_middle = self.value('bb_middle', i - cfg.slope_lookback)
            drift = abs(self.value('bb_middle', i) - old_middle) / self.value('atr', i)
            adx = self.value('adx', i)
            if not math.isfinite(drift) or adx > cfg.max_adx or drift > cfg.max_mean_drift_atr:
                return None
            checks.update(adx=adx, mean_drift_atr=drift, range_filter=True)
        if cfg.use_reward_filter:
            reward_r = abs(self.value('bb_middle', i) - close[i]) / (self.value('atr', i) * cfg.stop_atr_mult)
            if reward_r < cfg.min_reward_r:
                return None
            checks.update(reward_r=reward_r, min_reward_r=cfg.min_reward_r)
        return side, 'range_reentry', checks

    def oscillator_signal(self, i, side):
        keys = ('atr', 'bb_middle', 'entry_lower', 'entry_upper', 'stoch_k', 'stoch_d')
        if not self.ready(i, keys):
            return None
        cfg = self.cfg
        if cfg.use_chop_filter and (not self.ready(i, ('choppiness',))
                or self.value('choppiness', i) < cfg.min_choppiness):
            return None
        k, d, pk, pd = (self.value(key, bar) for key, bar in
                       (('stoch_k', i), ('stoch_d', i), ('stoch_k', i-1), ('stoch_d', i-1)))
        close = self.market['close_prices'][i]
        middle = self.value('bb_middle', i)
        if side == 'long':
            reversal = pk <= pd and k > d and min(pk, k) <= cfg.stoch_extreme
            located = close <= self.value('entry_lower', i)
            reward = middle-close
        else:
            reversal = pk >= pd and k < d and max(pk, k) >= 100-cfg.stoch_extreme
            located = close >= self.value('entry_upper', i)
            reward = close-middle
        reward_r = reward/(self.value('atr', i)*cfg.stop_atr_mult)
        if (not reversal or not located or reward/close*100 < cfg.min_target_percent
                or (cfg.use_reward_filter and reward_r < cfg.min_reward_r)):
            return None
        return side, 'stochastic_range_turn', dict(stoch_k=k, stoch_d=d,
            choppiness=self.value('choppiness', i), choppiness_filter=cfg.use_chop_filter,
            reward_r=reward_r, target_distance_percent=reward/close*100)

    def customize_chart_spec(self, spec):
        """Strategy-owned visuals through the generic ChartSpec contract."""
        from dataclasses import replace
        import numpy as np
        from chart_contract import ChartPanel
        panels, overlays = list(spec.panels), dict(spec.overlays)
        size = len(self.market['close_prices'])
        if self.cfg.use_oscillator_entry:
            overlays.update({key: self.f[key] for key in ('entry_lower', 'entry_upper')})
            panels.append(ChartPanel('Stochastic K / D', {
                'stoch_k': self.f['stoch_k'], 'stoch_d': self.f['stoch_d'],
                'oversold': np.full(size, self.cfg.stoch_extreme),
                'overbought': np.full(size, 100-self.cfg.stoch_extreme)}, (0, 100)))
            panels.append(ChartPanel('Choppiness' + (' (filter)' if self.cfg.use_chop_filter else ' (diagnostic)'), {
                'choppiness': self.f['choppiness'],
                'chop_floor': np.full(size, self.cfg.min_choppiness)}, (0, 100)))
        if self.cfg.use_box_entry:
            overlays['range_middle'] = self.f['range_middle']
            panels.append(ChartPanel('Box efficiency', {'range_efficiency': self.f['range_efficiency']}, (0, 1)))
        if self.cfg.use_daily_range_filter:
            panels.append(ChartPanel('Previous completed day: ADX / efficiency x100', {
                'daily_adx': self.f['daily_adx'], 'daily_efficiency_x100': self.f['daily_efficiency']*100}, (0, 100)))
        return replace(spec, overlays=overlays, panels=tuple(panels))

    def on_open(self, context):
        order = self.pending
        if (self.cfg.use_box_entry or self.cfg.use_oscillator_entry) and order and order['action'] == 'open':
            target = order['signal']['range_middle' if self.cfg.use_box_entry else 'bb_middle']
            opening = self.market['open_prices'][context.index]
            direction = 1 if order['side'] == 'long' else -1
            if self.cfg.use_oscillator_entry:
                opening *= 1+direction*self.cfg.slippage_rate
            if self.cfg.use_box_stop:
                order['distance'] = direction*(opening-order['checks']['range_stop_reference'])
                if order['distance'] <= 0:
                    self.pending = None
                    self.diagnostics['entry_gap_beyond_range_stop'] += 1
                    return
            distance = direction*(target-opening)
            if (distance <= 0 or distance/opening*100 < self.cfg.min_target_percent
                    or (self.cfg.use_reward_filter and distance < order['distance']*self.cfg.min_reward_r)):
                self.pending = None
                self.diagnostics['entry_gap_canceled'] += 1
                return
        yield from super().on_open(context)
        if (self.cfg.use_box_entry and order and order['action'] == 'open'
                and self.position is not None and self.position.entry_index == context.index):
            self.entry_midpoint = order['signal']['range_middle']

    def on_candle(self, context):
        yield from super().on_candle(context)
        if (self.cfg.use_box_entry and self.cfg.use_box_stop and self.pending
                and self.pending['action'] == 'open'):
            # Signal risk geometry only. RiskOrder/engine determine quantity,
            # fills, leverage, fees and every account/position ledger change.
            self.pending['distance'] = self.pending['checks']['signal_stop_distance']

    def exit_reason(self, i, position):
        close = self.market['close_prices'][i]
        middle = self.entry_midpoint if self.cfg.use_box_entry else self.value('bb_middle', i)
        if middle is None:
            return None
        if ((position.side == 'long' and close >= middle)
                or (position.side == 'short' and close <= middle)):
            return 'box_midpoint_exit' if self.cfg.use_box_entry else 'middle_band_exit'


create_strategy = RangeReversionStrategy
required_indicator_warmup = indicator_warmup


def is_valid_candidate(params):
    try:
        build_strategy_config(params)
        return True
    except (TypeError, ValueError):
        return False


def prepare_backtest(config, start=0, end='latest', **options):
    return prepare_research_backtest(__name__, config, start, end, **options)


@output_session
def run(tune=None, start=0, end='latest', **options):
    cfg = build_strategy_config(tune)
    return prepare_backtest(cfg, start, end, **options).run(create_strategy(cfg))
