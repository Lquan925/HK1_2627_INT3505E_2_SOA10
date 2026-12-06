"""Bundle the modular API contract into a standalone YAML file."""

from pathlib import Path
from urllib.parse import unquote

import yaml


ROOT = Path(__file__).resolve().parents[1] / "openapi"
SOURCE = ROOT / "openapi_modular/openapi_modular/openapi.yaml"
OUTPUT = ROOT / "openapi.bundled.yaml"
documents = {}


def read(path):
    path = path.resolve()
    if path not in documents:
        documents[path] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return documents[path]


def target(ref, source):
    filename, _, fragment = ref.partition("#")
    return (source.parent / filename).resolve(), unquote(fragment)


def lookup(path, pointer):
    value = read(path)
    for part in pointer.lstrip("/").split("/") if pointer else []:
        key = part.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


spec = read(SOURCE)
components = {
    target(value["$ref"], SOURCE): f"#/components/{group}/{name}"
    for group, entries in spec["components"].items()
    for name, value in entries.items()
    if "$ref" in value
}


def expand(value, source, stack=(), inline=False):
    if isinstance(value, list):
        return [expand(item, source, stack) for item in value]
    if not isinstance(value, dict):
        return value
    if "$ref" in value:
        key = target(value["$ref"], source)
        if key in components and not inline:
            return {"$ref": components[key]}
        if key in stack:
            raise ValueError(f"Unmapped circular reference: {key}")
        return expand(lookup(*key), key[0], (*stack, key))
    return {key: expand(item, source, stack) for key, item in value.items()}


result = expand(spec, SOURCE)
# An imported bundle must not send requests to the Swagger Editor host.
# Keep the modular source relative for the backend's own Swagger UI.
result["servers"] = [
    {
        "url": "http://localhost:8000/api/v1",
        "description": "Backend local (Docker Compose hoặc Flask), phải được khởi động trước khi thử API",
    },
    {
        "url": "{baseUrl}/api/v1",
        "description": "Backend tùy chỉnh: thay baseUrl bằng địa chỉ backend thực tế",
        "variables": {"baseUrl": {"default": "http://localhost:8000"}},
    },
]
for group, entries in spec["components"].items():
    for name, value in entries.items():
        result["components"][group][name] = expand(value, SOURCE, inline=True)


def verify(value):
    if isinstance(value, dict):
        if "$ref" in value:
            ref = value["$ref"]
            assert ref.startswith("#/"), f"External reference: {ref}"
            current = result
            for part in ref[2:].split("/"):
                current = current[part.replace("~1", "/").replace("~0", "~")]
        for item in value.values():
            verify(item)
    elif isinstance(value, list):
        for item in value:
            verify(item)


verify(result)
OUTPUT.write_text(yaml.safe_dump(result, allow_unicode=True, sort_keys=False), encoding="utf-8")
assert yaml.safe_load(OUTPUT.read_text(encoding="utf-8")) == result
methods = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
operations = [op for path in result["paths"].values() for method, op in path.items() if method in methods]
ids = [op["operationId"] for op in operations]
assert len(ids) == len(set(ids)), "Duplicate operationId"
print(f"Created {OUTPUT}: {len(result['paths'])} paths, {len(operations)} operations; all references resolved.")
