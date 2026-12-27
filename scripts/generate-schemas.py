"""Regenerate external JSON Schemas from the authoritative Python models."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sketchbook.models import AssetCreate, AssetPatch, GenerationPlan, JobSubmit, ProjectCreate, PublishRequest
from sketchbook.contracts import AssetManifest
from sketchbook.workorders import AssetRequest, WorkOrder

MODELS = {
    'asset-create': AssetCreate,
    'asset-patch': AssetPatch,
    'generation-plan': GenerationPlan,
    'job-submit': JobSubmit,
    'project-create': ProjectCreate,
    'publication-request': PublishRequest,
    'asset-package': AssetManifest,
    'asset-request': AssetRequest,
    'work-order': WorkOrder,
}


def main():
    for name, model in MODELS.items():
        schema = {'$schema': 'https://json-schema.org/draft/2020-12/schema', **model.model_json_schema()}
        (ROOT / 'schemas' / (name + '.schema.json')).write_text(json.dumps(schema, indent=2) + '\n', encoding='utf-8')
    print(f'Regenerated {len(MODELS)} JSON Schemas.')


if __name__ == '__main__':
    main()
