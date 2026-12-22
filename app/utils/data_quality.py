"""Independent, rule-based data quality assessments for in-memory records."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


Record = Mapping[str, Any]
Rule = Callable[[Any, Record], bool]


@dataclass(frozen=True)
class Finding:
    row: int
    fields: tuple[str, ...]
    status: str
    reason: str


@dataclass(frozen=True)
class Assessment:
    dimension: str
    passed: int
    failed: int
    skipped: int
    findings: tuple[Finding, ...]

    @property
    def score(self) -> float | None:
        """Fraction passing among assessed items; None means no assessed items."""
        total = self.passed + self.failed
        return self.passed / total if total else None


class _Results:
    def __init__(self, dimension: str):
        self.dimension = dimension
        self.passed = 0
        self.findings: list[Finding] = []

    def add(self, row: int, fields: tuple[str, ...], status: str, reason: str = "") -> None:
        if status == "passed":
            self.passed += 1
        else:
            self.findings.append(Finding(row, fields, status, reason))

    def finish(self) -> Assessment:
        return Assessment(
            self.dimension,
            self.passed,
            sum(f.status == "failed" for f in self.findings),
            sum(f.status == "skipped" for f in self.findings),
            tuple(self.findings),
        )


def _fields(fields: Sequence[str]) -> tuple[str, ...]:
    if isinstance(fields, (str, bytes)) or not fields:
        raise ValueError("fields must be a non-empty sequence of field names")
    result = tuple(fields)
    if any(not isinstance(field, str) or not field.strip() for field in result):
        raise ValueError("field names must be non-empty strings")
    if len(set(result)) != len(result):
        raise ValueError("field names must be unique")
    return result


def _records(records: Sequence[Record]) -> None:
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("records must be a sequence of mappings")
    if any(not isinstance(record, Mapping) for record in records):
        raise ValueError("each record must be a mapping")


def _missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _missing_fields(record: Record, fields: tuple[str, ...]) -> bool:
    return any(field not in record or _missing(record[field]) for field in fields)


def _key(record: Record, fields: tuple[str, ...], row: int) -> tuple:
    key = tuple(record[field] for field in fields)
    try:
        hash(key)
    except TypeError as exc:
        raise ValueError(f"row {row}: key fields must contain hashable values") from exc
    return key


def completeness(records: Sequence[Record], required_fields: Sequence[str]) -> Assessment:
    """Assess each required field in each record."""
    _records(records)
    fields = _fields(required_fields)
    result = _Results("completeness")
    for row, record in enumerate(records):
        for field in fields:
            if _missing_fields(record, (field,)):
                result.add(row, (field,), "failed", "missing value")
            else:
                result.add(row, (field,), "passed")
    return result.finish()


def accuracy(records: Sequence[Record], rules: Mapping[str, Rule]) -> Assessment:
    """Assess each field with its supplied business rule."""
    _records(records)
    if not isinstance(rules, Mapping) or not rules:
        raise ValueError("rules must be a non-empty mapping")
    _fields(tuple(rules))
    if any(not callable(rule) for rule in rules.values()):
        raise ValueError("each accuracy rule must be callable")
    result = _Results("accuracy")
    for row, record in enumerate(records):
        for field, rule in rules.items():
            fields = (field,)
            if _missing_fields(record, fields):
                result.add(row, fields, "skipped", "missing value")
                continue
            valid = rule(record[field], record)
            if type(valid) is not bool:
                raise ValueError(f"row {row}, field {field}: rule must return bool")
            result.add(row, fields, "passed" if valid else "failed", "rule rejected value")
    return result.finish()


def consistency(
    records: Sequence[Record], key_fields: Sequence[str], value_fields: Sequence[str]
) -> Assessment:
    """Compare every populated value for an object across its records."""
    _records(records)
    keys, values = _fields(key_fields), _fields(value_fields)
    result = _Results("consistency")
    groups: dict[tuple, list[tuple[int, Record]]] = defaultdict(list)
    for row, record in enumerate(records):
        if _missing_fields(record, keys):
            for field in values:
                result.add(row, keys + (field,), "skipped", "missing object key")
        else:
            groups[_key(record, keys, row)].append((row, record))
    for group in groups.values():
        for field in values:
            populated = []
            for row, record in group:
                if _missing_fields(record, (field,)):
                    result.add(row, (field,), "skipped", "missing value")
                else:
                    populated.append((row, record[field]))
            if len(populated) < 2:
                for row, _ in populated:
                    result.add(row, (field,), "skipped", "no comparable value")
                continue
            first = populated[0][1]
            conflict = any(value != first for _, value in populated[1:])
            for row, _ in populated:
                # All members of a conflicting group fail; no source is assumed authoritative.
                result.add(row, (field,), "failed" if conflict else "passed", "conflicting values")
    return result.finish()


def _aware(value: Any) -> bool:
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def timeliness(
    records: Sequence[Record], event_field: str, arrival_field: str, max_age: timedelta
) -> Assessment:
    """Assess elapsed time between a source event and data arrival."""
    _records(records)
    fields = _fields((event_field, arrival_field))
    if not isinstance(max_age, timedelta) or max_age < timedelta(0):
        raise ValueError("max_age must be a non-negative timedelta")
    result = _Results("timeliness")
    for row, record in enumerate(records):
        if _missing_fields(record, fields):
            result.add(row, fields, "skipped", "missing timestamp")
        elif not all(_aware(record[field]) for field in fields):
            result.add(row, fields, "failed", "timestamps must be timezone-aware datetimes")
        else:
            age = record[arrival_field].astimezone(timezone.utc) - record[event_field].astimezone(timezone.utc)
            valid = timedelta(0) <= age <= max_age
            result.add(row, fields, "passed" if valid else "failed", "arrival outside permitted window")
    return result.finish()


def uniqueness(records: Sequence[Record], key_fields: Sequence[str]) -> Assessment:
    """Flag every record whose key occurs more than once."""
    _records(records)
    fields = _fields(key_fields)
    result = _Results("uniqueness")
    groups: dict[tuple, list[int]] = defaultdict(list)
    for row, record in enumerate(records):
        if _missing_fields(record, fields):
            result.add(row, fields, "skipped", "missing duplicate key")
        else:
            groups[_key(record, fields, row)].append(row)
    for rows in groups.values():
        for row in rows:
            result.add(row, fields, "failed" if len(rows) > 1 else "passed", "duplicate key")
    return result.finish()


def traceability(
    records: Sequence[Record],
    source_field: str = "source",
    changes_field: str = "changes",
) -> Assessment:
    """Check that source and structured change history are present per record."""
    _records(records)
    fields = _fields((source_field, changes_field))
    result = _Results("traceability")
    for row, record in enumerate(records):
        if not isinstance(record.get(source_field), str) or _missing(record[source_field]):
            result.add(row, fields, "failed", "missing or invalid source")
            continue
        changes = record.get(changes_field)
        if not isinstance(changes, list) or not changes:
            result.add(row, fields, "failed", "missing or empty change history")
            continue
        valid = all(
            isinstance(change, Mapping)
            and not _missing_fields(change, ("actor", "action", "at"))
            and isinstance(change["actor"], str)
            and isinstance(change["action"], str)
            and _aware(change["at"])
            for change in changes
        )
        result.add(row, fields, "passed" if valid else "failed", "invalid change history")
    return result.finish()
