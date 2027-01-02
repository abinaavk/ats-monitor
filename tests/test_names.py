"""Every name a function uses exists. Python only notices a missing one when that line runs, which can be the first time on someone's server."""
import builtins
from pathlib import Path
import subprocess
import symtable
import unittest

ROOT = Path(__file__).resolve().parents[1]
ALWAYS = {'__file__', '__name__', '__doc__', '__path__', '__spec__', '__conditional_annotations__'}


def missing(path):
    top = symtable.symtable(path.read_text(), str(path), 'exec')
    defined = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()} | set(dir(builtins)) | ALWAYS
    tables = [top]
    for table in tables:
        tables += table.get_children()
        defined |= {s.get_name() for s in table.get_symbols() if s.is_declared_global() and (s.is_assigned() or s.is_imported())}
    return sorted({f'{path.relative_to(ROOT)}:{t.get_lineno()} {t.get_name()}: {s.get_name()}' for t in tables for s in t.get_symbols()
                   if s.is_global() and s.is_referenced() and s.get_name() not in defined})


class NamesTests(unittest.TestCase):
    maxDiff = None

    def test_every_name_a_function_uses_exists(self):
        files = [ROOT / name for name in subprocess.run(['git', 'ls-files', '*.py', ':!tests'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()]
        self.assertGreater(len(files), 50)
        self.assertEqual([line for path in files if path.exists() for line in missing(path)], [])


if __name__ == '__main__':
    unittest.main()
