"""The generic HF module remains importable without optional training packages."""

import os
import subprocess
import sys


def test_hf_module_import_does_not_load_training_libraries():
    script = """
import importlib.abc
import sys
class NoTrainingImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'torch', 'transformers', 'ray', 'verl'}:
            raise AssertionError(f'unexpected eager import: {fullname}')
sys.meta_path.insert(0, NoTrainingImports())
from alphacore.inference.huggingface import GenerationOutput, HFServerActor
assert GenerationOutput([1, 2], 'length').token_ids == [1, 2]
assert HFServerActor.__module__ == 'alphacore.inference.huggingface'
"""
    subprocess.run([sys.executable, "-c", script], env=dict(os.environ), check=True)
