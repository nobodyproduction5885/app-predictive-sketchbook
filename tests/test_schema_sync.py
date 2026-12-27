"""The distributed schemas must describe exactly the implemented request contracts."""
import importlib.util
import json
from pathlib import Path


def test_distributed_schemas_match_authoritative_models():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location('schema_generator', root / 'scripts/generate-schemas.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name, model in module.MODELS.items():
        expected = {'$schema': 'https://json-schema.org/draft/2020-12/schema', **model.model_json_schema()}
        actual = json.loads((root / 'schemas' / (name + '.schema.json')).read_text())
        assert actual == expected, f'{name} drifted; regenerate schemas and review the contract change.'
