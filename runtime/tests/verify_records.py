"""Validate actual records stored by one completed local workspace run."""
import json
from pathlib import Path
import sqlite3
import sys

from jsonschema import Draft202012Validator, FormatChecker


def main() -> None:
    repository = Path(__file__).resolve().parents[2]
    schema = json.loads((repository / "contracts/nexos.schema.json").read_text())
    database = (Path(sys.argv[1]).resolve(strict=True) / "local.sqlite").as_uri()
    with sqlite3.connect(f"{database}?mode=ro", uri=True) as connection:
        for statement, definition in (
            ("SELECT value FROM action", "prepared_action"),
            ("SELECT record FROM dispatch", "dispatch_record"),
            ("SELECT record FROM receipt", "receipt"),
            ("SELECT record FROM usage", "usage"),
        ):
            records = connection.execute(statement).fetchall()
            if not records:
                raise ValueError(f"no {definition} records were produced")
            scoped_schema = {"$ref": f"#/$defs/{definition}", "$defs": schema["$defs"]}
            validator = Draft202012Validator(scoped_schema, format_checker=FormatChecker())
            for (value,) in records:
                validator.validate(json.loads(value))
            print(f"{definition}: {len(records)} valid record(s)")


if __name__ == "__main__":
    main()
