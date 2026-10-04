"""Author-owned numeric, boolean, categorical and inactive domains."""
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class ProbeConfig:
    period: int = 3
    active: bool = True
    style: str = 'early'
    optimize: bool = False

CANONICAL_PARAMETER_DOMAINS = {'period':[2,3,4,5], 'active':[False,True], 'style':['early','late']}
OPTIMIZER_PROFILE_SOURCES = {name:Path(__file__).with_name('generic_probe_profile.json') for name in ('focused','full')}

def build_strategy_config(tune=None):
    config=ProbeConfig(**dict(tune or {}))
    for key, domain in CANONICAL_PARAMETER_DOMAINS.items():
        value=getattr(config,key)
        if value not in domain or (key=='active' and type(value) is not bool) or (key=='period' and type(value) is not int):
            raise ValueError(f'{key}: {value!r} outside canonical domain {domain}')
    return config

def is_valid_candidate(params):
    try: build_strategy_config(params); return True
    except (ValueError,TypeError): return False

def canonicalize_candidate(params, baseline):
    return {**params,'period':params.get('period',3) if params.get('active',True) else baseline.get('period',3)}
