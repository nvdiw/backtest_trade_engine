"""MA chart series and read-only explanations of recorded fills."""
import numpy as np

from chart_contract import ChartSpec, ChartPanel, execution_details, rule_decision, scored_decision
from generate_reason_text import generate_close_reason_text, generate_entry_reason_text
from .config import ma_phase_config


def chart_spec(config, directions, overlays, volume, *, entry_scores=None, exit_scores=None):
    entry_scores = entry_scores or {}
    exit_scores = exit_scores or {}
    series = {key: {} for key in ('RSI', 'ADX', 'ATR', 'Volume average')}
    scores = {}
    thresholds = {'entry': {}, 'exit': {}}
    for side, cfg, arrays in directions:
        direction = side.lower()
        if not getattr(config, direction + '_enabled'):
            continue
        for phase, values in (('entry', entry_scores), ('exit', exit_scores)):
            if direction in values:
                name = f'{direction}_{phase}_score'
                scores[name] = values[direction]
                thresholds[phase][name + '_threshold'] = getattr(cfg, f'{phase}_score_threshold')
        for panel, key, period in (('RSI', 'rsi_list', cfg.period_rsi),
                                   ('ADX', 'adx', cfg.period_adx),
                                   ('ATR', 'atr', cfg.period_atr),
                                   ('ATR', 'atr_ma', cfg.period_atr_ma),
                                   ('Volume average', 'vol_avg_15_list', cfg.period_vol_avg)):
            series[panel][f'{side} {key} ({period})'] = arrays[key]
    panels = [ChartPanel(name, values, (0, 100) if name in ('RSI', 'ADX') else None)
              for name, values in series.items() if values]
    if scores:
        guides = {}
        for phase, levels in thresholds.items():
            if len(levels) > 1 and len(set(levels.values())) == 1:
                levels = {f'{phase}_score_threshold': next(iter(levels.values()))}
            guides.update({name: np.full(len(volume), value, dtype=float) for name, value in levels.items()})
        panels.insert(0, ChartPanel('Entry / Exit Scores', {**guides, **scores},
            series_styles={**dict.fromkeys(guides, 'dashed'),
                           **{name: 'points' for name in scores if name.endswith('_exit_score')}},
            description='خط‌ها امتیاز ورود، نقطه‌ها بالاترین امتیاز خروجِ پوزیشن‌های ارزیابی‌شده و خط‌چین‌ها '
                        'آستانه‌اند. ▲ اجرای ورود · × اجرای خروج',
            trade_scores=True))
    panels.append(ChartPanel('Volume', {'volume': volume}))
    return ChartSpec(overlays, tuple(panels), notes='MA closed-candle decisions; next-open fills. '
        'Liquidation uses the engine’s protective execution policy. All times are UTC.',
        decision_report=True)


def percent(fraction):
    return f'{fraction * 100:.12g}%'


def score_decision(reasons, total, threshold, side, config, *, phase):
    long = side == 'long'
    if phase == 'exit':
        cfg = ma_phase_config(config, 'exit')
        ema = f'EMA({cfg.ema_16_period})'
        ma = f'MA({cfg.ma_50_period})'
        against = 'پایین‌تر از' if long else 'بالاتر از'
        labels = {
            'loss_1': f'محافظ زیان در افت {percent(cfg.loss_exit_pct_1)} از سطح محافظ',
            'loss_2': f'محافظ زیان در افت {percent(cfg.loss_exit_pct_2)} از سطح محافظ',
            'profit_1': f'محافظ سود در بازده {percent(cfg.profit_exit_pct_1)} قیمت',
            'profit_2': f'محافظ سود در بازده {percent(cfg.profit_exit_pct_2)} قیمت',
            'ema_slope': f'ضعف شیب {ema}',
            'ema_alignment': f'{ema} {against} {ma}',
            'ma_trend': f'MA({cfg.ma_100_period}) {against}' + (' یا برابر با' if not long else '')
                        + f' MA({cfg.ma_200_period})',
            'trailing': f'بازگشت {percent(cfg.trail_retrace_pct)} از بهترین قیمت',
            'adx': f'تضعیف ADX زیر {cfg.adx_exit_threshold:g}',
            'opposite_candle': f'کندل مخالف قوی · بدنه حداقل {cfg.opposite_atr_body_mult:g} ATR',
            'post_cross': 'جریمهٔ خروج پس از تقاطع و حرکت تند',
        }
        title, kind = 'خروج امتیازی MA', 'ma_exit_score'
    else:
        ema = f'EMA({config.ema_16_period})'
        ma = f'MA({config.ma_50_period})'
        direction = 'بالاتر از' if long else 'پایین‌تر از'
        ema_relation = direction if long else direction + ' یا برابر با'
        trend_relation = direction + ' یا برابر با' if long else direction
        labels = {
            'cross': f'تأیید تقاطع {"صعودی" if long else "نزولی"} {direction} {ema}',
            'ema_alignment': f'{ema} {ema_relation} {ma}',
            'ma_trend': f'MA({config.ma_100_period}) {trend_relation} MA({config.ma_200_period})',
            'momentum': 'قدرت حرکت قیمت · فاصلهٔ میانگین‌ها یا حرکت کندل',
            'adx': f'ADX حداقل {config.entry_adx_threshold:g}',
            'volume': f'حجم حداقل {config.volume_spike_multiplier:g} برابر میانگین',
            'late_entry': 'جریمهٔ ورود دیرهنگام · کشیدگی قیمت و تضعیف حرکت',
        }
        title, kind = 'ورود امتیازی MA', 'ma_entry_score'
    return scored_decision(kind, title, total, threshold,
                           ((code, labels[code], points) for code, points in reasons))


def rsi_exit_decision(side, threshold, take_profit, stop_loss, *, rsi_hit, target_hit, stop_hit):
    direction = 'بالاتر از یا برابر با' if side == 'long' else 'پایین‌تر از یا برابر با'
    tests = (
        (rsi_hit, 'rsi_threshold', f'RSI {direction} {threshold:g}'),
        (target_hit, 'take_profit', f'هدف سود {percent(take_profit)} نسبت به قیمت ورود'),
        (stop_hit, 'stop_loss', f'حد زیان {percent(stop_loss)} نسبت به قیمت ورود'),
    )
    return rule_decision('rsi_exit', 'خروج شرطی RSI',
                         [(code, label) for hit, code, label in tests if hit])


def scale_decision(trigger, side, config, reasons, score):
    if trigger == 'loss':
        return rule_decision('scale_loss', 'ورود پله‌ای در زیان',
                             [('price_move', f'حرکت نامطلوب {percent(config.scale_entry_loss_trigger_pct)} نسبت به ورود اول')])
    label = 'ورود پله‌ای در سود'
    trigger_text = f'حرکت مطلوب {percent(config.scale_entry_profit_trigger_pct)} نسبت به ورود اول'
    decision = rule_decision('scale_profit', label, [('price_move', trigger_text)])
    if config.profit_scale_entry_filter_enabled:
        relation = 'بالاتر از' if side == 'long' else 'پایین‌تر از'
        labels = {
            'ema_alignment': f'EMA({config.ema_16_period}) {relation} MA({config.ma_50_period})',
            'ma_trend': f'MA({config.ma_100_period}) {relation} MA({config.ma_200_period})',
            'momentum': 'کندل هم‌جهت و حرکت نسبت به بسته‌شدن قبلی',
            'atr': f'نسبت ATR به میانگین حداقل {config.profit_scale_entry_atr_ratio_min:g}',
            'volume': f'حجم حداقل {config.volume_spike_multiplier:g} برابر میانگین',
        }
        decision.update(score=score, threshold=config.profit_scale_entry_min_score)
        decision['components'].extend(dict(code=code, label=labels[code], points=points)
                                      for code, points in reasons)
    return decision


def fill_recorder(prepared, events):
    """Associate the decision and its execution details with the exact receipt."""
    def record(receipt, kind, bar, decision, *, signal_bar=None):
        if receipt.result is None or receipt.position is None:
            return
        position = receipt.position
        result = execution_details(receipt.result)
        if receipt.result.get('liquidated') and decision['kind'] != 'liquidation':
            decision = rule_decision('liquidation', 'خروج اجباری · لیکویید', (
                ('liquidation', 'قیمت بازشدن کندل از حد لیکویید عبور کرد'),
            ))
            signal_bar = None
        opened = kind == 'open'
        price = position.entry_price if opened else result['close_price']
        timestamp = position.open_time_value if opened else result['close_time_value']
        lines = [decision['label']]
        for item in decision['components']:
            points = item.get('points')
            lines.append(f"{points:+g} | {item['label']}" if points is not None else item['label'])
        if 'score' in decision:
            lines += [f"جمع امتیاز: {decision['score']:g}", f"آستانه: {decision['threshold']:g}"]
        if decision.get('batch_size', 1) > 1:
            lines.append(f"خروج گروهی · سیگنال از معاملهٔ {decision['trigger_trade_id']}")
        formatter = generate_entry_reason_text if opened else generate_close_reason_text
        lines += ['', formatter(position.trade_id, {**position.to_dict(), **result})]
        tooltip = '\n'.join(lines)
        prefix = position.side + '_' + kind
        if prepared.get(prefix + '_points') is not None:
            prepared[prefix + '_points'].append((bar, price))
        if prepared.get(prefix + '_reasons') is not None:
            prepared[prefix + '_reasons'][bar] = tooltip
        events.append(dict(kind=kind, side=position.side, bar=bar, price=price,
            reason='liquidation_exit' if decision['kind'] == 'liquidation' else position.reason,
            execution_time=timestamp, trade_id=position.trade_id, position=position.to_dict(),
            result=result, signal_bar=signal_bar,
            signal_time=None if signal_bar is None else str(receipt.context.timestamp),
            decision=decision, tooltip=tooltip))
    return record
