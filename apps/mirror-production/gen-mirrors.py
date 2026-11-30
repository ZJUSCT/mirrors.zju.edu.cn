#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "jinja2",
#   "jsonschema",
#   "pyyaml",
# ]
# ///
"""gen-mirrors.py —— 从 mirrors/ 清单生成 Mirror CR。

用法：
    ./gen-mirrors.py [输出目录]      # 默认 mirrors-generated/
    ./gen-mirrors.py --check        # 渲染到临时目录，与 mirrors-generated/ 对比

维护约定：mirrors-generated/ 完全由本脚本维护，不可手改；改 mirrors/
或 snippets/ 后重新生成并提交。特例镜像在 mirrors-manual/ 手工维护。
"""

import sys
import tempfile
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader
from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
SCHEMA = yaml.safe_load((HERE / "mirror.schema.yaml").read_text())


def schema_validator(rules):
    schema = {"$defs": SCHEMA["$defs"], **rules}
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


COMMON_VALIDATOR = schema_validator(SCHEMA["common"])
SYNC_VALIDATORS = {
    sync_type: (schema_validator(rules["upstream"]), schema_validator(rules.get("sync", {})))
    for sync_type, rules in SCHEMA["sync_types"].items()
}

env = Environment(
    loader=FileSystemLoader(HERE / "snippets"),
    trim_blocks=True,
    lstrip_blocks=False,
    keep_trailing_newline=True,
)
# YAML 标量安全表示 (字符串里含 :/- 等也能正确加引号);
# 列表包装避免顶层标量被追加文档结束标记 "..."
env.filters["ys"] = lambda v: yaml.safe_dump(
    [v], allow_unicode=True, default_flow_style=True
)[1:-2].strip()


def schema_errors(validator, value, path="$"):
    return [
        f"{path}{error.json_path[1:]}: {error.message}"
        for error in validator.iter_errors(value)
    ]


def validate(entry):
    metadata = entry.get("metadata")
    name = metadata.get("name", "??") if isinstance(metadata, dict) else "??"
    problems = schema_errors(COMMON_VALIDATOR, entry)
    if problems:
        raise SystemExit(f"[{name}] " + "; ".join(problems))

    sync = entry["sync"]
    sync_type = sync["type"]
    if sync_type not in SYNC_VALIDATORS:
        raise SystemExit(f"[{name}] $.sync.type: unknown type {sync_type!r}")

    upstream = entry["info"]["upstream"]
    upstream_validator, sync_validator = SYNC_VALIDATORS[sync_type]
    problems = schema_errors(upstream_validator, upstream, "$.info.upstream")
    problems.extend(schema_errors(sync_validator, sync, "$.sync"))
    if problems:
        raise SystemExit(f"[{name}] " + "; ".join(problems))

    if sync_type == "qfm":
        module = sync["qfm"]["module"]
        _, _, upstream_path = upstream.removeprefix("rsync://").rstrip("/").partition("/")
        if upstream_path != module:
            raise SystemExit(
                f"[{name}] $.info.upstream: module {upstream_path!r} "
                f"does not match sync.qfm.module {module!r}"
            )


def render(entry):
    sync = entry["sync"]
    upstream = entry["info"]["upstream"]
    host = path = ""
    if sync["type"] in ("rsync", "ftpsync", "qfm"):
        if not upstream.startswith("rsync://"):
            raise SystemExit(f"[{entry['metadata']['name']}] upstream 必须是 rsync:// URL: {upstream}")
        stripped = upstream[len("rsync://"):].rstrip("/")
        host, _, path = stripped.partition("/")
    ftpsync = sync.get("ftpsync", {})
    return env.get_template("mirror.yaml.j2").render(
        m=entry,
        sync_uid=sync.get("uid", 65432 if sync["type"] == "qfm" else 65532),
        host=host,
        path=path,
        ipv6=sync.get("ipv6", True),
        sync_rsync=sync.get("rsync", {}),
        rsync_extra_args=sync.get("rsync", {}).get("extra_args", []),
        ftpsync_extra=ftpsync.get("rsync_extra", "-6"),
    )


def render_kustomization(names):
    resources = "\n".join(f"  - {name}.yaml" for name in names)
    return (
        "apiVersion: kustomize.config.k8s.io/v1beta1\n"
        "kind: Kustomization\n"
        "resources:\n"
        f"{resources}\n"
    )


def generate(out_dir: Path, entries):
    names = []
    rendered = {}
    for entry in entries:
        validate(entry)
        name = entry["metadata"]["name"]
        if name in names:
            raise SystemExit(f"duplicate mirror: {name}")
        names.append(name)
        rendered[f"{name}.yaml"] = render(entry)

    rendered["kustomization.yaml"] = render_kustomization(sorted(names))
    out_dir.mkdir(parents=True, exist_ok=True)
    for path in out_dir.glob("*.yaml"):
        if path.name not in rendered:
            path.unlink()
    for filename, content in rendered.items():
        (out_dir / filename).write_text(content)
    return names


def load_entries():
    entries = []
    for path in sorted((HERE / "mirrors").glob("*.yaml")):
        entry = yaml.safe_load(path.read_text())
        if not isinstance(entry, dict):
            raise SystemExit(f"{path.name} 应为单个镜像映射")
        entries.append(entry)
    if not entries:
        raise SystemExit("mirrors/ 中没有镜像配置")
    return entries


def main():
    entries = load_entries()

    if len(sys.argv) > 1 and sys.argv[1] == "--check":
        with tempfile.TemporaryDirectory() as td:
            generated_dir = Path(td)
            names = generate(generated_dir, entries)
            changed = []
            expected = {
                path.name: path.read_text()
                for path in generated_dir.glob("*.yaml")
            }
            actual = {
                path.name: path.read_text()
                for path in (HERE / "mirrors-generated").glob("*.yaml")
            }
            for filename in expected.keys() | actual.keys():
                if expected.get(filename) != actual.get(filename):
                    changed.append(filename)
            if changed:
                print("生成物与 mirrors-generated/ 不一致（手改过生成物，或清单/模板变更未提交）：")
                for filename in sorted(changed):
                    print(f"  {filename}")
                sys.exit(1)
            print(f"OK: {len(names)} 个 Mirror CR 和 kustomization.yaml 与 mirrors-generated/ 一致")
        return

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "mirrors-generated"
    names = generate(out, entries)
    print(f"已生成 {len(names)} 个 CR 到 {out}/")


if __name__ == "__main__":
    main()
