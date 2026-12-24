import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from ie_vat_validation_claim_audit.audit import audit, claims, evidence, prose


class AuditTests(unittest.TestCase):
    def test_claims(self):
        for subject in ('Irish VAT number', 'Ireland VAT', 'ie.vat'):
            self.assertEqual(claims('We validate ' + subject), (True, False))
            self.assertEqual(claims(subject + ' is verified'), (True, False))
            self.assertEqual(claims('We do not check ' + subject), (False, True))
        for text in ('We validate VAT number', 'We check tax number', 'We validate IE'):
            self.assertEqual(claims(text), (False, False))
        self.assertEqual(claims(prose('```python\nvalidate Irish VAT\n```\n~~~\ncheck ie.vat\n~~~')), (False, False))

    def test_evidence(self):
        for source in ('import stdnum.ie.vat\nstdnum.ie.vat.validate(x)', 'import stdnum.ie.vat as c\nc.is_valid(x)', 'from stdnum.ie import vat as c\nc.validate(x)', 'from stdnum.ie.vat import validate as v\nv(x)', 'validate_ie_vat(x)', 'is_valid_ie_vat(x)', 'check_irish_vat(x)', 'verify_ireland_vat(x)'):
            self.assertTrue(evidence(source), source)
        for source in ('from stdnum.ie.vat import validate as v\nv = other\nv(x)', 'from stdnum.ie import vat as c\nc = other\nc.validate(x)', 'validate_ie_vat = other\nvalidate_ie_vat(x)', 'broken !'):
            self.assertFalse(evidence(source), source)
        for module in ('stdnum.ie.pps', 'stdnum.hu.anum', 'stdnum.gb.vat', 'stdnum.vatin', 'stdnum.gr.vat'):
            package, name = module.rsplit('.', 1)
            for source in ('import %s\n%s.validate(x)' % (module, module), 'import %s as c\nc.is_valid(x)' % module, 'from %s import validate as validate_ie_vat\nvalidate_ie_vat(x)' % module, 'from %s import %s as c\nc.validate(x)' % (package, name)):
                self.assertFalse(evidence(source), source)

    def test_findings_and_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'README.md').write_text('We validate Irish VAT.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'tests').mkdir()
            (root / 'tests/test_sample.py').write_text('from stdnum.ie.vat import validate\nvalidate(x)\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            cmd = [sys.executable, '-m', 'ie_vat_validation_claim_audit', 'audit', temp]
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
            def run(*args):
                return subprocess.run(cmd + list(args), env=env, text=True, capture_output=True)
            finding = 'documented-ie-vat-validation-claim-false'
            self.assertEqual(run().returncode, 1)
            self.assertEqual(run('--ignore', finding).returncode, 0)
            self.assertEqual(json.loads(run('--json', '--verbose').stdout)['findings'][0]['id'], finding)
            (root / 'README.md').write_text('It does not validate Irish VAT.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            (root / 'app.py').write_text('from stdnum.ie.vat import is_valid\nis_valid(x)\n')
            self.assertEqual(audit(root)['findings'][0]['id'], 'documented-no-ie-vat-validation-claim-false')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'README.md').write_text('We check Irish VAT.\n')
            self.assertFalse(audit(root)['findings'])
            self.assertEqual(run('--bad').returncode, 2)
            self.assertEqual(subprocess.run(cmd[:-1] + [str(root / 'missing')], env=env, capture_output=True).returncode, 2)

    def test_self_audit_and_version(self):
        self.assertFalse(audit(ROOT)['findings'])
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, '-m', 'ie_vat_validation_claim_audit', '--version'], env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, '0.1.0'))
        for args in (['audit', str(ROOT)], [str(ROOT)]):
            result = subprocess.run([sys.executable, '-m', 'ie_vat_validation_claim_audit'] + args, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(importlib.util.find_spec('stdnum'), 'python-stdnum not installed')
class LiveFacts(unittest.TestCase):
    def test_interface(self):
        import pkgutil
        import stdnum.ie
        from stdnum.ie import vat
        self.assertEqual({'pps', 'vat'}, {m.name for m in pkgutil.iter_modules(stdnum.ie.__path__)})
        for name in ('compact', 'calc_check_digit', 'validate', 'is_valid', 'convert'):
            self.assertTrue(callable(getattr(vat, name)))
        for name in ('format', 'checksum', 'calc_check_digits', 'info', 'split', 'mask', 'get_type'):
            self.assertFalse(hasattr(vat, name), name)

    def test_valid_and_errors(self):
        from stdnum.ie import vat
        from stdnum.exceptions import InvalidFormat, InvalidLength, InvalidChecksum
        for value, expected in (('IE 6433435F', '6433435F'), ('6433435OA', '6433435OA'), ('8D79739I', '8D79739I'), ('8+79739I', '8+79739I'), ('8*79739I', '8*79739I'), ('0000000W', '0000000W'), ('ie6433435f', '6433435F'), ('643-3435F', '6433435F'), ('６４３３４３５F', '6433435F')):
            with self.subTest(value=value):
                self.assertEqual(vat.validate(value), expected)
                self.assertTrue(vat.is_valid(value))
        cases = ((InvalidFormat, ('', ' ', 'IE', '8?79739J', 'ABCDEFGH', '1111111?', '6433435FXX')), (InvalidLength, ('6433435', '643343')), (InvalidChecksum, ('6433435E', '6433435W', '6433435FF', '1F23456T')))
        for error, values in cases:
            for value in values:
                with self.subTest(value=value):
                    with self.assertRaises(error):
                        vat.validate(value)
                    self.assertFalse(vat.is_valid(value))

    def test_compact(self):
        from stdnum.ie import vat
        for value, expected in (('IE 6433435F', '6433435F'), ('ie6433435f', '6433435F'), ('IEIE6433435F', 'IE6433435F'), ('', ''), ('IE', ''), ('643_3435F', '643_3435F'), ('643.3435F', '643.3435F'), ('+6433435F', '+6433435F')):
            self.assertEqual(vat.compact(value), expected)

    def test_check_digit_and_convert(self):
        from stdnum.ie import vat
        for value, expected in (('6433435', 'F'), ('6433435A', 'O'), ('', 'W'), ('123', 'P')):
            self.assertEqual(vat.calc_check_digit(value), expected)
        for value in ('abcdefg', '64334355'):
            with self.assertRaises(ValueError):
                vat.calc_check_digit(value)
        for value, expected in (('1F23456T', '0234561T'), ('IE1F23456T', '0234561T'), ('6433435F', '6433435F'), ('6433435OA', '6433435OA'), ('', ''), ('123', '123')):
            self.assertEqual(vat.convert(value), expected)
