"""Configurable research rules shared by both comparison modes."""
from dataclasses import dataclass
import json
import math
from pathlib import Path

from financial_accounting import positive, rate
from strategies.pressure.scoring import ENTRY_COMPONENTS, EXIT_COMPONENTS
from strategies._shared.directional import DirectionalSearch, SIDES, OPTIMIZER_CAPABILITIES


@dataclass(frozen=True)
class SideRules:
    atr_period: int
    compression_window: int
    compression_percentile: float
    range_bars: int
    buy_share: float
    take_profit_r: float
    compression_confirm_bars: int
    max_box_width_atr: float
    max_box_efficiency: float
    min_breakout_atr: float
    min_breakout_close_location: float
    retest_bars: int
    retest_tolerance_atr: float
    stop_buffer_atr: float
    min_stop_atr: float
    max_entry_risk_atr: float
    target_floor_fraction: float
    trail_activation_r: float
    trail_atr: float
    exit_invalidation_atr: float


@dataclass(frozen=True)
class ExecutionRefinements:
    min_retest_reclaim_atr: float
    net_breakeven_trail: bool
    max_open_extension_atr: float
    min_risk_to_cost: float
    trend_ema_bars: int
    exit_invalidation_bars: int
    max_hold_bars: int
    retest_follow_through_bars: int
    early_failure_window_bars: int
    early_failure_min_progress_r: float
    refinement_max_atr_percent: float
    min_retest_retention: float
    countertrend_retest_min_retention: float
    countertrend_lookback_bars: int
    countertrend_min_efficiency: float
    profit_lock_arm_r: float
    profit_lock_keep_r: float
    entry_score_threshold: float
    entry_weight_compression: float
    entry_weight_breakout: float
    entry_weight_retest: float
    entry_weight_taker_flow: float
    entry_weight_relative_volume: float
    entry_relative_volume_full: float
    exit_score_threshold: float
    exit_score_min_bars: int
    exit_weight_inside_box: float
    exit_weight_stall: float
    exit_weight_giveback: float
    entry_context_bars: int
    entry_context_min_atr: float
    retest_min_taker_share: float
    adverse_flow_exit_bars: int
    adverse_flow_exit_loss_r: float
    adverse_flow_exit_share: float
    min_box_width_atr: float
    min_atr_to_cost: float
    peak_stop_arm_r: float
    peak_stop_fraction: float
    regime_bars: int
    regime_min_efficiency: float
    regime_max_failure_rate: float


@dataclass(frozen=True)
class PressureConfig:
    long_atr_period: int = 14
    short_atr_period: int = 14
    long_compression_window: int = 672
    short_compression_window: int = 672
    long_compression_percentile: float = 25.
    short_compression_percentile: float = 25.
    compression_confirm_bars: int = 3
    long_range_bars: int = 12
    short_range_bars: int = 12
    long_buy_share: float = .60
    short_buy_share: float = .40
    long_take_profit_r: float = 2.
    short_take_profit_r: float = 2.
    execution_model: str = 'adaptive'
    max_box_width_atr: float = 5.
    max_box_efficiency: float = .60
    min_breakout_atr: float = .15
    min_breakout_close_location: float = .65
    retest_bars: int = 4
    retest_tolerance_atr: float = .35
    stop_buffer_atr: float = .25
    min_stop_atr: float = .75
    max_entry_risk_atr: float = 3.
    target_floor_fraction: float = .75
    trail_activation_r: float = 1.
    trail_atr: float = 1.25
    exit_invalidation_atr: float | None = None  # Inherit the retest band when no separate exit threshold is set.
    long_compression_confirm_bars: int | None = None
    short_compression_confirm_bars: int | None = None
    long_max_box_width_atr: float | None = None
    short_max_box_width_atr: float | None = None
    long_max_box_efficiency: float | None = None
    short_max_box_efficiency: float | None = None
    long_min_breakout_atr: float | None = None
    short_min_breakout_atr: float | None = None
    long_min_breakout_close_location: float | None = None
    short_min_breakout_close_location: float | None = None
    long_retest_bars: int | None = None
    short_retest_bars: int | None = None
    long_retest_tolerance_atr: float | None = None
    short_retest_tolerance_atr: float | None = None
    long_stop_buffer_atr: float | None = None
    short_stop_buffer_atr: float | None = None
    long_min_stop_atr: float | None = None
    short_min_stop_atr: float | None = None
    long_max_entry_risk_atr: float | None = None
    short_max_entry_risk_atr: float | None = None
    long_target_floor_fraction: float | None = None
    short_target_floor_fraction: float | None = None
    long_trail_activation_r: float | None = None
    short_trail_activation_r: float | None = None
    long_trail_atr: float | None = None
    short_trail_atr: float | None = None
    long_exit_invalidation_atr: float | None = None
    short_exit_invalidation_atr: float | None = None
    min_retest_reclaim_atr: float = 0.
    long_min_retest_reclaim_atr: float | None = None
    short_min_retest_reclaim_atr: float | None = None
    net_breakeven_trail: bool = False
    long_net_breakeven_trail: bool | None = None
    short_net_breakeven_trail: bool | None = None
    max_open_extension_atr: float = 0.
    long_max_open_extension_atr: float | None = None
    short_max_open_extension_atr: float | None = None
    min_risk_to_cost: float = 0.
    long_min_risk_to_cost: float | None = None
    short_min_risk_to_cost: float | None = None
    trend_ema_bars: int = 0
    long_trend_ema_bars: int | None = None
    short_trend_ema_bars: int | None = None
    exit_invalidation_bars: int = 1
    long_exit_invalidation_bars: int | None = None
    short_exit_invalidation_bars: int | None = None
    max_hold_bars: int = 0
    long_max_hold_bars: int | None = None
    short_max_hold_bars: int | None = None
    retest_follow_through_bars: int = 0
    long_retest_follow_through_bars: int | None = None
    short_retest_follow_through_bars: int | None = None
    early_failure_window_bars: int = 0
    long_early_failure_window_bars: int | None = None
    short_early_failure_window_bars: int | None = None
    early_failure_min_progress_r: float = .5
    long_early_failure_min_progress_r: float | None = None
    short_early_failure_min_progress_r: float | None = None
    refinement_max_atr_percent: float = 0.
    long_refinement_max_atr_percent: float | None = None
    short_refinement_max_atr_percent: float | None = None
    min_retest_retention: float = 0.
    long_min_retest_retention: float | None = None
    short_min_retest_retention: float | None = None
    # A zero retention floor disables the extra retest rule for that side.
    countertrend_retest_min_retention: float = 0.
    long_countertrend_retest_min_retention: float | None = None
    short_countertrend_retest_min_retention: float | None = None
    countertrend_lookback_bars: int = 48
    long_countertrend_lookback_bars: int | None = None
    short_countertrend_lookback_bars: int | None = None
    countertrend_min_efficiency: float = .25
    long_countertrend_min_efficiency: float | None = None
    short_countertrend_min_efficiency: float | None = None
    profit_lock_arm_r: float = 0.
    long_profit_lock_arm_r: float | None = None
    short_profit_lock_arm_r: float | None = None
    profit_lock_keep_r: float = .50
    long_profit_lock_keep_r: float | None = None
    short_profit_lock_keep_r: float | None = None
    # A zero threshold disables the corresponding score as a trading rule.
    entry_score_threshold: float = 0.
    long_entry_score_threshold: float | None = None
    short_entry_score_threshold: float | None = None
    entry_weight_compression: float = 15.
    long_entry_weight_compression: float | None = None
    short_entry_weight_compression: float | None = None
    entry_weight_breakout: float = 20.
    long_entry_weight_breakout: float | None = None
    short_entry_weight_breakout: float | None = None
    entry_weight_retest: float = 35.
    long_entry_weight_retest: float | None = None
    short_entry_weight_retest: float | None = None
    entry_weight_taker_flow: float = 10.
    long_entry_weight_taker_flow: float | None = None
    short_entry_weight_taker_flow: float | None = None
    entry_weight_relative_volume: float = 20.
    long_entry_weight_relative_volume: float | None = None
    short_entry_weight_relative_volume: float | None = None
    entry_relative_volume_bars: int = 48
    entry_relative_volume_full: float = 2.
    long_entry_relative_volume_full: float | None = None
    short_entry_relative_volume_full: float | None = None
    exit_score_threshold: float = 0.
    long_exit_score_threshold: float | None = None
    short_exit_score_threshold: float | None = None
    exit_score_min_bars: int = 4
    long_exit_score_min_bars: int | None = None
    short_exit_score_min_bars: int | None = None
    exit_weight_inside_box: float = 45.
    long_exit_weight_inside_box: float | None = None
    short_exit_weight_inside_box: float | None = None
    exit_weight_stall: float = 30.
    long_exit_weight_stall: float | None = None
    short_exit_weight_stall: float | None = None
    exit_weight_giveback: float = 25.
    long_exit_weight_giveback: float | None = None
    short_exit_weight_giveback: float | None = None
    resistance_filter_enabled: bool = False
    resistance_min_room_r: float = .25
    resistance_action: str = 'reject'
    resistance_lookback_bars: int = 192
    resistance_pivot_bars: int = 2
    resistance_wait_bars: int = 4
    enable_long: bool = True
    enable_short: bool = True
    entry_context_bars: int = 0
    long_entry_context_bars: int | None = None
    short_entry_context_bars: int | None = None
    entry_context_min_atr: float = 0.
    long_entry_context_min_atr: float | None = None
    short_entry_context_min_atr: float | None = None
    retest_min_taker_share: float = 0.
    long_retest_min_taker_share: float | None = None
    short_retest_min_taker_share: float | None = None
    adverse_flow_exit_bars: int = 0
    long_adverse_flow_exit_bars: int | None = None
    short_adverse_flow_exit_bars: int | None = None
    adverse_flow_exit_loss_r: float = .40
    long_adverse_flow_exit_loss_r: float | None = None
    short_adverse_flow_exit_loss_r: float | None = None
    adverse_flow_exit_share: float = .60
    long_adverse_flow_exit_share: float | None = None
    short_adverse_flow_exit_share: float | None = None
    min_box_width_atr: float = 0.
    long_min_box_width_atr: float | None = None
    short_min_box_width_atr: float | None = None
    min_atr_to_cost: float = 0.
    long_min_atr_to_cost: float | None = None
    short_min_atr_to_cost: float | None = None
    peak_stop_arm_r: float = 0.
    long_peak_stop_arm_r: float | None = None
    short_peak_stop_arm_r: float | None = None
    peak_stop_fraction: float = .5
    long_peak_stop_fraction: float | None = None
    short_peak_stop_fraction: float | None = None
    regime_bars: int = 0
    long_regime_bars: int | None = None
    short_regime_bars: int | None = None
    regime_min_efficiency: float = -.05
    long_regime_min_efficiency: float | None = None
    short_regime_min_efficiency: float | None = None
    regime_max_failure_rate: float = 1.
    long_regime_max_failure_rate: float | None = None
    short_regime_max_failure_rate: float | None = None
    balance: float = 1000.
    leverage: float = 5.
    trade_amount_percent: float = .10
    size_from_equity: bool = False
    side_drawdown_trigger_pct: float = 0.
    side_drawdown_size_factor: float = .25
    position_notional: float | None = None  # Explicit quote-currency size from a saved run or override.
    fee_rate: float = .0005
    slippage_rate: float = .0001
    funding_rate_per_8h: float = 0.
    volume_filter: bool = True
    optimize: bool = False
    defaults_version: int = 1

    def rules(self, side):
        values = {}
        for key in SideRules.__dataclass_fields__:
            value = getattr(self, f'{side}_{key}')
            values[key] = getattr(self, key) if value is None else value
        if values['exit_invalidation_atr'] is None:
            values['exit_invalidation_atr'] = values['retest_tolerance_atr']
        return SideRules(**values)

    def refinements(self, side):
        values = {}
        for key in ExecutionRefinements.__dataclass_fields__:
            override = getattr(self, f'{side}_{key}')
            values[key] = getattr(self, key) if override is None else override
        return ExecutionRefinements(**values)

    @property
    def order_notional(self):
        if self.position_notional is not None:
            return self.position_notional
        # Size from starting capital so A/B orders stay equal after their PnL diverges.
        return self.balance * self.trade_amount_percent * self.leverage


# Selected on BTCUSDT 15m before replaying January–September 2026.
# PressureConfig supplies the original settings for saved parameter files.
_DEFAULT_ADAPTIVE_TUNE = {
    'enable_short': False,
    'long_atr_period': 8,
    'long_compression_window': 192,
    'long_compression_percentile': 10.,
    'long_compression_confirm_bars': 2,
    'long_range_bars': 6,
    'long_buy_share': .51,
    'long_take_profit_r': 4.,
    'long_max_box_width_atr': 3.5,
    'long_max_box_efficiency': .45,
    'long_min_breakout_atr': .50,
    'long_min_breakout_close_location': .85,
    'long_retest_bars': 2,
    'long_stop_buffer_atr': .90,
    'long_min_stop_atr': 1.4,
    'long_max_entry_risk_atr': 4.,
    'long_target_floor_fraction': .90,
    'long_trail_activation_r': 3.,
    'long_trail_atr': 2.5,
    'long_min_retest_reclaim_atr': .35,
    'long_max_open_extension_atr': 2.5,
    'long_min_risk_to_cost': 2.,
    'long_trend_ema_bars': 48,
    'long_exit_invalidation_bars': 4,
}

# Winner of the combined Smart/Focused campaign on BTCUSDT 15m, 2023–2024.
# Keep its effective settings here so the default never depends on run artifacts.
_DEFAULT_COMBINED_TUNE = {
    'enable_long': True,
    'enable_short': True,
    'trade_amount_percent': .50,
    'long_atr_period': 8,
    'long_compression_window': 96,
    'short_compression_window': 96,
    'long_compression_percentile': 35.,
    'short_compression_percentile': 35.,
    'long_range_bars': 6,
    'short_range_bars': 24,
    'long_buy_share': .51,
    'long_take_profit_r': 5.,
    'short_take_profit_r': 7.,
    'long_compression_confirm_bars': 2,
    'short_compression_confirm_bars': 1,
    'long_max_box_width_atr': 5.,
    'short_max_box_width_atr': 5.,
    'long_max_box_efficiency': .50,
    'short_max_box_efficiency': .45,
    'long_min_breakout_atr': .65,
    'short_min_breakout_atr': .50,
    'long_min_breakout_close_location': .85,
    'short_min_breakout_close_location': .55,
    'long_retest_bars': 2,
    'short_retest_bars': 2,
    'long_retest_tolerance_atr': .35,
    'short_retest_tolerance_atr': .20,
    'long_stop_buffer_atr': .90,
    'short_stop_buffer_atr': .10,
    'long_min_stop_atr': 1.4,
    'short_min_stop_atr': 1.25,
    'long_max_entry_risk_atr': 4.,
    'short_max_entry_risk_atr': 4.,
    'long_target_floor_fraction': 1.,
    'short_target_floor_fraction': 1.,
    'long_trail_activation_r': 4.,
    'short_trail_activation_r': .75,
    'long_trail_atr': 1.25,
    'short_trail_atr': 1.25,
    'long_exit_invalidation_atr': .50,
    'short_exit_invalidation_atr': .50,
    'long_min_retest_reclaim_atr': .35,
    'short_min_retest_reclaim_atr': .10,
    'long_net_breakeven_trail': True,
    'short_net_breakeven_trail': False,
    'long_max_open_extension_atr': 2.5,
    'short_max_open_extension_atr': 0.,
    'long_min_risk_to_cost': 2.,
    'short_min_risk_to_cost': 2.5,
    'long_trend_ema_bars': 96,
    'short_trend_ema_bars': 48,
    'long_exit_invalidation_bars': 3,
    'short_exit_invalidation_bars': 4,
    'long_max_hold_bars': 0,
    'short_max_hold_bars': 24,
    'long_retest_follow_through_bars': 0,
    'short_retest_follow_through_bars': 0,
    'long_early_failure_window_bars': 2,
    'short_early_failure_window_bars': 0,
    'long_early_failure_min_progress_r': .75,
    'short_early_failure_min_progress_r': .50,
    'long_refinement_max_atr_percent': .20,
    'short_refinement_max_atr_percent': 0.,
}
# Winner of the 200,000-candidate BTCUSDT 15m campaign on 2020-01-01 to 2025-01-01.
_DEFAULT_2020_2024_TUNE = {
    **_DEFAULT_COMBINED_TUNE,
    'long_atr_period': 14,
    'short_atr_period': 28,
    'long_compression_window': 336,
    'short_compression_window': 1008,
    'short_compression_percentile': 30.,
    'long_range_bars': 12,
    'long_take_profit_r': 7.,
    'short_take_profit_r': 2.,
    'long_compression_confirm_bars': 5,
    'short_compression_confirm_bars': 2,
    'long_max_box_efficiency': .75,
    'short_max_box_efficiency': .60,
    'long_min_breakout_atr': .05,
    'short_min_breakout_atr': .15,
    'short_min_breakout_close_location': .65,
    'long_retest_bars': 6,
    'short_retest_bars': 1,
    'short_stop_buffer_atr': .25,
    'short_max_entry_risk_atr': 3.,
    'long_target_floor_fraction': .90,
    'short_trail_activation_r': 1.,
    'short_trail_atr': .90,
    'long_exit_invalidation_atr': .20,
    'long_net_breakeven_trail': False,
    'short_max_open_extension_atr': 1.5,
    'short_trend_ema_bars': 192,
    'long_max_hold_bars': 192,
    'short_max_hold_bars': 96,
    'long_retest_follow_through_bars': 1,
    'short_retest_follow_through_bars': 1,
    'long_early_failure_window_bars': 4,
    'short_early_failure_window_bars': 2,
    'long_early_failure_min_progress_r': .25,
    'short_early_failure_min_progress_r': .75,
    'short_refinement_max_atr_percent': .50,
    'long_min_retest_retention': .35,
    'short_min_retest_retention': 0.,
    'long_countertrend_retest_min_retention': .60,
    'short_countertrend_retest_min_retention': .30,
    'long_countertrend_lookback_bars': 24,
    'short_countertrend_lookback_bars': 72,
    'long_countertrend_min_efficiency': .15,
    'short_countertrend_min_efficiency': .25,
    'long_profit_lock_arm_r': 3.,
    'short_profit_lock_arm_r': 1.5,
    'long_profit_lock_keep_r': .75,
    'short_profit_lock_keep_r': .50,
    'long_entry_score_threshold': 65.,
    'short_entry_score_threshold': 55.,
    'long_entry_weight_compression': 35.,
    'short_entry_weight_compression': 15.,
    'long_entry_weight_breakout': 20.,
    'short_entry_weight_breakout': 15.,
    'long_entry_weight_retest': 35.,
    'short_entry_weight_retest': 40.,
    'long_entry_weight_taker_flow': 5.,
    'short_entry_weight_taker_flow': 10.,
    'long_entry_weight_relative_volume': 10.,
    'short_entry_weight_relative_volume': 15.,
    'long_entry_relative_volume_full': 1.5,
    'short_entry_relative_volume_full': 2.,
    'long_exit_score_threshold': 60.,
    'short_exit_score_threshold': 75.,
    'long_exit_score_min_bars': 12,
    'short_exit_score_min_bars': 8,
    'long_exit_weight_inside_box': 35.,
    'short_exit_weight_inside_box': 45.,
    'long_exit_weight_stall': 50.,
    'short_exit_weight_stall': 15.,
    'long_exit_weight_giveback': 20.,
    'short_exit_weight_giveback': 0.,
}

# BTCUSDT 15m, 2020-01 through 2024-12. Focused 100k, stage 5, trial 159.
# Keep v5 intact for replays of saved configurations.
_DEFAULT_FOCUSED_100K_TUNE = {
    **_DEFAULT_2020_2024_TUNE,
    'short_compression_window': 672,
    'short_compression_percentile': 20.0,
    'short_range_bars': 8,
    'short_buy_share': 0.45,
    'long_take_profit_r': 6,
    'short_take_profit_r': 3.0,
    'short_compression_confirm_bars': 10,
    'short_retest_bars': 3,
    'short_retest_tolerance_atr': 0.1,
    'long_stop_buffer_atr': 0.65,
    'short_stop_buffer_atr': 0.9,
    'short_max_entry_risk_atr': 4.0,
    'short_target_floor_fraction': 0.75,
    'long_trail_activation_r': 3.5,
    'short_trail_activation_r': 0.75,
    'short_trail_atr': 2.5,
    'short_exit_invalidation_atr': 0.2,
    'short_min_risk_to_cost': 2.0,
    'short_trend_ema_bars': 768,
    'short_exit_invalidation_bars': 3,
    'long_early_failure_window_bars': 6,
    'short_early_failure_window_bars': 0,
    'long_min_retest_retention': 0.25,
    'short_min_retest_retention': 0.5,
    'short_countertrend_retest_min_retention': 0.75,
    'short_countertrend_lookback_bars': 24,
    'short_countertrend_min_efficiency': 0.2,
    'short_profit_lock_arm_r': 2.0,
    'long_profit_lock_keep_r': 0.25,
    'short_profit_lock_keep_r': 0.0,
    'short_entry_score_threshold': 50.0,
    'short_entry_weight_compression': 25.0,
    'long_entry_weight_retest': 30.0,
    'short_entry_weight_retest': 0.0,
    'long_entry_weight_taker_flow': 10.0,
    'long_exit_score_threshold': 50.0,
    'short_exit_score_threshold': 50.0,
    'short_exit_score_min_bars': 12,
    'long_exit_weight_inside_box': 25.0,
    'short_exit_weight_inside_box': 35.0,
    'long_exit_weight_stall': 40.0,
    'short_exit_weight_stall': 40.0,
    'long_exit_weight_giveback': 25.0,
    'long_entry_context_bars': 12,
    'short_entry_context_bars': 36,
    'long_entry_context_min_atr': -1.0,
    'short_entry_context_min_atr': -2.0,
    'long_retest_min_taker_share': 0.0,
    'short_retest_min_taker_share': 0.0,
    'long_adverse_flow_exit_bars': 6,
    'short_adverse_flow_exit_bars': 12,
    'long_adverse_flow_exit_loss_r': 0.6,
    'short_adverse_flow_exit_loss_r': 0.3,
    'long_adverse_flow_exit_share': 0.58,
    'short_adverse_flow_exit_share': 0.7,
    'long_min_box_width_atr': 1.25,
    'long_min_atr_to_cost': 1.25,
    'long_peak_stop_arm_r': 0,
    'long_peak_stop_fraction': 0.25,
    'long_regime_bars': 480,
    'short_regime_bars': 0,
    'long_regime_min_efficiency': -0.15,
    'short_regime_min_efficiency': 0,
    'long_regime_max_failure_rate': 1.0,
    'short_regime_max_failure_rate': 1.0,
    'size_from_equity': True,
    'side_drawdown_trigger_pct': 20,
    'side_drawdown_size_factor': 0.1,
}

_CURRENT_ADAPTIVE_DEFAULT_VERSION = 6
_ADAPTIVE_PRESETS = {
    2: _DEFAULT_ADAPTIVE_TUNE,
    3: {**_DEFAULT_ADAPTIVE_TUNE, 'trade_amount_percent': .50, 'long_min_risk_to_cost': 2.5,
        'long_exit_invalidation_bars': 2},
    4: _DEFAULT_COMBINED_TUNE,
    5: _DEFAULT_2020_2024_TUNE,
    6: _DEFAULT_FOCUSED_100K_TUNE,
}


_RULE_DOMAINS = {
    'atr_period': [5, 6, 8, 10, 12, 14, 16, 20, 24, 28, 36, 48, 64],
    'compression_window': [96, 144, 192, 240, 288, 336, 480, 672, 840, 1008, 1344, 2016],
    'compression_percentile': [7.5, 10., 13., 15., 20., 25., 30., 35., 45.],
    'range_bars': [5, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 40, 48, 64],
    'take_profit_r': [1., 1.25, 1.5, 2., 2.5, 3., 4., 4.5, 5., 6., 7., 8.],
}
LEGACY_PARAMETER_KEYS = frozenset(_RULE_DOMAINS)
ADAPTIVE_PARAMETER_DOMAINS = {
    'compression_confirm_bars': [1, 2, 3, 4, 5, 6, 8, 10],
    'max_box_width_atr': [2.5, 3.5, 5., 6.5, 8.],
    'max_box_efficiency': [.30, .45, .50, .60, .75, .90],
    'min_breakout_atr': [.05, .15, .30, .50, .65, .80, 1.20],
    'min_breakout_close_location': [.55, .65, .70, .75, .85, .95],
    'retest_bars': [1, 2, 3, 4, 5, 6, 8, 10, 12, 16],
    'retest_tolerance_atr': [.10, .20, .35, .50, .75],
    'stop_buffer_atr': [.10, .25, .40, .65, .90],
    'min_stop_atr': [.40, .55, .75, 1., 1.25, 1.4, 1.65, 1.85, 2.2],
    'max_entry_risk_atr': [1.5, 2., 3., 4., 5.],
    'target_floor_fraction': [.45, .60, .75, .90, 1.],
    'trail_activation_r': [.5, .75, 1., 1.5, 2., 3., 3.5, 4.],
    'trail_atr': [.60, .90, 1.25, 1.75, 2.50],
    'exit_invalidation_atr': [.10, .20, .35, .50, .75, 1.25, 2.],
}
REFINEMENT_DOMAINS = {
    'min_retest_reclaim_atr': [0., .1, .2, .35, .5],
    'net_breakeven_trail': [False, True],
    'max_open_extension_atr': [0., .35, .5, .75, 1., 1.5, 2.5],
    'min_risk_to_cost': [0., .75, 1., 1.25, 1.5, 1.75, 2., 2.5],
    'trend_ema_bars': [0, 48, 96, 192, 384, 768],
    'exit_invalidation_bars': [1, 2, 3, 4, 6],
    'max_hold_bars': [0, 8, 16, 24, 32, 48, 96, 144, 192],
    'retest_follow_through_bars': [0, 1, 2, 3, 4, 5, 6],
    'early_failure_window_bars': [0, 2, 3, 4, 6, 8],
    'early_failure_min_progress_r': [.25, .5, .75],
    'refinement_max_atr_percent': [0., .20, .25, .30, .40, .50],
    'min_retest_retention': [0., .15, .25, .35, .50, .65],
    'countertrend_retest_min_retention': [0., .30, .45, .60, .75],
    'countertrend_lookback_bars': [16, 24, 48, 72, 96],
    'countertrend_min_efficiency': [.15, .20, .25, .35, .50],
    'profit_lock_arm_r': [0., 1.5, 2., 2.5, 3., 3.5, 4.],
    'profit_lock_keep_r': [0., .25, .50, .75, 1., 1.5],
    'entry_score_threshold': [0., 45., 50., 55., 60., 65., 70., 75., 80.],
    'entry_weight_compression': [0., 10., 15., 20., 25., 35.],
    'entry_weight_breakout': [0., 10., 15., 20., 25., 35., 45.],
    'entry_weight_retest': [0., 20., 25., 30., 35., 40., 50.],
    'entry_weight_taker_flow': [0., 5., 10., 15., 20., 30.],
    'entry_weight_relative_volume': [0., 10., 15., 20., 25., 35., 45.],
    'entry_relative_volume_full': [1.25, 1.5, 1.75, 2., 2.5, 3.],
    'exit_score_threshold': [0., 50., 55., 60., 65., 70., 75., 80.],
    'exit_score_min_bars': [2, 3, 4, 6, 8, 12],
    'exit_weight_inside_box': [0., 25., 35., 45., 55., 65.],
    'exit_weight_stall': [0., 15., 20., 25., 30., 40., 50.],
    'exit_weight_giveback': [0., 10., 15., 20., 25., 35., 45.],
    'entry_context_bars': [0, 12, 24, 36, 48, 72, 96, 144, 192],
    'entry_context_min_atr': [-4., -3., -2., -1., -.5, 0., .5, 1., 2.],
    'retest_min_taker_share': [0., .48, .50, .52, .54, .56, .58, .60, .63, .66],
    'adverse_flow_exit_bars': [0, 2, 3, 4, 6, 8, 12, 16, 24],
    'adverse_flow_exit_loss_r': [.20, .30, .40, .50, .60, .70, .80],
    'adverse_flow_exit_share': [.52, .55, .58, .60, .63, .66, .70, .75],
    'min_box_width_atr': [0., .75, 1., 1.25, 1.5, 1.75, 2.],
    'min_atr_to_cost': [0., .75, 1., 1.25, 1.5, 1.75, 2., 2.5],
    'peak_stop_arm_r': [0., .75, 1., 1.5, 2., 2.5, 3., 3.5],
    'peak_stop_fraction': [.25, .375, .5, .625, .75],
    'regime_bars': [0, 48, 96, 192, 288, 480, 672, 960],
    'regime_min_efficiency': [-1., -.15, -.1, -.05, -.025, 0., .025, .05, .1],
    'regime_max_failure_rate': [.4, .5, .6, .7, .8, 1.],
}
CANONICAL_PARAMETER_DOMAINS = {
    **ADAPTIVE_PARAMETER_DOMAINS,
    **{f'{side}_{key}': values for side in SIDES
       for key, values in {**_RULE_DOMAINS, **ADAPTIVE_PARAMETER_DOMAINS}.items()},
    'long_buy_share': [.51, .55, .58, .60, .63, .65, .70, .75],
    'short_buy_share': [.25, .30, .35, .37, .40, .42, .45, .49],
    **{f'{side}_{key}': values for side in SIDES for key, values in REFINEMENT_DOMAINS.items()},
    'enable_long': [False, True],
    'enable_short': [False, True],
    'entry_relative_volume_bars': [24, 36, 48, 72, 96, 192],
    'resistance_filter_enabled': [False, True],
    'resistance_min_room_r': [.10, .25, .50, .75, 1.],
    'resistance_action': ['reject', 'wait'],
    'resistance_lookback_bars': [96, 192, 384],
    'resistance_pivot_bars': [1, 2, 3, 4],
    'resistance_wait_bars': [2, 4, 8],
    'size_from_equity': [False, True],
    'side_drawdown_trigger_pct': [0., 5., 8., 10., 12., 15., 20.],
    'side_drawdown_size_factor': [.1, .25, .5, .75],
}
OPTIMIZER_PROFILE_SOURCES = {name: Path(__file__).parent / 'profiles' / f'pressure_{name}.json'
                             for name in ('focused', 'full', *SIDES)}


def load_strategy_tune(path):
    parameters = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(parameters, dict):
        raise ValueError('base parameter JSON must contain an object')
    # Saved runs without this setting used a single ATR observation.
    parameters.setdefault('compression_confirm_bars', 1)
    parameters.setdefault('execution_model', 'legacy')
    parameters.setdefault('defaults_version', 1)
    return parameters


def _directional_overrides(tune):
    parameters = dict(tune or {})
    # First-version parameter files still replay, with any explicit side override taking priority.
    for key in LEGACY_PARAMETER_KEYS & parameters.keys():
        value = parameters.pop(key)
        for side in SIDES:
            parameters.setdefault(f'{side}_{key}', value)
    return parameters


def build_strategy_config(tune=None):
    parameters = _directional_overrides(tune)
    adaptive = parameters.get('execution_model', 'adaptive') == 'adaptive'
    version = parameters.get('defaults_version', _CURRENT_ADAPTIVE_DEFAULT_VERSION if adaptive else 1)
    if type(version) is not int or (version != 1 and version not in _ADAPTIVE_PRESETS):
        raise ValueError(f'defaults_version must be an integer from 1 to {_CURRENT_ADAPTIVE_DEFAULT_VERSION}')
    preset = _ADAPTIVE_PRESETS.get(version, {}) if adaptive else {}
    # An explicit shared setting still takes precedence over preset side values.
    defaults = {key: value for key, value in preset.items()
                if key.removeprefix('long_').removeprefix('short_') not in parameters}
    config = PressureConfig(**{**defaults, **parameters, 'defaults_version': version})
    if config.execution_model not in ('adaptive', 'legacy'):
        raise ValueError('execution_model must be adaptive or legacy')
    for key in ('volume_filter', 'optimize', 'enable_long', 'enable_short', 'resistance_filter_enabled',
                'size_from_equity'):
        if type(getattr(config, key)) is not bool:
            raise ValueError(f'{key} must be boolean')
    if config.resistance_action not in ('reject', 'wait'):
        raise ValueError('resistance_action must be reject or wait')
    if isinstance(config.resistance_min_room_r, bool):
        raise ValueError('resistance_min_room_r must be a positive number')
    positive(config.resistance_min_room_r, 'resistance_min_room_r')
    for key in ('resistance_lookback_bars', 'resistance_pivot_bars', 'resistance_wait_bars'):
        value = getattr(config, key)
        if type(value) is not int or value < 1:
            raise ValueError(f'{key} must be a positive integer')
    if config.resistance_lookback_bars <= config.resistance_pivot_bars:
        raise ValueError('resistance_lookback_bars must exceed resistance_pivot_bars')
    if type(config.entry_relative_volume_bars) is not int or config.entry_relative_volume_bars < 2:
        raise ValueError('entry_relative_volume_bars must be an integer >= 2')
    for side in SIDES:
        rules = config.rules(side)
        refinements = config.refinements(side)
        if type(refinements.regime_bars) is not int or (refinements.regime_bars != 0 and refinements.regime_bars < 8):
            raise ValueError(f'{side}_regime_bars must be zero or an integer >= 8')
        if refinements.regime_bars and not adaptive:
            raise ValueError('regime detection requires adaptive execution')
        for key, lower in (('regime_min_efficiency', -1.), ('regime_max_failure_rate', 0.)):
            value = getattr(refinements, key)
            if isinstance(value, bool) or not lower <= value <= 1:
                raise ValueError(f'{side}_{key} must be in [{lower}, 1]')
        if (isinstance(refinements.entry_context_min_atr, bool)
                or not math.isfinite(refinements.entry_context_min_atr)):
            raise ValueError(f'{side}_entry_context_min_atr must be finite')
        for key in ('retest_min_taker_share', 'adverse_flow_exit_share'):
            value = getattr(refinements, key)
            minimum = .5 if key == 'adverse_flow_exit_share' else 0.
            if isinstance(value, bool) or not minimum <= value <= 1:
                raise ValueError(f'{side}_{key} must be in [{minimum}, 1]')
        value = refinements.adverse_flow_exit_loss_r
        if isinstance(value, bool) or not 0 < value < 1:
            raise ValueError(f'{side}_adverse_flow_exit_loss_r must be in (0, 1)')
        for key in ('min_box_width_atr', 'min_atr_to_cost', 'peak_stop_arm_r',
                    'min_retest_reclaim_atr', 'max_open_extension_atr', 'min_risk_to_cost',
                    'early_failure_min_progress_r', 'refinement_max_atr_percent',
                    'min_retest_retention', 'profit_lock_arm_r', 'profit_lock_keep_r'):
            value = getattr(refinements, key)
            if isinstance(value, bool) or not math.isfinite(value) or value < 0:
                raise ValueError(f'{side}_{key} must be finite and nonnegative')
        if refinements.min_box_width_atr >= rules.max_box_width_atr:
            raise ValueError(f'{side}_min_box_width_atr must be smaller than max_box_width_atr')
        if isinstance(refinements.peak_stop_fraction, bool) or not 0 < refinements.peak_stop_fraction < 1:
            raise ValueError(f'{side}_peak_stop_fraction must be in (0, 1)')
        if not adaptive and (refinements.min_box_width_atr or refinements.min_atr_to_cost or refinements.peak_stop_arm_r):
            raise ValueError(f'{side} box, cost and peak stop refinements require adaptive execution')
        if refinements.min_retest_retention > 1:
            raise ValueError(f'{side}_min_retest_retention must be in [0, 1]')
        retention = refinements.countertrend_retest_min_retention
        if isinstance(retention, bool) or not 0 <= retention <= 1:
            raise ValueError(f'{side}_countertrend_retest_min_retention must be in [0, 1]')
        if retention and not adaptive:
            raise ValueError(f'{side}_countertrend_retest_min_retention requires adaptive execution')
        efficiency = refinements.countertrend_min_efficiency
        if isinstance(efficiency, bool) or not 0 < efficiency <= 1:
            raise ValueError(f'{side}_countertrend_min_efficiency must be in (0, 1]')
        if 0 < refinements.profit_lock_arm_r <= refinements.profit_lock_keep_r:
            raise ValueError(f'{side}_profit_lock_keep_r must be smaller than profit_lock_arm_r when enabled')
        for phase, components in (('entry', ENTRY_COMPONENTS), ('exit', EXIT_COMPONENTS)):
            threshold = getattr(refinements, f'{phase}_score_threshold')
            if isinstance(threshold, bool) or not 0 <= threshold <= 100:
                raise ValueError(f'{side}_{phase}_score_threshold must be in [0, 100]')
            if threshold and config.execution_model != 'adaptive':
                raise ValueError(f'{side}_{phase}_score_threshold requires adaptive execution')
            weights = {name: getattr(refinements, f'{phase}_weight_{name}') for name in components}
            for name, value in weights.items():
                if isinstance(value, bool) or not 0 <= value <= 100:
                    raise ValueError(f'{side}_{phase}_weight_{name} must be in [0, 100]')
            # Mode A must remain price-only when a scored Mode B is compared with it.
            if phase == 'entry':
                weights = {name: weights[name] for name in ('compression', 'breakout', 'retest')}
            if threshold and not any(weights.values()):
                raise ValueError(f'{side}_{phase}_score_threshold requires a positive applicable weight')
        positive(refinements.entry_relative_volume_full, f'{side}_entry_relative_volume_full')
        for key, minimum in (('trend_ema_bars', 0), ('max_hold_bars', 0), ('exit_invalidation_bars', 1),
                             ('retest_follow_through_bars', 0), ('early_failure_window_bars', 0),
                             ('exit_score_min_bars', 1), ('countertrend_lookback_bars', 2),
                             ('entry_context_bars', 0), ('adverse_flow_exit_bars', 0)):
            value = getattr(refinements, key)
            if type(value) is not int or value < minimum:
                raise ValueError(f'{side}_{key} must be an integer >= {minimum}')
        if type(refinements.net_breakeven_trail) is not bool:
            raise ValueError(f'{side}_net_breakeven_trail must be boolean')
        for key in ('atr_period', 'compression_window', 'range_bars', 'compression_confirm_bars', 'retest_bars'):
            value = getattr(rules, key)
            if type(value) is not int or value < 1:
                raise ValueError(f'{side}_{key} must be a positive integer')
        positive(rules.take_profit_r, f'{side}_take_profit_r')
        for key in ('max_box_width_atr', 'min_breakout_atr', 'retest_tolerance_atr', 'stop_buffer_atr',
                    'min_stop_atr', 'max_entry_risk_atr', 'trail_activation_r', 'trail_atr', 'exit_invalidation_atr'):
            positive(getattr(rules, key), f'{side}_{key}')
        for key in ('max_box_efficiency', 'min_breakout_close_location', 'target_floor_fraction'):
            if not 0 < getattr(rules, key) <= 1:
                raise ValueError(f'{side}_{key} must be in (0, 1]')
        if rules.min_stop_atr >= rules.max_entry_risk_atr:
            raise ValueError(f'{side}_min_stop_atr must be smaller than max_entry_risk_atr')
        if not 0 <= rules.compression_percentile <= 100:
            raise ValueError(f'{side}_compression_percentile must be between 0 and 100')
    for key in ('balance', 'leverage'):
        positive(getattr(config, key), key)
    if config.leverage < 1:
        raise ValueError('leverage must be at least one')
    if isinstance(config.trade_amount_percent, bool) or not 0 < config.trade_amount_percent <= 1:
        raise ValueError('trade_amount_percent must be in (0, 1]')
    positive(config.order_notional, 'position_notional')
    if isinstance(config.side_drawdown_trigger_pct, bool) or not 0 <= config.side_drawdown_trigger_pct < 100:
        raise ValueError('side_drawdown_trigger_pct must be in [0, 100)')
    if isinstance(config.side_drawdown_size_factor, bool) or not 0 < config.side_drawdown_size_factor < 1:
        raise ValueError('side_drawdown_size_factor must be in (0, 1)')
    for key in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h'):
        rate(getattr(config, key), key)
    if not all(0 <= value <= 1 for value in (config.long_buy_share, config.short_buy_share)):
        raise ValueError('buy share thresholds must lie within [0, 1]')
    return config


_search = DirectionalSearch(build_strategy_config)
optimizer_scope_search = _search.scope_search
optimizer_directional_keys = _search.directional_keys


def optimizer_auto_search_space(grid, tune):
    base = _search.candidate_defaults(grid, tune)
    return grid, base, all(optimizer_directional_keys(grid).values())
