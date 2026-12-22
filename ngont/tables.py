"""Template XLSX/CSV -> facts. Exact and repeatable: no LLM."""
import io

import pandas as pd

from ngont.store import read_source

TEMPLATES = {
    "step-table-v2": {
        "sheet": "Steps",
        "columns": {
            "Step #": "order",
            "Action": "text",
            "Auth required": "requires_auth",
            "Denial code": "cites_code",
            "Owner": "performed_by",
        },
    },
}


def read(path: str, template: str, doc_id: str, version: str) -> list[dict]:
    spec = TEMPLATES[template]
    if path.endswith((".xlsx", ".xlsm")):
        df = pd.read_excel(io.BytesIO(read_source(path)), sheet_name=spec["sheet"], dtype=str)
    else:
        df = pd.read_csv(io.BytesIO(read_source(path)), dtype=str)

    missing = set(spec["columns"]) - set(df.columns)
    if missing:
        raise ValueError(f"template mismatch, missing columns: {sorted(missing)}")

    df = df[list(spec["columns"])]
    facts = []
    for i, raw in enumerate(df.to_dict("records"), start=2):      # row 1 is the header
        r = {spec["columns"][k]: v for k, v in raw.items()}
        if pd.isna(r["text"]) or not str(r["text"]).strip():
            continue
        text, row, at = str(r["text"]).strip(), "", 0
        for k, v in raw.items():                                  # the row as text, so a citation can point at the words
            row += (" | " if row else "") + f"{k}: "
            at = len(row) if spec["columns"][k] == "text" else at
            row += "" if pd.isna(v) else str(v).strip()
        facts.append({
            "class": "step",
            "text": text,
            "attrs": {
                "requires_auth": "true" if str(r["requires_auth"]).strip().upper() == "Y" else "false",
                "cites_code": str(r["cites_code"]).strip() if pd.notna(r["cites_code"]) else "",
            },
            "doc": doc_id, "version": version,
            "section": f"sheet {spec['sheet']} row {i}", "span": (at, at + len(text)), "row": row,
        })
    return facts
