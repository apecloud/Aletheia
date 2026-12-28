"""Load and validate declarative domain packs."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DOMAIN_PACK_ROOT = Path(__file__).resolve().parents[1] / "domain_packs"
SNAPSHOT_FILES = ("commits.json", "issues.json", "pull_requests.json", "users.json")
PACK_ID = re.compile(r"^[a-z][a-z0-9-]*$")


class DomainPackError(ValueError):
    """A domain pack is missing, malformed, or internally inconsistent."""


@dataclass(frozen=True)
class DomainPack:
    path: Path
    manifest: dict[str, Any]
    actions: list[dict[str, Any]]
    competency_questions: list[dict[str, Any]]

    @property
    def id(self) -> str:
        return self.manifest["id"]

    @property
    def tenant_id(self) -> str:
        return self.manifest["tenant_id"]

    @property
    def edge_types(self) -> dict[str, dict[str, list[str]]]:
        return self.manifest["schema"]["edge_types"]

    def resolve(self, relative_path: str) -> Path:
        candidate = (self.path / relative_path).resolve()
        try:
            candidate.relative_to(self.path.resolve())
        except ValueError as exc:
            raise DomainPackError(f"Path escapes domain pack: {relative_path}") from exc
        return candidate

    def snapshot_path(self, snapshot_name: str) -> Path:
        sets = self.manifest["source"]["snapshot_sets"]
        if snapshot_name not in sets:
            raise DomainPackError(f"Unknown snapshot set {snapshot_name!r} in domain pack {self.id!r}.")
        return self.resolve(sets[snapshot_name]["path"])

    def snapshot_names(self) -> list[str]:
        return list(self.manifest["source"]["snapshot_sets"])

    def snapshot_file(self, snapshot_name: str, filename: str) -> Path:
        definition = self.manifest["source"]["snapshot_sets"][snapshot_name]
        declared_files = definition.get("files")
        if declared_files is None and self.manifest["source"]["kind"] == "github_snapshot":
            declared_files = list(SNAPSHOT_FILES)
        if filename not in (declared_files or []):
            raise DomainPackError(f"Snapshot {snapshot_name!r} does not declare {filename}.")
        return self.snapshot_path(snapshot_name) / filename

    def action(self, name: str) -> dict[str, Any] | None:
        return next((action for action in self.actions if action["name"] == name), None)

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "display_name": self.manifest["display_name"],
            "tenant_id": self.tenant_id,
            "graph_space": self.manifest["graph_space"],
            "source_kind": self.manifest["source"]["kind"],
            "repository": self.manifest["source"].get("repository"),
            "snapshot_sets": self.snapshot_names(),
            "node_type_count": len(self.manifest["schema"]["node_types"]),
            "edge_type_count": len(self.edge_types),
            "action_count": len(self.actions),
            "competency_question_count": len(self.competency_questions),
        }


def _read_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError as exc:
        raise DomainPackError(f"Missing {label}: {path}") from exc
    except json.JSONDecodeError as exc:
        raise DomainPackError(f"Invalid JSON in {label}: {path}: {exc}") from exc


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise DomainPackError(message)


def _validate_snapshot_set(pack: DomainPack, name: str, definition: Any, source_kind: str) -> None:
    _require(isinstance(definition, dict), f"Snapshot set {name!r} must be an object.")
    relative_path = definition.get("path")
    _require(isinstance(relative_path, str) and bool(relative_path), f"Snapshot set {name!r} requires a path.")
    directory = pack.resolve(relative_path)
    _require(directory.is_dir(), f"Snapshot directory does not exist: {directory}")
    files = definition.get("files")
    if files is None and source_kind == "github_snapshot":
        files = list(SNAPSHOT_FILES)
    _require(isinstance(files, list) and bool(files), f"Snapshot {name!r} requires a files list.")
    for filename in files:
        _require(isinstance(filename, str) and bool(filename), f"Snapshot {name!r} has an invalid filename.")
        _require((directory / filename).is_file(), f"Snapshot {name!r} is missing {filename}.")


def _validate_manifest(pack: DomainPack) -> None:
    manifest = pack.manifest
    required = {"manifest_version", "id", "display_name", "tenant_id", "graph_space", "source", "schema", "actions", "competency_questions"}
    _require(isinstance(manifest, dict), "Domain pack manifest must be an object.")
    _require(required <= set(manifest), f"Domain pack manifest requires fields: {sorted(required)}")
    _require(manifest["manifest_version"] == 1, "Only manifest_version 1 is supported.")
    _require(bool(PACK_ID.fullmatch(str(manifest["id"]))), "Domain pack id must be a lowercase slug.")
    for field in ("display_name", "tenant_id", "graph_space"):
        _require(isinstance(manifest[field], str) and bool(manifest[field].strip()), f"{field} must be a nonempty string.")

    source = manifest["source"]
    source_kind = source.get("kind")
    _require(
        source_kind in ("github_snapshot", "table_snapshot"),
        "source.kind must be github_snapshot or table_snapshot.",
    )
    snapshot_sets = source.get("snapshot_sets")
    _require(isinstance(snapshot_sets, dict) and bool(snapshot_sets), "source.snapshot_sets must be a nonempty object.")
    for name, definition in snapshot_sets.items():
        _validate_snapshot_set(pack, name, definition, source_kind)

    schema = manifest["schema"]
    node_types = schema.get("node_types")
    edge_types = schema.get("edge_types")
    _require(isinstance(node_types, dict) and bool(node_types), "schema.node_types must be a nonempty object.")
    _require(isinstance(edge_types, dict) and bool(edge_types), "schema.edge_types must be a nonempty object.")
    for node_type, properties in node_types.items():
        _require(isinstance(node_type, str) and bool(node_type), "Node type names must be nonempty strings.")
        _require(isinstance(properties, list) and all(isinstance(value, str) for value in properties), f"Node type {node_type!r} properties must be strings.")
    for edge_type, definition in edge_types.items():
        _require(isinstance(definition, dict), f"Edge type {edge_type!r} must be an object.")
        domain = definition.get("domain")
        targets = definition.get("range")
        _require(isinstance(domain, list) and bool(domain), f"Edge type {edge_type!r} requires a domain.")
        _require(isinstance(targets, list) and bool(targets), f"Edge type {edge_type!r} requires a range.")
        endpoints = set(node_types)
        _require(set(domain) <= endpoints, f"Edge type {edge_type!r} has an unknown domain type.")
        _require(set(targets) <= endpoints, f"Edge type {edge_type!r} has an unknown range type.")


def _validate_actions(pack: DomainPack, actions: Any) -> list[dict[str, Any]]:
    _require(isinstance(actions, list) and bool(actions), "Domain pack actions must be a nonempty list.")
    names: set[str] = set()
    endpoints = set(pack.manifest["schema"]["node_types"])
    for action in actions:
        _require(isinstance(action, dict), "Each action must be an object.")
        for field in ("name", "description", "applies_to", "trigger_event", "preconditions", "input_parameters", "expected_effects", "guardrails"):
            _require(field in action, f"Action requires field {field!r}.")
        name = action["name"]
        _require(isinstance(name, str) and bool(name.strip()), "Action name must be a nonempty string.")
        _require(name not in names, f"Duplicate action name {name!r}.")
        names.add(name)
        _require(isinstance(action["applies_to"], list) and set(action["applies_to"]) <= endpoints, f"Action {name!r} has an unknown applies_to type.")
        condition = action.get("trigger_condition")
        if condition is not None:
            _require(isinstance(condition, dict), f"Action {name!r} trigger_condition must be an object.")
            required_condition_fields = {"subject_type", "edge_orientation", "edge_type", "direction", "target_type"}
            _require(
                set(condition) == required_condition_fields,
                f"Action {name!r} trigger_condition requires exactly {sorted(required_condition_fields)}.",
            )
            _require(condition["subject_type"] in action["applies_to"], f"Action {name!r} subject is outside applies_to.")
            _require(condition["edge_orientation"] in ("incoming", "outgoing"), f"Action {name!r} edge_orientation must be incoming or outgoing.")
            relation = condition["edge_type"]
            _require(relation in pack.edge_types, f"Action {name!r} uses unknown relation {relation!r}.")
            domain_types = set(pack.edge_types[relation]["domain"])
            range_types = set(pack.edge_types[relation]["range"])
            if condition["edge_orientation"] == "outgoing":
                _require(condition["subject_type"] in domain_types, f"Action {name!r} uses {relation!r} from an invalid subject type.")
                _require(condition["target_type"] in range_types, f"Action {name!r} uses {relation!r} to an invalid target type.")
            else:
                _require(condition["subject_type"] in range_types, f"Action {name!r} uses incoming {relation!r} on an invalid subject type.")
                _require(condition["target_type"] in range_types, f"Action {name!r} uses incoming {relation!r} to an invalid target type.")
            _require(condition["direction"] in ("has", "lacks"), f"Action {name!r} direction must be has or lacks.")
    return actions


def _validate_competency_questions(pack: DomainPack, questions: Any, actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    _require(isinstance(questions, list) and bool(questions), "Domain pack competency questions must be a nonempty list.")
    action_names = {action["name"] for action in actions}
    snapshots = set(pack.snapshot_names())
    ids: set[str] = set()
    required = {"id", "question", "snapshot", "action", "subject_type", "number", "expected"}
    for question in questions:
        _require(isinstance(question, dict), "Each competency question must be an object.")
        _require(required <= set(question), f"Competency question requires fields: {sorted(required)}")
        question_id = question["id"]
        _require(isinstance(question_id, str) and bool(question_id.strip()), "Competency question id must be a nonempty string.")
        _require(question_id not in ids, f"Duplicate competency question id {question_id!r}.")
        ids.add(question_id)
        _require(question["action"] in action_names, f"Question {question_id!r} uses unknown action {question['action']!r}.")
        _require(question["snapshot"] in snapshots, f"Question {question_id!r} uses unknown snapshot {question['snapshot']!r}.")
        _require(question["subject_type"] in pack.manifest["schema"]["node_types"], f"Question {question_id!r} has an unknown subject type.")
        _require(type(question["number"]) is int and question["number"] > 0, f"Question {question_id!r} number must be a positive integer.")
        _require(isinstance(question["expected"], dict), f"Question {question_id!r} expected must be an object.")
    return questions


def load_domain_pack(pack_id: str = "kubeblocks-github", root: Path | None = None) -> DomainPack:
    if not PACK_ID.fullmatch(pack_id):
        raise DomainPackError(f"Unknown domain pack {pack_id!r}.")
    pack_path = ((root or DOMAIN_PACK_ROOT) / pack_id).resolve()
    manifest_path = pack_path / "pack.json"
    if not manifest_path.is_file():
        raise DomainPackError(f"Unknown domain pack {pack_id!r}.")
    manifest = _read_json(manifest_path, "domain pack manifest")
    _require(isinstance(manifest, dict) and manifest.get("id") == pack_id, "Manifest id does not match its directory.")
    pack = DomainPack(pack_path, manifest, [], [])
    _validate_manifest(pack)

    actions = _read_json(pack.resolve(manifest["actions"]), "domain pack actions")
    questions = _read_json(pack.resolve(manifest["competency_questions"]), "domain pack competency questions")
    validated_actions = _validate_actions(pack, actions)
    validated_questions = _validate_competency_questions(pack, questions, validated_actions)
    pack = DomainPack(pack_path, manifest, validated_actions, validated_questions)
    return pack


def list_domain_packs(root: Path | None = None) -> list[DomainPack]:
    pack_root = root or DOMAIN_PACK_ROOT
    return [load_domain_pack(path.name, pack_root) for path in sorted(pack_root.iterdir()) if (path / "pack.json").is_file()]


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("list", "show", "validate"))
    parser.add_argument("pack", nargs="?", help="domain pack id; required by show and validate")
    args = parser.parse_args()
    if args.command == "list":
        packs = list_domain_packs()
        print(json.dumps([pack.summary() for pack in packs], indent=2))
        return 0
    if not args.pack:
        parser.error("show and validate require a pack id")
    pack = load_domain_pack(args.pack)
    print(json.dumps(pack.manifest if args.command == "show" else pack.summary(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
