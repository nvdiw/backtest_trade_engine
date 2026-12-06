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
        self.reversion_peak = 0.0
        self.reversion_peak_entry = None
        self.consecutive_losses = 0
        self.last_exit_score = {}
        self.guard_position_key, self.guard_peak, self.guard_armed = None, 0., False
        if self.cfg.use_rejection_entry:
            import numpy as np
            from strategies.range_reversion.features import prepare_rejection_features
            new = prepare_rejection_features(self.market, self.cfg)
            change = new.pop('rejection_mean_change')
            new['rejection_drift_atr'] = np.divide(change, self.f['atr'],
                out=np.full(len(change), np.nan), where=self.f['atr'] > 0)
            self.f.update(new)
            self.mean_target_line = np.full(len(change), np.nan) if self.record else None
            self.profit_lock_line = np.full(len(change), np.nan) if self.record else None
            self.extended_target_line = np.full(len(change), np.nan) if self.record else None
            self.exit_score_line = np.full(len(change), np.nan) if self.record else None
            self.guard_floor_line = np.full(len(change), np.nan) if self.record and self.cfg.use_exit_guard else None
            self.guard_progress_line = np.full(len(change), np.nan) if self.record and self.cfg.use_exit_guard else None
            if self.cfg.use_regime_policy:
                from strategies.range_reversion.policy import prepare_regime
                prepare_regime(self)
            self.prepare_rejection_masks()
            if self.cfg.use_entry_guard:
                from strategies.range_reversion.guards import prepare_entry_guard
                prepare_entry_guard(self)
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
        if self.cfg.use_regime_policy and not self.regime_masks[side][i]:
            return None
        if (self.cfg.use_regime_policy and self.cfg.regime_entry_buffer > 0
                and self.f['range_confidence'][i] < min(100., self.cfg.regime_enter_threshold + self.cfg.regime_entry_buffer)):
            return None
        if self.cfg.use_daily_range_filter:
            if (not self.ready(i, ('daily_adx', 'daily_efficiency'))
                    or self.value('daily_adx', i) > self.cfg.daily_max_adx
                    or self.value('daily_efficiency', i) > self.cfg.daily_max_efficiency):
                return None
        if self.cfg.use_rejection_entry:
            return self.rejection_signal(i, side)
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

    def projected_cost_hurdle(self):
        """Price-space entry hurdle only; the engine still settles every cost."""
        cfg = self.cfg
        round_trip = 2*(cfg.fee_rate+cfg.slippage_rate)
        holding_proxy = cfg.funding_rate_per_8h*cfg.max_hold_bars/32
        return (round_trip+holding_proxy)*100*cfg.rejection_cost_multiple

    def rejection_stop_reference(self, i, side):
        buffer = self.cfg.rejection_stop_buffer_atr*self.value('atr', i)
        return (self.value('rejection_structure_low', i)-buffer if side == 'long'
                else self.value('rejection_structure_high', i)+buffer)

    def prepare_rejection_masks(self):
        """Causal per-bar eligibility; leave the scalar checks as the reference.

        Every operation uses only the same bar or a previous bar. Preparing the
        masks once avoids repeating indicator readiness loops on every candle.
        Actual decisions and all execution still follow the public lifecycle.
        """
        import numpy as np
        cfg, f, market = self.cfg, self.f, self.market
        names = ('atr', 'adx', 'rejection_mean', 'rejection_upper', 'rejection_lower',
                 'rejection_efficiency', 'rejection_rsi', 'rejection_drift_atr')
        if cfg.use_rejection_structure:
            names += ('rejection_structure_low', 'rejection_structure_high', 'rejection_width_growth')
        size = len(market['close_prices'])
        ready = np.ones(size, dtype=bool)
        for name in names:
            finite = np.isfinite(f[name])
            ready &= finite & np.roll(finite, 1)
        if size:
            ready[0] = False
        ready &= ((f['atr'] > 0) & (f['adx'] <= cfg.max_adx)
            & (f['rejection_efficiency'] <= cfg.rejection_max_efficiency)
            & (np.abs(f['rejection_drift_atr']) <= cfg.max_mean_drift_atr))
        opening, high, low, close = (market[name+'_prices'] for name in ('open', 'high', 'low', 'close'))
        previous, prior_rsi = np.roll(close, 1), np.roll(f['rejection_rsi'], 1)
        middle, upper, lower = (f[name] for name in ('rejection_mean', 'rejection_upper', 'rejection_lower'))
        rsi, width = f['rejection_rsi'], high-low
        close_up = np.divide(close-low, width, out=np.zeros(size), where=width > 0)
        close_down = np.divide(high-close, width, out=np.zeros(size), where=width > 0)
        long = ((low <= lower) | (previous <= np.roll(lower, 1))) & (close > opening) & (close > previous)
        long &= (close >= lower) & (close_up >= cfg.rejection_close_fraction)
        long &= (np.minimum(rsi, prior_rsi) <= cfg.rejection_rsi_limit) & (rsi > prior_rsi)
        short = ((high >= upper) | (previous >= np.roll(upper, 1))) & (close < opening) & (close < previous)
        short &= (close <= upper) & (close_down >= cfg.rejection_close_fraction)
        short &= (np.maximum(rsi, prior_rsi) >= 100-cfg.rejection_rsi_limit) & (rsi < prior_rsi)
        if cfg.use_entry_score:
            from strategies.range_reversion.policy import entry_vectors
            long,short=entry_vectors(self,ready)
        elif cfg.rejection_require_followthrough:
            fraction = cfg.rejection_followthrough_fraction
            prior_high, prior_low = np.roll(high, 1), np.roll(low, 1)
            long_level = prior_high if fraction == 1. else previous+fraction*(prior_high-previous)
            short_level = prior_low if fraction == 1. else previous+fraction*(prior_low-previous)
            buffer = cfg.rejection_followthrough_atr*np.roll(f['atr'], 1)
            self.followthrough_levels = dict(long=long_level+buffer, short=short_level-buffer)
            long = np.roll(ready & long, 1) & (close > self.followthrough_levels['long']) & (close > opening)
            short = np.roll(ready & short, 1) & (close < self.followthrough_levels['short']) & (close < opening)
            if size:
                long[0] = short[0] = False
        hurdle = max(cfg.min_target_percent, self.projected_cost_hurdle())
        with np.errstate(divide='ignore', invalid='ignore'):
            reward = middle-close
            long_distance = short_distance = f['atr']*cfg.stop_atr_mult
            long_reward, short_reward = reward, -reward
            if cfg.use_rejection_structure:
                ready &= f['rejection_width_growth'] <= cfg.rejection_width_growth_limit
                long_distance = close-(f['rejection_structure_low']-cfg.rejection_stop_buffer_atr*f['atr'])
                short_distance = f['rejection_structure_high']+cfg.rejection_stop_buffer_atr*f['atr']-close
                cap = f['atr']*cfg.stop_atr_mult
                long &= (long_distance > 0) & (long_distance <= cap)
                short &= (short_distance > 0) & (short_distance <= cap)
                if cfg.take_profit_r:
                    long_reward = np.minimum(reward, long_distance*cfg.take_profit_r)
                    short_reward = np.minimum(-reward, short_distance*cfg.take_profit_r)
            long &= long_reward/close*100 >= hurdle
            short &= short_reward/close*100 >= hurdle
            if cfg.use_reward_filter:
                floor = cfg.rejection_reward_floor_atr*f['atr'] if cfg.use_rejection_structure else 0.
                long &= reward/np.maximum(long_distance, floor) >= cfg.min_reward_r
                short &= -reward/np.maximum(short_distance, floor) >= cfg.min_reward_r
        self.rejection_masks = {'long': ready & (width > 0) & long,
                                'short': ready & (width > 0) & short}

    def rejection_signal(self, i, side):
        masks = getattr(self, 'rejection_masks', None)
        if masks is not None and not masks[side][i]:
            return None
        names = ('atr', 'adx', 'rejection_mean', 'rejection_upper', 'rejection_lower',
                 'rejection_efficiency', 'rejection_rsi', 'rejection_drift_atr')
        if self.cfg.use_rejection_structure:
            names += ('rejection_structure_low', 'rejection_structure_high', 'rejection_width_growth')
        if not self.ready(i, names):
            return None
        cfg = self.cfg
        efficiency, drift, rsi = (self.value(key, i) for key in
            ('rejection_efficiency', 'rejection_drift_atr', 'rejection_rsi'))
        if (efficiency > cfg.rejection_max_efficiency or abs(drift) > cfg.max_mean_drift_atr
                or self.value('adx', i) > cfg.max_adx):
            return None
        opening, high, low, close = (self.market[key+'_prices'][i] for key in ('open', 'high', 'low', 'close'))
        prior_close = self.market['close_prices'][i-1]
        prior_rsi = self.value('rejection_rsi', i-1)
        middle, upper, lower = (self.value(key, i) for key in ('rejection_mean', 'rejection_upper', 'rejection_lower'))
        candle_range = high-low
        if candle_range <= 0:
            return None
        if side == 'long':
            touched = low <= lower or prior_close <= self.value('rejection_lower', i-1)
            confirmed = (close > opening and close > prior_close and close >= lower
                         and (close-low)/candle_range >= cfg.rejection_close_fraction
                         and min(rsi, prior_rsi) <= cfg.rejection_rsi_limit and rsi > prior_rsi)
            reward = middle-close
        else:
            touched = high >= upper or prior_close >= self.value('rejection_upper', i-1)
            confirmed = (close < opening and close < prior_close and close <= upper
                         and (high-close)/candle_range >= cfg.rejection_close_fraction
                         and max(rsi, prior_rsi) >= 100-cfg.rejection_rsi_limit and rsi < prior_rsi)
            reward = close-middle
        score_checks = {}
        if cfg.use_entry_score:
            from strategies.range_reversion.policy import entry_scalar
            valid,score,votes=entry_scalar(self,i,side)
            touched,confirmed=valid,valid
            score_checks=dict(entry_score=score,entry_score_threshold=cfg.entry_score_threshold,
                              entry_votes=votes)
        elif cfg.rejection_require_followthrough:
            # The previous completed candle must satisfy the original rejection
            # pattern. Confirmation is today's closed break of its high/low.
            if i < 2 or not self.ready(i-1, names):
                return None
            touched, confirmed = self.rejection_followthrough(i, side)
        distance_percent = reward/close*100
        stop_distance = self.value('atr', i)*cfg.stop_atr_mult
        economic_reward = reward
        if cfg.use_rejection_structure:
            stop_reference = self.rejection_stop_reference(i, side)
            stop_distance = (1 if side == 'long' else -1)*(close-stop_reference)
            if (stop_distance <= 0 or stop_distance > self.value('atr', i)*cfg.stop_atr_mult
                    or self.value('rejection_width_growth', i) > cfg.rejection_width_growth_limit):
                return None
            if cfg.take_profit_r:
                economic_reward = min(reward, stop_distance*cfg.take_profit_r)
        reward_r = reward/stop_distance
        entry_reward_r = reward/max(stop_distance, cfg.rejection_reward_floor_atr*self.value('atr',i)) if cfg.use_rejection_structure else reward_r
        hurdle = max(cfg.min_target_percent, self.projected_cost_hurdle())
        if (not touched or not confirmed or economic_reward/close*100 < hurdle
                or (cfg.use_reward_filter and entry_reward_r < cfg.min_reward_r)):
            return None
        checks = dict(rejection_efficiency=efficiency,
            rejection_drift_atr=drift, rejection_rsi=rsi, frozen_reversion_mean=middle,
            reward_r=reward_r, target_distance_percent=distance_percent, required_target_percent=hurdle)
        checks.update(score_checks)
        if cfg.use_entry_guard:
            from strategies.range_reversion.guards import entry_guard_scalar
            allowed, guard_checks = entry_guard_scalar(self, i, side)
            if not allowed:
                return None
            checks.update(guard_checks)
        if cfg.use_regime_policy:
            checks.update(range_confidence=self.value('range_confidence',i),
                market_mode='range' if self.f['range_state'][i]>0 else 'aligned_trend_pullback')
        if cfg.use_rejection_structure:
            checks.update(structure_stop_reference=stop_reference, signal_stop_distance=stop_distance,
                signal_atr=self.value('atr', i), rejection_width_growth=self.value('rejection_width_growth', i),
                economic_target_distance_percent=economic_reward/close*100)
            checks['entry_reward_r'] = entry_reward_r
        if cfg.rejection_require_followthrough:
            checks.update(followthrough_confirmed=(close>self.followthrough_level(i,side) if side=='long'
                                                   else close<self.followthrough_level(i,side)), setup_bar=i-1,
                          followthrough_level=self.followthrough_level(i, side))
        return side, 'confirmed_band_rejection', checks

    def followthrough_level(self, i, side):
        """Known previous completed candle; no current-bar extrema."""
        j, direction = i-1, 1 if side == 'long' else -1
        extreme = self.market['high_prices' if side == 'long' else 'low_prices'][j]
        previous = self.market['close_prices'][j]
        fraction = self.cfg.rejection_followthrough_fraction
        level = extreme if fraction == 1. else previous+fraction*(extreme-previous)
        return level+direction*self.cfg.rejection_followthrough_atr*self.value('atr', j)

    def rejection_followthrough(self, i, side):
        j = i-1
        if (self.value('adx',j)>self.cfg.max_adx
                or self.value('rejection_efficiency',j)>self.cfg.rejection_max_efficiency
                or abs(self.value('rejection_drift_atr',j))>self.cfg.max_mean_drift_atr):
            return False,False
        opening,high,low,close = (self.market[key+'_prices'][j] for key in ('open','high','low','close'))
        width = high-low
        if width <= 0:
            return False,False
        previous = self.market['close_prices'][j-1]
        rsi,prior_rsi = self.value('rejection_rsi',j),self.value('rejection_rsi',j-1)
        now,now_open = self.market['close_prices'][i],self.market['open_prices'][i]
        if side=='long':
            touched = low<=self.value('rejection_lower',j) or previous<=self.value('rejection_lower',j-1)
            setup = (close>opening and close>previous and close>=self.value('rejection_lower',j)
                and (close-low)/width>=self.cfg.rejection_close_fraction
                and min(rsi,prior_rsi)<=self.cfg.rejection_rsi_limit and rsi>prior_rsi)
            return touched,setup and now>self.followthrough_level(i, side) and now>now_open
        touched = high>=self.value('rejection_upper',j) or previous>=self.value('rejection_upper',j-1)
        setup = (close<opening and close<previous and close<=self.value('rejection_upper',j)
            and (high-close)/width>=self.cfg.rejection_close_fraction
            and max(rsi,prior_rsi)>=100-self.cfg.rejection_rsi_limit and rsi<prior_rsi)
        return touched,setup and now<self.followthrough_level(i, side) and now<now_open

    def customize_chart_spec(self, spec):
        """Strategy-owned visuals through the generic ChartSpec contract."""
        from dataclasses import replace
        import numpy as np
        from chart_contract import ChartPanel
        panels, overlays = list(spec.panels), dict(spec.overlays)
        size = len(self.market['close_prices'])
        if self.cfg.use_rejection_entry:
            panels = [replace(panel, series={**panel.series,
                'rejection_adx_ceiling': np.full(size, self.cfg.max_adx)})
                if 'adx' in panel.series else panel for panel in panels]
            overlays.update({key: self.f[key] for key in ('rejection_mean', 'rejection_upper', 'rejection_lower')})
            overlays['frozen_reversion_target'] = self.mean_target_line
            if self.cfg.rejection_exit_extension != 1:
                overlays['frozen_extended_reversion_target'] = self.extended_target_line
            if self.cfg.rejection_profit_lock:
                overlays['reversion_profit_lock_level'] = self.profit_lock_line
            if self.cfg.use_exit_guard:
                overlays['armed_reversion_guard_floor'] = self.guard_floor_line
                panels.append(ChartPanel('Closed-price progress toward frozen mean', {
                    'exit_guard_peak_progress_percent': self.guard_progress_line,
                    'exit_guard_activation_percent': np.full(size, self.cfg.exit_guard_activation*100)}))
            if self.cfg.use_entry_guard:
                panels.append(ChartPanel('Confirmation travel / prior ATR', {
                    'entry_guard_long_confirmation_atr': self.f['entry_guard_long_confirmation_atr'],
                    'entry_guard_short_confirmation_atr': self.f['entry_guard_short_confirmation_atr'],
                    'entry_guard_confirmation_limit': np.full(size, self.cfg.entry_guard_max_confirmation_atr)}))
            if self.cfg.rejection_require_followthrough:
                for side, level in self.followthrough_levels.items():
                    overlays['rejection_'+side+'_confirmation'] = np.where(self.rejection_masks[side], level, np.nan)
            panels.append(ChartPanel('Rejection RSI', {
                'rejection_rsi': self.f['rejection_rsi'],
                'long_rsi_ceiling': np.full(size, self.cfg.rejection_rsi_limit),
                'short_rsi_floor': np.full(size, 100-self.cfg.rejection_rsi_limit)}, (0, 100)))
            panels.append(ChartPanel('Prior price efficiency', {
                'rejection_efficiency': self.f['rejection_efficiency'],
                'entry_efficiency_ceiling': np.full(size, self.cfg.rejection_max_efficiency),
                'escape_efficiency': np.full(size, self.cfg.rejection_escape_efficiency)}, (0, 1)))
            panels.append(ChartPanel('Prior mean drift / ATR', {
                'rejection_drift_atr': self.f['rejection_drift_atr'],
                'drift_ceiling': np.full(size, self.cfg.max_mean_drift_atr),
                'drift_floor': np.full(size, -self.cfg.max_mean_drift_atr)}))
            if self.cfg.use_rejection_structure:
                panels.append(ChartPanel('Prior Bollinger width / earlier width', {
                    'rejection_width_growth': self.f['rejection_width_growth'],
                    'width_growth_ceiling': np.full(size, self.cfg.rejection_width_growth_limit)}))
                for side, key in (('long', 'rejection_structure_low'), ('short', 'rejection_structure_high')):
                    sign = -1 if side == 'long' else 1
                    reference = self.f[key]+sign*self.cfg.rejection_stop_buffer_atr*self.f['atr']
                    overlays['rejection_'+side+'_invalidation'] = np.where(self.rejection_masks[side], reference, np.nan)
            if self.cfg.use_entry_score:
                panels.append(ChartPanel('Weighted entry score', {
                    'entry_score_long':self.f['entry_score_long'],
                    'entry_score_short':self.f['entry_score_short'],
                    'entry_threshold':np.full(size,self.cfg.entry_score_threshold)},(0,100)))
            if self.cfg.use_exit_score:
                panels.append(ChartPanel('Weighted exit score', {
                    'exit_score':self.exit_score_line,
                    'exit_threshold':np.full(size,self.cfg.exit_score_threshold)},(0,100)))
            if self.cfg.use_regime_policy:
                panels.append(ChartPanel('Causal range state', {
                    'range_confidence':self.f['range_confidence'],
                    'range_state':self.f['range_state'],
                    'regime_quarantine':self.f['regime_quarantine'],
                    'regime_enter_threshold':np.full(size,self.cfg.regime_enter_threshold),
                    'regime_entry_threshold':np.full(size,min(100.,self.cfg.regime_enter_threshold+self.cfg.regime_entry_buffer)),
                    'regime_exit_threshold':np.full(size,self.cfg.regime_exit_threshold)},(0,100)))
            if self.cfg.use_adaptive_rejection_location:
                panels.append(ChartPanel('Confidence-adaptive band fraction', {
                    'adaptive_rejection_band_fraction':self.f['adaptive_rejection_band_fraction'],
                    'adaptive_location_min':np.full(size,self.cfg.adaptive_location_min_band_fraction),
                    'adaptive_location_max':np.full(size,self.cfg.adaptive_location_max_band_fraction)},(0,1.5)))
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
        if (self.cfg.use_box_entry or self.cfg.use_oscillator_entry or self.cfg.use_rejection_entry) and order and order['action'] == 'open':
            key = ('range_middle' if self.cfg.use_box_entry else
                   'rejection_mean' if self.cfg.use_rejection_entry else 'bb_middle')
            target = order['signal'][key]
            opening = self.market['open_prices'][context.index]
            direction = 1 if order['side'] == 'long' else -1
            if self.cfg.use_oscillator_entry or self.cfg.use_rejection_entry:
                opening *= 1+direction*self.cfg.slippage_rate
            if self.cfg.use_entry_guard:
                from strategies.range_reversion.guards import fill_guard_accepts
                if not fill_guard_accepts(self.cfg, order['side'], opening, order['checks']):
                    self.pending = None
                    self.diagnostics['entry_guard_fill_chase_canceled'] += 1
                    return
            if self.cfg.use_box_stop:
                order['distance'] = direction*(opening-order['checks']['range_stop_reference'])
                if order['distance'] <= 0:
                    self.pending = None
                    self.diagnostics['entry_gap_beyond_range_stop'] += 1
                    return
            if self.cfg.use_rejection_structure:
                order['distance'] = direction*(opening-order['checks']['structure_stop_reference'])
                cap = self.cfg.stop_atr_mult*order['checks']['signal_atr']
                if not 0 < order['distance'] <= cap:
                    self.pending = None
                    self.diagnostics['entry_structure_distance_canceled'] += 1
                    return
            distance = direction*(target-opening)
            minimum = (max(self.cfg.min_target_percent, self.projected_cost_hurdle())
                       if self.cfg.use_rejection_entry else self.cfg.min_target_percent)
            economic_distance = (min(distance, order['distance']*self.cfg.take_profit_r)
                if self.cfg.use_rejection_structure and self.cfg.take_profit_r else distance)
            reward_distance = order['distance']
            if self.cfg.use_rejection_structure:
                reward_distance = max(reward_distance,
                    self.cfg.rejection_reward_floor_atr*order['checks']['signal_atr'])
            if (distance <= 0 or economic_distance/opening*100 < minimum
                    or (self.cfg.use_reward_filter and distance < reward_distance*self.cfg.min_reward_r)):
                self.pending = None
                self.diagnostics['entry_gap_canceled'] += 1
                return
        yield from super().on_open(context)
        if ((self.cfg.use_box_entry or self.cfg.use_rejection_entry) and order and order['action'] == 'open'
                and self.position is not None and self.position.entry_index == context.index):
            self.entry_midpoint = order['signal']['range_middle' if self.cfg.use_box_entry else 'rejection_mean']

    def record_exit(self, context, receipt, reason, signal=None, checks=None):
        if self.cfg.use_rejection_entry and self.record and self.entry_midpoint is not None:
            self.mean_target_line[context.index] = self.entry_midpoint
            if self.position is not None:
                self.extended_target_line[context.index] = self.reversion_exit_target(self.position)
        super().record_exit(context, receipt, reason, signal, checks)
        if self.cfg.use_trade_pause:
            # Use the settled engine receipt, including costs. No shadow ledger.
            loss=float(receipt.result['profit'])<0
            self.consecutive_losses=self.consecutive_losses+1 if loss else 0
            pause=self.cfg.loss_pause_bars if loss else self.cfg.win_pause_bars
            if self.consecutive_losses>=self.cfg.loss_streak_limit:
                pause=max(pause,self.cfg.loss_streak_pause_bars)
                self.consecutive_losses=0
            for side in self.next_entry:
                self.next_entry[side]=max(self.next_entry[side],context.index+pause+1)

    def on_candle(self, context):
        if self.cfg.use_rejection_entry and self.record and context.positions and self.entry_midpoint is not None:
            self.mean_target_line[context.index] = self.entry_midpoint
            self.extended_target_line[context.index] = self.reversion_exit_target(context.positions[0])
        yield from super().on_candle(context)
        if self.pending and self.pending['action']=='close' and self.last_exit_score:
            self.pending['checks'].update(self.last_exit_score)
        if ((self.cfg.use_box_entry and self.cfg.use_box_stop or self.cfg.use_rejection_structure) and self.pending
                and self.pending['action'] == 'open'):
            # Signal risk geometry only. RiskOrder/engine determine quantity,
            # fills, leverage, fees and every account/position ledger change.
            self.pending['distance'] = self.pending['checks']['signal_stop_distance']

    def reversion_exit_target(self, position):
        """Known actual entry and frozen signal mean; no future candle data."""
        if self.entry_midpoint is None or self.cfg.rejection_exit_extension == 1:
            return self.entry_midpoint
        return position.entry_price+(self.entry_midpoint-position.entry_price)*self.cfg.rejection_exit_extension

    def exit_reason(self, i, position):
        self.last_exit_score={}
        close = self.market['close_prices'][i]
        if self.cfg.use_rejection_entry:
            direction = 1 if position.side == 'long' else -1
            target = self.reversion_exit_target(position)
            if target is not None and direction*(close-target) >= 0:
                return ('frozen_mean_exit' if self.cfg.rejection_exit_extension == 1
                        else 'extended_reversion_exit')
            if self.cfg.use_exit_guard:
                from strategies.range_reversion.guards import exit_guard
                guarded_reason, guard_checks = exit_guard(self, i, position)
                if guarded_reason:
                    self.last_exit_score = guard_checks
                    return guarded_reason
            if self.cfg.rejection_profit_lock:
                entry_key = (position.entry_index, position.side, position.entry_price)
                if self.reversion_peak_entry != entry_key:
                    self.reversion_peak, self.reversion_peak_entry = 0., entry_key
                gain = direction*(close-position.entry_price)
                self.reversion_peak = max(self.reversion_peak, gain)
                total_reward = direction*(self.entry_midpoint-position.entry_price) if self.entry_midpoint is not None else 0.
                if total_reward > 0 and self.reversion_peak >= total_reward*self.cfg.rejection_profit_activation:
                    locked = self.reversion_peak*(1-self.cfg.rejection_profit_giveback)
                    held = i-position.entry_index+1
                    cost = position.entry_price*(2*(self.cfg.fee_rate+self.cfg.slippage_rate)
                        + self.cfg.funding_rate_per_8h*held/32)
                    if self.record:
                        self.profit_lock_line[i] = position.entry_price+direction*max(locked, cost)
                    if cost < gain <= locked:
                        return 'reversion_profit_lock_exit'
            losing = direction*(close-position.entry_price) < 0
            if (self.cfg.use_regime_policy and self.cfg.regime_exit_on_break and losing
                    and not self.regime_masks[position.side][i]):
                return 'confirmed_regime_break_exit'
            if self.cfg.use_exit_score:
                from strategies.range_reversion.policy import exit_vote
                score,votes=exit_vote(self,i,position)
                self.last_exit_score=dict(exit_score=score,exit_score_threshold=self.cfg.exit_score_threshold,
                                          exit_votes=votes)
                if self.record:
                    self.exit_score_line[i]=score
                return 'weighted_reversion_exit' if score>=self.cfg.exit_score_threshold else None
            if losing and self.ready(i, ('rejection_efficiency', 'rejection_drift_atr')):
                if (self.value('rejection_efficiency', i) > self.cfg.rejection_escape_efficiency
                        and direction*self.value('rejection_drift_atr', i) < 0
                        or direction*self.value('rejection_drift_atr', i) < -self.cfg.max_mean_drift_atr):
                    return 'range_breakdown_exit'
            if losing and i-position.entry_index+1 >= self.cfg.rejection_stall_bars:
                return 'stalled_reversion_exit'
            return None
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
def run(tune=None, start=0, end='latest', *, output_dir=None, **options):
    cfg = build_strategy_config(tune)
    return prepare_backtest(cfg, start, end, output_dir=output_dir, **options).run(create_strategy(cfg))
