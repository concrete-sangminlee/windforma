"""Sway of a concrete frame with cracked sections, as KDS 41 17 00 asks for story drift and stability."""


KEY = "cracked_sections"
CODE, CLAUSES = "KDS 41 17 00:2022", ("7.3.2 (1)", "9.8.1 (2)")
VALUES_CLAUSES = ("KDS 14 20 10, 4.3.6 (2)", "KDS 14 20 20, 4.4.4 (2)")
COLUMN_SHARE, BEAM_SHARE = 0.7, 0.35
SHARES = (("column", COLUMN_SHARE), ("beam", BEAM_SHARE))
CHECK, ERROR = "cracked_frame", "cracked_frame_relative"


def reduced(sections: dict) -> dict:
    return {**sections, **{kind: {key: value * share if key.startswith("inertia") else value for key, value in sections[kind].items()}
                           for kind, share in SHARES}}


def cracked(frame):
    copy = type(frame).__new__(type(frame))
    copy.__dict__.update(frame.__dict__)
    copy.sections = reduced(frame.sections)
    return copy


def basis() -> dict:
    return {"code": CODE, "clauses": list(CLAUSES), "values_from": list(VALUES_CLAUSES), "column_inertia_share": COLUMN_SHARE,
            "beam_inertia_share": BEAM_SHARE}
