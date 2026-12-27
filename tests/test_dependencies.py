"""Lock coherence and a no-network regression for the Windows StaticFiles advisory."""
from pathlib import Path
import tomllib
from unittest.mock import patch

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
import pytest
from starlette.staticfiles import StaticFiles


def test_project_dependency_inputs_match_locks():
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    for declared, filename in (
        (project['dependencies'], 'requirements.lock'),
        (project['optional-dependencies']['dev'], 'requirements-dev.lock'),
    ):
        locked = {}
        for line in (root / filename).read_text(encoding='utf-8').splitlines():
            if line.strip() and not line.startswith('#'):
                requirement = Requirement(line)
                locked[canonicalize_name(requirement.name)] = requirement.specifier
        for line in declared:
            requirement = Requirement(line)
            assert locked[canonicalize_name(requirement.name)] == requirement.specifier


@pytest.mark.parametrize('path', [r'\\invalid.example\share\file', '//invalid.example/share/file'])
def test_static_files_reject_unc_before_filesystem_resolution(tmp_path, path):
    static = StaticFiles(directory=tmp_path)
    # Never contact a UNC host, even if this test is run against a vulnerable pin.
    with patch('starlette.staticfiles.os.path.realpath', side_effect=AssertionError('Must not resolve UNC')):
        assert static.lookup_path(path) == ('', None)
