"""Strategy votes and causal regime state; no indicators or trading ledger."""
import math

import numpy as np


ENTRY_PARTS = ('rsi', 'close', 'confirmation', 'reward', 'calm')
EXIT_PARTS = ('drift', 'efficiency', 'stall', 'opposite', 'giveback')


def weighted(votes, cfg, prefix, names):
    weights = [getattr(cfg, prefix + name + '_weight') for name in names]
    return sum(votes[name] * weight for name, weight in zip(names, weights)) * (100. / sum(weights))


def entry_vectors(strategy, ready):
    """Only completed candles. Economic and structural gates run afterwards."""
    s, cfg = strategy, strategy.cfg
    f, m = s.f, s.market
    close, opening, high, low = (m[key+'_prices'] for key in ('close','open','high','low'))
    previous = np.roll(close, 1)
    span = high-low
    rsi, prior_rsi = f['rejection_rsi'], np.roll(f['rejection_rsi'], 1)
    calm = ((f['adx'] <= .75*cfg.max_adx)
            & (f['rejection_efficiency'] <= .75*cfg.rejection_max_efficiency)
            & (np.abs(f['rejection_drift_atr']) <= .75*cfg.max_mean_drift_atr))
    hurdle = max(cfg.min_target_percent, s.projected_cost_hurdle())
    masks, scores = {}, {}
    s.followthrough_levels = {}
    if cfg.use_adaptive_rejection_location:
        confidence = f['range_confidence']
        ramp = np.clip((confidence-cfg.adaptive_location_confidence)
                       / (100.-cfg.adaptive_location_confidence), 0., 1.)
        adaptive_fraction = (cfg.adaptive_location_min_band_fraction
            + ramp*(cfg.adaptive_location_max_band_fraction-cfg.adaptive_location_min_band_fraction))
        s.f['adaptive_rejection_band_fraction'] = adaptive_fraction
    else:
        adaptive_fraction = None
    for side, direction in (('long',1),('short',-1)):
        band = f['rejection_lower' if direction==1 else 'rejection_upper']
        extreme = low if direction==1 else high
        if adaptive_fraction is None:
            touch = ((extreme <= band) | (previous <= np.roll(band,1)) if direction==1
                     else (extreme >= band) | (previous >= np.roll(band,1)))
        else:
            mean = f['rejection_mean']
            # Build a setup-time threshold here; the full setup mask is shifted
            # to the confirmation candle below when follow-through is required.
            fraction = adaptive_fraction
            threshold = (mean-fraction*(mean-band) if direction==1
                         else mean+fraction*(band-mean))
            touch = ((extreme <= threshold) | (previous <= np.roll(threshold,1)) if direction==1
                     else (extreme >= threshold) | (previous >= np.roll(threshold,1)))
        base = (ready & (span>0) & touch & (direction*(close-opening)>0)
                & (direction*(close-previous)>0) & (direction*(close-band)>=0))
        location = np.divide(close-low if direction==1 else high-close, span,
                             out=np.zeros(len(close)),where=span>0)
        oscillator = ((np.minimum(rsi,prior_rsi)<=cfg.rejection_rsi_limit) & (rsi>prior_rsi)
                      if direction==1 else
                      (np.maximum(rsi,prior_rsi)>=100-cfg.rejection_rsi_limit) & (rsi<prior_rsi))
        votes = dict(rsi=oscillator, close=location>=cfg.rejection_close_fraction, calm=calm)
        if cfg.rejection_require_followthrough:
            # Setup is the previous completed candle; today's close confirms it.
            base = np.roll(base,1) & ready & (direction*(close-opening)>0) & (direction*(close-previous)>0)
            votes = {name:np.roll(value,1) for name,value in votes.items()}
            prior_extreme = np.roll(high if direction==1 else low,1)
            level = (prior_extreme if cfg.rejection_followthrough_fraction==1 else
                     previous+cfg.rejection_followthrough_fraction*(prior_extreme-previous))
            level = level+direction*cfg.rejection_followthrough_atr*np.roll(f['atr'],1)
            s.followthrough_levels[side] = level
            votes['confirmation'] = direction*(close-level)>0
        else:
            votes['confirmation'] = direction*(close-previous)>=.1*f['atr']
        votes['reward'] = np.divide(direction*(f['rejection_mean']-close),close,
            out=np.zeros(len(close)),where=close>0)*100 >= 1.5*hurdle
        score = weighted(votes,cfg,'entry_',ENTRY_PARTS)
        masks[side] = base & (score>=cfg.entry_score_threshold)
        if len(close):
            masks[side][0] = False
        scores[side] = np.where(ready,score,np.nan)
    s.f.update(entry_score_long=scores['long'],entry_score_short=scores['short'])
    return masks['long'], masks['short']


def entry_scalar(s, i, side):
    """Independent scalar pattern/vote reference for vector parity checks."""
    cfg, direction = s.cfg, 1 if side=='long' else -1
    j = i-1 if cfg.rejection_require_followthrough else i
    names=('atr','adx','rejection_mean','rejection_upper','rejection_lower',
           'rejection_efficiency','rejection_rsi','rejection_drift_atr')
    if cfg.use_rejection_structure:
        names+=('rejection_structure_low','rejection_structure_high','rejection_width_growth')
    if not s.ready(j,names):
        return False,0.,{}
    m=s.market
    opening,high,low,close=(m[key+'_prices'][j] for key in ('open','high','low','close'))
    previous=m['close_prices'][j-1]
    band=s.value('rejection_lower' if direction==1 else 'rejection_upper',j)
    prior_band=s.value('rejection_lower' if direction==1 else 'rejection_upper',j-1)
    if cfg.use_adaptive_rejection_location:
        confidence=s.value('range_confidence',j)
        ramp=max(0.,min(1.,(confidence-cfg.adaptive_location_confidence)
                        /(100.-cfg.adaptive_location_confidence)))
        fraction=(cfg.adaptive_location_min_band_fraction+ramp*(
            cfg.adaptive_location_max_band_fraction-cfg.adaptive_location_min_band_fraction))
        mean=s.value('rejection_mean',j)
        threshold=(mean-fraction*(mean-band) if direction==1 else mean+fraction*(band-mean))
        prior_confidence=s.value('range_confidence',j-1)
        prior_ramp=max(0.,min(1.,(prior_confidence-cfg.adaptive_location_confidence)
                              /(100.-cfg.adaptive_location_confidence)))
        prior_fraction=(cfg.adaptive_location_min_band_fraction+prior_ramp*(
            cfg.adaptive_location_max_band_fraction-cfg.adaptive_location_min_band_fraction))
        prior_mean=s.value('rejection_mean',j-1)
        prior_threshold=(prior_mean-prior_fraction*(prior_mean-prior_band) if direction==1
                         else prior_mean+prior_fraction*(prior_band-prior_mean))
        touched=(low<=threshold or previous<=prior_threshold) if direction==1 else (high>=threshold or previous>=prior_threshold)
    else:
        touched=(low<=band or previous<=prior_band) if direction==1 else (high>=band or previous>=prior_band)
    width=high-low
    valid=(width>0 and touched and direction*(close-opening)>0
           and direction*(close-previous)>0 and direction*(close-band)>=0
           and s.value('adx',j)<=cfg.max_adx
           and s.value('rejection_efficiency',j)<=cfg.rejection_max_efficiency
           and abs(s.value('rejection_drift_atr',j))<=cfg.max_mean_drift_atr)
    rsi,prior=s.value('rejection_rsi',j),s.value('rejection_rsi',j-1)
    votes=dict(rsi=(min(rsi,prior)<=cfg.rejection_rsi_limit and rsi>prior if direction==1
                    else max(rsi,prior)>=100-cfg.rejection_rsi_limit and rsi<prior),
        close=(width>0 and (close-low if direction==1 else high-close)/width>=cfg.rejection_close_fraction),
        calm=(s.value('adx',j)<=.75*cfg.max_adx
              and s.value('rejection_efficiency',j)<=.75*cfg.rejection_max_efficiency
              and abs(s.value('rejection_drift_atr',j))<=.75*cfg.max_mean_drift_atr))
    now=m['close_prices'][i]
    if cfg.rejection_require_followthrough:
        valid=valid and direction*(now-m['open_prices'][i])>0 and direction*(now-close)>0
        votes['confirmation']=direction*(now-s.followthrough_level(i,side))>0
    else:
        votes['confirmation']=direction*(now-previous)>=.1*s.value('atr',i)
    votes['reward']=direction*(s.value('rejection_mean',i)-now)/now*100>=1.5*max(
        cfg.min_target_percent,s.projected_cost_hurdle())
    score=float(weighted(votes,cfg,'entry_',ENTRY_PARTS))
    return bool(valid and score>=cfg.entry_score_threshold),score,{k:bool(v) for k,v in votes.items()}


def exit_vote(s, i, position):
    cfg=s.cfg
    direction=1 if position.side=='long' else -1
    close=s.market['close_prices'][i]
    entry=(position.entry_index,position.side,position.entry_price)
    if s.reversion_peak_entry!=entry:
        s.reversion_peak,s.reversion_peak_entry=0.,entry
    gain=direction*(close-position.entry_price)
    s.reversion_peak=max(s.reversion_peak,gain)
    reward=direction*(s.entry_midpoint-position.entry_price) if s.entry_midpoint is not None else 0.
    held=i-position.entry_index+1
    # Only an entry-quality / exit-signal hurdle; settlement belongs to engine.
    cost=position.entry_price*(2*(cfg.fee_rate+cfg.slippage_rate)+cfg.funding_rate_per_8h*held/32)
    votes=dict(drift=direction*s.value('rejection_drift_atr',i)<-.5*cfg.max_mean_drift_atr,
        efficiency=s.value('rejection_efficiency',i)>cfg.rejection_escape_efficiency,
        stall=held>=cfg.rejection_stall_bars and gain<max(0.,reward)*.25,
        opposite=(direction*(close-s.market['open_prices'][i])<-.25*s.value('atr',i)
                  and direction*(close-s.market['close_prices'][i-1])<0),
        giveback=(reward>0 and s.reversion_peak>=reward*cfg.rejection_profit_activation
                  and cost<gain<=s.reversion_peak*(1-cfg.rejection_profit_giveback)))
    score=float(weighted(votes,cfg,'exit_',EXIT_PARTS))
    return score,{name:bool(value) for name,value in votes.items()}


def persistent_range(confidence, width_growth, gaps, cfg):
    """Hysteresis and consecutive confirmation; past-only sequential state."""
    active=False
    streak=0
    until=-1
    allowed=np.zeros(len(confidence),dtype=bool)
    quarantined=np.zeros(len(confidence),dtype=bool)
    for i,score in enumerate(confidence):
        if gaps[i] or not math.isfinite(float(score)):
            active=False
            streak=0
            until=i+cfg.regime_quarantine_bars
            quarantined[i]=True
            continue
        shock=math.isfinite(float(width_growth[i])) and width_growth[i]>cfg.regime_width_break
        if score<=cfg.regime_exit_threshold or shock:
            active=False
            streak=0
            until=i+cfg.regime_quarantine_bars
        elif score>=cfg.regime_enter_threshold:
            streak+=1
            if streak>=cfg.regime_confirm_bars and i>=until:
                active=True
        else:
            streak=0
        quarantined[i]=i<until
        allowed[i]=active and not quarantined[i]
    return allowed,quarantined


def prepare_regime(s):
    cfg,f=s.cfg,s.f
    weights=[cfg.regime_adx_weight,cfg.regime_efficiency_weight,
             cfg.regime_drift_weight,cfg.regime_width_weight]
    width=f.get('rejection_width_growth',np.full(len(f['atr']),np.nan))
    parts=[np.clip(1-f['adx']/(1.5*cfg.max_adx),0,1),
           np.clip(1-f['rejection_efficiency']/(1.5*cfg.rejection_max_efficiency),0,1),
           np.clip(1-np.abs(f['rejection_drift_atr'])/(1.5*cfg.max_mean_drift_atr),0,1),
           np.clip(1-np.maximum(width-1,0)/max(.01,cfg.regime_width_break-1),0,1)]
    score=sum(part*weight for part,weight in zip(parts,weights))*(100./sum(weights))
    times=np.asarray(s.market['open_time_ns'])
    gaps=np.r_[True,np.diff(times)!=900_000_000_000]
    allowed,quarantine=persistent_range(score,width,gaps,cfg)
    s.f.update(range_confidence=score,range_state=allowed.astype(float)*100,
               regime_quarantine=quarantine.astype(float)*100)
    s.regime_masks={}
    for side,direction in (('long',1),('short',-1)):
        aligned=(~quarantine & (direction*f['rejection_drift_atr']>0)
                 & (f['adx']>.75*cfg.max_adx)
                 & (f['rejection_efficiency']>.75*cfg.rejection_max_efficiency))
        s.regime_masks[side]=allowed | (aligned & cfg.allow_aligned_trend)
