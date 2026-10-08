"""Compatibility exports; configurations are owned by their strategy packages."""
from strategies._shared.config import RiskConfig, RISK_DOMAINS, build_config
from strategies.trend_pullback.config import TrendPullbackConfig
from strategies.bb_reversion.config import BBReversionConfig
from strategies.squeeze_breakout.config import SqueezeBreakoutConfig
