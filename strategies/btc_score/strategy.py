"""Prior-channel breakout with four entry votes and three exit votes."""
from dataclasses import replace
from pathlib import Path

from chart_contract import ChartPanel, scored_decision
from strategies._shared.backtest import prepare_research_backtest
from strategies._shared.lifecycle import ResearchStrategy
from strategies.btc_score.config import (
    CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_CAPABILITIES, OPTIMIZER_PROFILE_SOURCES,
    build_strategy_config,
)
from strategies.btc_score.features import ENTRY_VOTES, EXIT_VOTES, VOLUME_PERIOD, prepare_scores
from strategy_workspace import output_session

IDENTIFIER = 'strategies.btc_score.strategy:run'
OUTPUT_SLUG = 'btc_score'
DISPLAY_NAME = 'BTC Score Breakout'
TIMEFRAME = '15m'
DATA_FILE = (Path(__file__).resolve().parents[2] / 'outputs' / 'market' /
             'bitcoin_data_audit_2026-11-12' / 'corrected' /
             'BTCUSDT-futures_um-15m-2020-01-to-2026-09.csv')


class BtcScoreStrategy(ResearchStrategy):
    explain_decisions = True

    def signal_for_side(self, i, side):
        score = self.f[f'entry_score_{side}'][i]
        threshold = self.cfg.entry_score_threshold
        if not score >= threshold:
            return None
        long = side == 'long'
        close = self.market['close_prices'][i]
        boundary = self.f['range_upper' if long else 'range_lower'][i]
        atr = self.f['atr'][i]
        distance_atr = (close - boundary if long else boundary - close) / atr
        if distance_atr > self.cfg.breakout_buffer_atr:
            decision = scored_decision('entry_score', 'ورود امتیازی', int(score), threshold,
                ((code, label, int(self.f[f'{side}_{code}'][i])) for code, label in ENTRY_VOTES.items()))
            return side, 'score_breakout_entry', {'breakout_level': float(boundary),
                'breakout_distance_atr': float(distance_atr), 'breakout_buffer_atr': self.cfg.breakout_buffer_atr,
                'decision': decision}
        return None

    def exit_signal(self, i, position):
        side = position.side
        score = self.f[f'exit_score_{side}'][i]
        threshold = self.cfg.exit_score_threshold
        if score >= threshold:
            decision = scored_decision('exit_score', 'خروج امتیازی', int(score), threshold,
                ((code, label, int(self.f[f'{side}_{code}'][i])) for code, label in EXIT_VOTES.items()))
            return 'score_exit', {'decision': decision}
        return None, {}

    def customize_chart_spec(self, spec):
        overlays = {**spec.overlays, 'exit_upper': self.f['exit_upper'], 'exit_lower': self.f['exit_lower']}
        sides = [side for side in ('long', 'short') if getattr(self.cfg, 'enable_' + side)]
        panels = list(spec.panels)
        for phase, limit in (('entry', 4), ('exit', 3)):
            keys = [f'{phase}_score_{side}' for side in sides]
            if keys:
                panels.append(ChartPanel(f'{phase.title()} score', {key: self.f[key] for key in keys}, (0, limit)))
        return replace(spec, overlays=overlays, panels=tuple(panels), decision_report=True)


create_strategy = BtcScoreStrategy


def required_indicator_warmup(config):
    return 5 * max(config.slow_ema_period, config.atr_period, config.breakout_lookback, VOLUME_PERIOD) + 1


def is_valid_candidate(params):
    try:
        build_strategy_config(params)
        return True
    except (TypeError, ValueError):
        return False


def prepare_backtest(config, start=0, end='latest', **options):
    return prepare_research_backtest(__name__, config, start, end, feature_builder=prepare_scores, **options)


@output_session
def run(tune=None, start=0, end='latest', *, output_dir=None, **options):
    config = build_strategy_config(tune)
    return prepare_backtest(config, start, end, output_dir=output_dir, **options).run(create_strategy(config))
