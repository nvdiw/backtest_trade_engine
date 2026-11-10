"""Prepare and verify a strategy-only extended exit target for stages C/D.

The draft is separate from the running entry experiment. Activation requires
its eight completed entry runs, matching source preimages and successful draft
tests. The parent controller starts a fresh child after activation; no live
worker imports a partially changed strategy.
"""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research import range_staged_revision as prior
from tools.research.range_campaign import dump,sha

P=ROOT/'outputs/range_reversion/staged_evolution_20261024'
D=P/'prepared_exit_revision'
FILES=('config.py','strategy.py')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def prepare():
    D.mkdir(parents=True,exist_ok=True)
    if (D/'manifest.json').exists():
        return
    assert not (P/'stage_03/protocol.json').exists()
    before={name:sha(ROOT/'strategies/range_reversion'/name) for name in FILES}
    assert before==read(P/'prepared_revision/manifest.json')['after_sha256']
    for name in FILES:
        shutil.copyfile(ROOT/'strategies/range_reversion'/name,D/('before_'+name))
    cfg=(ROOT/'strategies/range_reversion/config.py').read_text(encoding='utf-8')
    cfg=prior.replace_once(cfg,'    rejection_profit_giveback: float = 0.5\n',
        '    rejection_profit_giveback: float = 0.5\n'
        '    rejection_exit_extension: float = 1.0\n')
    cfg=prior.replace_once(cfg,"    'rejection_profit_giveback': [0.25, 0.5, 0.75],\n",
        "    'rejection_profit_giveback': [0.25, 0.5, 0.75],\n"
        "    'rejection_exit_extension': [1.0, 1.25, 1.5, 2.0],\n")
    cfg=prior.replace_once(cfg,'    return cfg\n',
        "    if not 1 <= cfg.rejection_exit_extension <= 2:\n"
        "        raise ValueError('Exit extension must be between one and two')\n"
        "    if cfg.rejection_exit_extension != 1 and not cfg.use_rejection_entry:\n"
        "        raise ValueError('Extended reversion targets require rejection entries')\n"
        '    return cfg\n')
    source=(ROOT/'strategies/range_reversion/strategy.py').read_text(encoding='utf-8')
    source=prior.replace_once(source,
        '            self.profit_lock_line = np.full(len(change), np.nan) if self.record else None\n',
        '            self.profit_lock_line = np.full(len(change), np.nan) if self.record else None\n'
        '            self.extended_target_line = np.full(len(change), np.nan) if self.record else None\n')
    source=prior.replace_once(source,
        "            overlays['frozen_reversion_target'] = self.mean_target_line\n",
        "            overlays['frozen_reversion_target'] = self.mean_target_line\n"
        "            if self.cfg.rejection_exit_extension != 1:\n"
        "                overlays['frozen_extended_reversion_target'] = self.extended_target_line\n")
    source=prior.replace_once(source,
        '            self.mean_target_line[context.index] = self.entry_midpoint\n'
        '        super().record_exit(context, receipt, reason, signal, checks)\n',
        '            self.mean_target_line[context.index] = self.entry_midpoint\n'
        '            if self.position is not None:\n'
        '                self.extended_target_line[context.index] = self.reversion_exit_target(self.position)\n'
        '        super().record_exit(context, receipt, reason, signal, checks)\n')
    source=prior.replace_once(source,
        '            self.mean_target_line[context.index] = self.entry_midpoint\n'
        '        yield from super().on_candle(context)\n',
        '            self.mean_target_line[context.index] = self.entry_midpoint\n'
        '            self.extended_target_line[context.index] = self.reversion_exit_target(context.positions[0])\n'
        '        yield from super().on_candle(context)\n')
    source=prior.replace_once(source,'    def exit_reason(self, i, position):\n',
        '    def reversion_exit_target(self, position):\n'
        '        """Known actual entry and frozen signal mean; no future candle data."""\n'
        '        if self.entry_midpoint is None or self.cfg.rejection_exit_extension == 1:\n'
        '            return self.entry_midpoint\n'
        '        return position.entry_price+(self.entry_midpoint-position.entry_price)*self.cfg.rejection_exit_extension\n\n'
        '    def exit_reason(self, i, position):\n')
    source=prior.replace_once(source,
        "            if self.entry_midpoint is not None and direction*(close-self.entry_midpoint) >= 0:\n"
        "                return 'frozen_mean_exit'\n",
        "            target = self.reversion_exit_target(position)\n"
        "            if target is not None and direction*(close-target) >= 0:\n"
        "                return ('frozen_mean_exit' if self.cfg.rejection_exit_extension == 1\n"
        "                        else 'extended_reversion_exit')\n")
    for name,text in (('config.py',cfg),('strategy.py',source)):
        (D/name).write_text(text,encoding='utf-8')
    readme=ROOT/'strategies/range_reversion/README_FA.md'
    documentation=readme.read_text(encoding='utf-8')+'''\n\n## هدف خروج دورتر از میانگین؛ آزمایشی\n\n`rejection_exit_extension=1` خروج روی میانگین ثابت قبلی را دقیقاً حفظ می‌کند. مقادیر ۱٫۲۵، ۱٫۵ و ۲، فاصلهٔ قیمت واقعی ورود تا همان میانگین ثابت را برای هدف خروج بزرگ‌تر می‌کنند. هدف از قیمت واقعی ورود و اطلاعات بسته‌شدهٔ سیگنال ساخته می‌شود؛ خروج اختیاری پس از بسته‌شدن کندل و در بازشدن بعدی اجرا می‌شود. استاپ و تسویه با engine می‌مانند.\n\nحفظ سود اختیاری همچنان پس از پیشرفت نسبت به میانگین اولیه فعال می‌شود؛ بنابراین می‌تواند پیش از رسیدن به هدف دورتر، برگشت قیمت را ببندد. استاپ، خروج شکست رنج، تایم‌اوت، حداکثر نگهداری و هدف محافظتی R همچنان می‌توانند زودتر معامله را ببندند. نسبتِ هدف دورتر، سود محقق‌شده یا افزایش بازده را تضمین نمی‌کند. خط `frozen_extended_reversion_target` روی نمودار قیمت نمایش داده می‌شود.\n\nاین فرضیه در مرحلهٔ خروج و پس از اتمام هشت دور ورود بررسی می‌شود؛ خروج اولیه با ضریب ۱ کنترل مقایسه است. افزایش هدف با ریسک یا اهرم بیشتر انجام نمی‌شود. اندیکاتور تازه‌ای برای آن تعریف نشده است.\n'''
    (D/'README_FA.md').write_text(documentation,encoding='utf-8')
    dump(D/'manifest.json',dict(created_utc=datetime.now(timezone.utc).isoformat(),
        activation_after_stage=2,before_sha256=before,
        after_sha256={n:sha(D/n) for n in FILES},
        before_readme_sha256=sha(readme),after_readme_sha256=sha(D/'README_FA.md'),
        hypothesis='Observed range winners have insufficient payoff after costs relative to losses. Test a farther fixed target alongside original mean exit and optional giveback. Do not assume that farther targets improve realized returns.',
        new_parameter='rejection_exit_extension',domain=[1.,1.25,1.5,2.],
        default=1.,risk_unchanged=True,leverage=5,engine_source_changed=False))


def verify(draft):
    if draft:
        prior.DRAFT=D
        prior.inject_draft()
    names=('tests.test_range_rejection','tests.test_range_reversion',
        'tests.test_range_indicators','tests.test_range_protective_target','tests.test_range_staged')
    suite=unittest.TestLoader().loadTestsFromNames(names)
    spec=importlib.util.spec_from_file_location('range_exit_extension_checks',D/'test_range_exit_extension.py')
    module=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    suite.addTests(unittest.TestLoader().loadTestsFromModule(module))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    assert result.wasSuccessful()
    from strategies.range_reversion import strategy as plugin
    params=read(P/'starting_params.json')
    expected=read(ROOT/'outputs/range_reversion/followthrough_learning_5000_20261024/native_selector_control/evaluation.json')['scenarios']
    equal={}
    for window,bounds in dict(train=('2018-01-01','2025-01-01'),
        validation=('2025-01-01','2026-01-01'),secondary=('2026-01-01','2026-10-01'),
        full=('2018-01-01','2026-10-01')).items():
        actual=plugin.run({**params,'optimize':True},*bounds)
        equal[window]={k:actual[k]==expected[window][k] for k in (
            'total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance')}
        assert all(equal[window].values()),(window,equal[window])
    dump(D/('draft_validation.json' if draft else 'activated_validation.json'),dict(
        tests=result.testsRun,errors=len(result.errors),failures=len(result.failures),
        disabled_feature_parity=equal,test_sha256=sha(D/'test_range_exit_extension.py'),
        source_sha256={n:sha(D/n) for n in FILES}))


def activate():
    assert (P/'stage_02/completed.json').exists()
    amendment=read(P/'protocol_amendments/extended_exit_from_stage_03.json')
    assert amendment['manifest_sha256']==sha(D/'manifest.json')
    assert amendment['draft_validation_sha256']==sha(D/'draft_validation.json')
    assert amendment['grid_preflight_sha256']==sha(D/'grid_preflight.json')
    m=read(D/'manifest.json')
    validation=read(D/'draft_validation.json')
    assert validation['tests']==51 and validation['errors']==validation['failures']==0
    assert validation['source_sha256']==m['after_sha256']
    assert validation['test_sha256']==sha(D/'test_range_exit_extension.py')
    for name in FILES:
        assert sha(ROOT/'strategies/range_reversion'/name) in (m['before_sha256'][name],m['after_sha256'][name])
        assert sha(D/name)==m['after_sha256'][name]
    before_package=read(P/'stage_02/protocol.json')['source_sha256']
    for relative,digest in before_package.items():
        if Path(relative).name not in FILES:
            assert sha(ROOT/relative)==digest,relative
    readme=ROOT/'strategies/range_reversion/README_FA.md'
    assert sha(readme) in (m['before_readme_sha256'],m['after_readme_sha256'])
    assert sha(D/'README_FA.md')==m['after_readme_sha256']
    test=ROOT/'tests/test_range_exit_extension.py'
    assert not test.exists() or sha(test)==sha(D/'test_range_exit_extension.py')
    for name in FILES:
        shutil.copyfile(D/name,ROOT/'strategies/range_reversion'/name)
    shutil.copyfile(D/'README_FA.md',readme)
    shutil.copyfile(D/'test_range_exit_extension.py',test)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=('prepare','verify-draft','activate','verify-active'))
    args=parser.parse_args()
    for path in (D,ROOT/'outputs/_tmp'):
        path.mkdir(parents=True,exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'),TMP=str(ROOT/'outputs/_tmp'),PYTHONUTF8='1')
    if args.phase=='prepare':
        prepare()
    elif args.phase=='activate':
        activate()
    else:
        verify(args.phase=='verify-draft')


if __name__=='__main__':
    main()
