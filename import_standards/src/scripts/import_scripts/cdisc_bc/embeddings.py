"""
Shared definitions for the CDISC Biomedical Concept embeddings.

The embeddings are computed once, offline, by `compute_embeddings.py` and
committed next to the BC package as CSV files. The loader only decodes them,
so loading BCs needs neither torch nor a model download.

Vectors are stored as base64 of little-endian float32. The model emits
float32, so this round-trips exactly, at about a fifth of the size of JSON
arrays.

The text recipes below are what each vector was computed from. They live here
rather than in `compute_embeddings.py` so a query-side embedding (for a search
box or a mapping suggestion) can be built the same way.

One model quirk is corrected at encoding time (`model_input`): the model maps
many single-token texts to one and the same point. "leukocytes", "sex", "race"
and "height" have a cosine of 1.000 to each other, at 768 dimensions as at 256,
whatever the library versions, while "glucose" and "albumin" are fine. Repeating
the word - "leukocytes (leukocytes)" - separates them (0.12 to "sex") without
adding meaning. A query-side embedding must apply the same rule.
"""

import base64
import struct

# Same model and size as OpenStudyBuilder's own semantic search, so BC vectors
# and OSB library vectors live in one space. The model is Matryoshka-trained:
# its first 256 dimensions are a usable embedding on their own.
EMBEDDING_MODEL = "NeuML/pubmedbert-base-embeddings-matryoshka"
EMBEDDING_DIMENSIONS = 256
EMBEDDINGS_SUBDIR = "embeddings"

_FORMAT = f"<{EMBEDDING_DIMENSIONS}f"


def encode_embedding(vector) -> str:
    values = [float(v) for v in vector]
    if len(values) != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"Expected {EMBEDDING_DIMENSIONS} dimensions, got {len(values)}"
        )
    return base64.b64encode(struct.pack(_FORMAT, *values)).decode("ascii")


def decode_embedding(encoded: str) -> list[float] | None:
    if not encoded:
        return None
    raw = base64.b64decode(encoded)
    if len(raw) != 4 * EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"Stored vector has {len(raw) // 4} dimensions, expected "
            f"{EMBEDDING_DIMENSIONS}: recompute with `compute_cdisc_bc_embeddings --all`"
        )
    return list(struct.unpack(_FORMAT, raw))


def model_input(text: str, token_count: int) -> str:
    """What is actually fed to the model; `token_count` excludes [CLS]/[SEP]."""
    return f"{text} ({text})" if token_count == 1 else text


def split_semicolons(value: str) -> list[str]:
    return [part.strip() for part in (value or "").split(";") if part.strip()]


def bc_text(short_name: str, synonyms: str, definition: str, with_definition: bool):
    parts = [short_name] if short_name else []
    parts.extend(split_semicolons(synonyms))
    if with_definition and definition:
        parts.append(definition)
    return " ".join(parts)


def dec_text(dec_label: str, dec_id: str) -> str:
    return dec_label or dec_id


def activity_instance_text(
    name: str, definition: str, topic_code: str, with_definition: bool
) -> str:
    parts = [name] if name else []
    if with_definition and definition:
        parts.append(definition)
    return " ".join(parts) or topic_code


def specialization_text(short_name: str) -> str:
    return short_name


def activity_text(name: str) -> str:
    return name


def activity_item_class_text(display_label: str, name: str) -> str:
    return display_label or name
