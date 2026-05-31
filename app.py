#!/usr/bin/env python3
"""
Conversation Driven Design POC
--------------------------------

A tiny stdlib-only web app that turns conceptual design text into a living
design model, then renders:

- an editable/evolving JSON model
- an SVG architecture diagram
- Mermaid diagram text
- Markdown design documentation

Run:
    python app.py

Then open:
    http://localhost:8765

No external Python packages required.

Optional LLM extraction:
    set OPENAI_API_KEY=...
    set OPENAI_MODEL=gpt-4.1-mini
"""

from __future__ import annotations

import html
import json
import os
import re
import socket
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass, asdict, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs
from datetime import datetime


DATA_DIR = Path(__file__).parent / "design_data"
DATA_DIR.mkdir(exist_ok=True)
MODEL_FILE = DATA_DIR / "design_model.json"

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8765"))
OPENAI_API_URL = os.getenv("OPENAI_API_URL", "https://api.openai.com/v1/responses")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
OPENAI_TIMEOUT_SECONDS = int(os.getenv("OPENAI_TIMEOUT_SECONDS", "45"))


ENTITY_TYPES = {
    "user": "person",
    "admin": "person",
    "clinician": "person",
    "agent": "person",
    "service": "service",
    "api": "service",
    "app": "application",
    "portal": "application",
    "dashboard": "application",
    "database": "data_store",
    "db": "data_store",
    "repository": "data_store",
    "queue": "message_bus",
    "broker": "message_bus",
    "worker": "service",
    "scheduler": "service",
    "notification": "service",
    "email": "external_service",
    "sms": "external_service",
    "llm": "ai_service",
    "model": "ai_service",
    "rag": "ai_service",
    "document": "information",
    "report": "information",
}


RELATION_PATTERNS = [
    (r"(?P<a>[\w\s-]{2,40})\s+(?:sends|posts|publishes|emits)\s+(?P<thing>[\w\s-]{2,40})\s+to\s+(?P<b>[\w\s-]{2,40})", "sends"),
    (r"(?P<a>[\w\s-]{2,40})\s+(?:reads|loads|queries|fetches)\s+(?:from\s+)?(?P<b>[\w\s-]{2,40})", "reads"),
    (r"(?P<a>[\w\s-]{2,40})\s+(?:writes|stores|persists|saves)\s+(?:to\s+|in\s+)?(?P<b>[\w\s-]{2,40})", "writes"),
    (r"(?P<a>[\w\s-]{2,40})\s+(?:calls|uses|invokes|talks to)\s+(?P<b>[\w\s-]{2,40})", "uses"),
    (r"(?P<a>[\w\s-]{2,40})\s+(?:notifies|alerts|messages)\s+(?P<b>[\w\s-]{2,40})", "notifies"),
    (r"(?P<a>[\w\s-]{2,40})\s+(?:authenticates with|logs in through)\s+(?P<b>[\w\s-]{2,40})", "authenticates_with"),
]


@dataclass
class Entity:
    id: str
    name: str
    type: str = "component"
    description: str = ""


@dataclass
class Relationship:
    id: str
    source: str
    target: str
    type: str = "relates_to"
    label: str = ""


@dataclass
class Decision:
    id: str
    text: str
    timestamp: str


@dataclass
class ChangeEvent:
    id: str
    timestamp: str
    mode: str
    note: str
    input_excerpt: str = ""


@dataclass
class DesignModel:
    title: str = "Conversation Driven Design POC"
    domain: str = "AI-assisted community care coordination"
    summary: str = ""
    entities: list[Entity] = field(default_factory=list)
    relationships: list[Relationship] = field(default_factory=list)
    decisions: list[Decision] = field(default_factory=list)
    change_log: list[ChangeEvent] = field(default_factory=list)
    source_notes: list[str] = field(default_factory=list)
    updated_at: str = ""


def slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return s[:50] or f"node-{uuid.uuid4().hex[:6]}"


def clean_name(text: str) -> str:
    text = re.sub(r"\b(the|a|an|and|then|that|which|who|will|should|must)\b", " ", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip(" .,:;-/")
    return text[:60].strip()


def infer_type(name: str) -> str:
    lower = name.lower()
    for key, value in ENTITY_TYPES.items():
        if key in lower:
            return value
    return "component"


def load_model() -> DesignModel:
    if not MODEL_FILE.exists():
        model = DesignModel()
        save_model(model)
        return model

    raw = json.loads(MODEL_FILE.read_text(encoding="utf-8"))
    return DesignModel(
        title=raw.get("title", "Conversation Driven Design POC"),
        domain=raw.get("domain", "AI-assisted community care coordination"),
        summary=raw.get("summary", ""),
        entities=[Entity(**e) for e in raw.get("entities", [])],
        relationships=[Relationship(**r) for r in raw.get("relationships", [])],
        decisions=[Decision(**d) for d in raw.get("decisions", [])],
        change_log=[ChangeEvent(**c) for c in raw.get("change_log", [])],
        source_notes=raw.get("source_notes", []),
        updated_at=raw.get("updated_at", ""),
    )


def save_model(model: DesignModel) -> None:
    model.updated_at = datetime.now().isoformat(timespec="seconds")
    MODEL_FILE.write_text(json.dumps(asdict(model), indent=2), encoding="utf-8")


def get_or_create_entity(model: DesignModel, name: str) -> Entity:
    name = clean_name(name)
    if not name:
        name = f"Unnamed {len(model.entities) + 1}"

    entity_id = slug(name)
    existing = next((e for e in model.entities if e.id == entity_id or e.name.lower() == name.lower()), None)
    if existing:
        return existing

    entity = Entity(id=entity_id, name=name.title(), type=infer_type(name))
    model.entities.append(entity)
    return entity


def add_relationship(model: DesignModel, source: Entity, target: Entity, rel_type: str, label: str = "") -> None:
    rel_id = f"{source.id}--{rel_type}--{target.id}"
    if any(r.id == rel_id for r in model.relationships):
        return
    model.relationships.append(Relationship(
        id=rel_id,
        source=source.id,
        target=target.id,
        type=rel_type,
        label=label or rel_type.replace("_", " "),
    ))


def add_change_event(model: DesignModel, mode: str, note: str, text: str) -> None:
    model.change_log.append(ChangeEvent(
        id=f"change-{uuid.uuid4().hex[:8]}",
        timestamp=datetime.now().isoformat(timespec="seconds"),
        mode=mode,
        note=note,
        input_excerpt=text[:180],
    ))


def extract_candidate_entities(text: str) -> list[str]:
    candidates = set()

    # Quoted names are strong candidates.
    for q in re.findall(r"['\"]([^'\"]{2,50})['\"]", text):
        candidates.add(q)

    # Noun-ish phrases following common design words.
    for pat in [
        r"\b(?:a|an|the)\s+([a-zA-Z][\w -]{2,40}?(?:service|api|app|portal|dashboard|database|queue|worker|agent|model|repository|report|user|admin|clinician))\b",
        r"\b([A-Z][A-Za-z0-9 -]{2,40}?(?:Service|API|App|Portal|Dashboard|Database|Queue|Worker|Agent|Model|Repository|Report))\b",
    ]:
        for m in re.findall(pat, text):
            candidates.add(m)

    return [clean_name(c) for c in candidates if clean_name(c)]


class LLMExtractionError(RuntimeError):
    pass


LLM_EXTRACTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "domain", "summary", "entities", "relationships", "decisions"],
    "properties": {
        "title": {"type": "string"},
        "domain": {"type": "string"},
        "summary": {"type": "string"},
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "type", "description"],
                "properties": {
                    "name": {"type": "string"},
                    "type": {
                        "type": "string",
                        "enum": [
                            "person",
                            "organisation",
                            "application",
                            "service",
                            "ai_service",
                            "data_store",
                            "message_bus",
                            "external_service",
                            "information",
                            "process",
                            "policy",
                            "component",
                        ],
                    },
                    "description": {"type": "string"},
                },
            },
        },
        "relationships": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["source", "target", "type", "label"],
                "properties": {
                    "source": {"type": "string"},
                    "target": {"type": "string"},
                    "type": {"type": "string"},
                    "label": {"type": "string"},
                },
            },
        },
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text"],
                "properties": {
                    "text": {"type": "string"},
                },
            },
        },
    },
}


def openai_api_key() -> str:
    return os.getenv("OPENAI_API_KEY", "").strip()


def llm_available() -> bool:
    return bool(openai_api_key())


def response_output_text(payload: dict) -> str:
    chunks = []
    for item in payload.get("output", []):
        for content in item.get("content", []):
            if content.get("type") in {"output_text", "text"} and content.get("text"):
                chunks.append(content["text"])
    if chunks:
        return "\n".join(chunks)
    if payload.get("output_text"):
        return payload["output_text"]
    raise LLMExtractionError("OpenAI response did not contain output text.")


def extract_with_llm(model: DesignModel, text: str) -> dict:
    key = openai_api_key()
    if not key:
        raise LLMExtractionError("OPENAI_API_KEY is not set.")

    current_model = json.dumps(asdict(model), indent=2)
    prompt = f"""You update a canonical semantic design model from conversational design input.

Return only the incremental entities, relationships, decisions, and model metadata implied by the new input.
Use stable, human-readable component names. Do not invent implementation details that are not implied.
If the input renames or clarifies something already present, return the clarified name and description.
Relationship source and target must exactly match entity names in this extraction or names already present in the current model.

Current model:
{current_model}

New design input:
{text}
"""

    request_payload = {
        "model": OPENAI_MODEL,
        "input": [
            {
                "role": "system",
                "content": [
                    {
                        "type": "input_text",
                        "text": "You are a precise design-model extraction engine. Produce compact structured JSON.",
                    }
                ],
            },
            {
                "role": "user",
                "content": [{"type": "input_text", "text": prompt}],
            },
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "design_model_delta",
                "strict": True,
                "schema": LLM_EXTRACTION_SCHEMA,
            }
        },
    }

    body = json.dumps(request_payload).encode("utf-8")
    request = urllib.request.Request(
        OPENAI_API_URL,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=OPENAI_TIMEOUT_SECONDS) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise LLMExtractionError(f"OpenAI API returned HTTP {exc.code}: {detail[:400]}") from exc
    except (urllib.error.URLError, socket.timeout) as exc:
        raise LLMExtractionError(f"OpenAI API request failed: {exc}") from exc

    try:
        response_payload = json.loads(raw)
        extracted = json.loads(response_output_text(response_payload))
    except json.JSONDecodeError as exc:
        raise LLMExtractionError(f"OpenAI response was not valid JSON: {exc}") from exc

    if not isinstance(extracted, dict):
        raise LLMExtractionError("OpenAI extraction did not return a JSON object.")
    return extracted


def apply_llm_delta(model: DesignModel, delta: dict) -> None:
    title = (delta.get("title") or "").strip()
    domain = (delta.get("domain") or "").strip()
    summary = (delta.get("summary") or "").strip()
    if title and title.lower() != "unchanged":
        model.title = title
    if domain and domain.lower() != "unchanged":
        model.domain = domain
    if summary:
        model.summary = summary

    entities_by_name: dict[str, Entity] = {}
    for entity_data in delta.get("entities", []):
        name = clean_name(str(entity_data.get("name", "")))
        if not name:
            continue
        entity = get_or_create_entity(model, name)
        entity_type = str(entity_data.get("type", "")).strip()
        description = str(entity_data.get("description", "")).strip()
        if entity_type:
            entity.type = entity_type
        if description:
            entity.description = description
        entities_by_name[entity.name.lower()] = entity

    all_entities_by_name = {e.name.lower(): e for e in model.entities}
    all_entities_by_id = {e.id: e for e in model.entities}
    for relationship_data in delta.get("relationships", []):
        source_name = clean_name(str(relationship_data.get("source", "")))
        target_name = clean_name(str(relationship_data.get("target", "")))
        if not source_name or not target_name:
            continue

        source = all_entities_by_name.get(source_name.title().lower())
        target = all_entities_by_name.get(target_name.title().lower())
        if not source:
            source = all_entities_by_id.get(slug(source_name)) or get_or_create_entity(model, source_name)
        if not target:
            target = all_entities_by_id.get(slug(target_name)) or get_or_create_entity(model, target_name)

        rel_type = clean_name(str(relationship_data.get("type", "relates_to"))).lower().replace(" ", "_")
        label = str(relationship_data.get("label", "")).strip() or rel_type.replace("_", " ")
        add_relationship(model, source, target, rel_type or "relates_to", label)

    existing_decisions = {d.text.strip().lower() for d in model.decisions}
    for decision_data in delta.get("decisions", []):
        decision_text = str(decision_data.get("text", "")).strip()
        if decision_text and decision_text.lower() not in existing_decisions:
            model.decisions.append(Decision(
                id=f"decision-{uuid.uuid4().hex[:8]}",
                text=decision_text,
                timestamp=datetime.now().isoformat(timespec="seconds"),
            ))
            existing_decisions.add(decision_text.lower())


def apply_regex_design_text(model: DesignModel, text: str) -> DesignModel:
    text = text.strip()
    if not text:
        return model

    if not model.summary:
        model.summary = text[:400]

    # "decision: ..." lines become design decisions.
    for line in text.splitlines():
        if re.match(r"\s*(decision|adr|therefore)\s*[:\-]", line, re.I):
            model.decisions.append(Decision(
                id=f"decision-{uuid.uuid4().hex[:8]}",
                text=re.sub(r"^\s*(decision|adr|therefore)\s*[:\-]\s*", "", line, flags=re.I).strip(),
                timestamp=datetime.now().isoformat(timespec="seconds"),
            ))

    # Pull relationship statements.
    for sentence in re.split(r"[.\n;]+", text):
        s = sentence.strip()
        if not s:
            continue
        for pattern, rel_type in RELATION_PATTERNS:
            m = re.search(pattern, s, re.I)
            if m:
                a = get_or_create_entity(model, m.group("a"))
                b = get_or_create_entity(model, m.group("b"))
                label = rel_type
                if "thing" in m.groupdict() and m.group("thing"):
                    label = f"{rel_type}: {clean_name(m.group('thing'))}"
                add_relationship(model, a, b, rel_type, label)

    # Add orphan but recognised entities.
    for name in extract_candidate_entities(text):
        get_or_create_entity(model, name)

    return model


def apply_design_text(model: DesignModel, text: str, prefer_llm: bool = True) -> DesignModel:
    text = text.strip()
    if not text:
        return model

    model.source_notes.append(text)

    if prefer_llm and llm_available():
        try:
            delta = extract_with_llm(model, text)
            apply_llm_delta(model, delta)
            add_change_event(model, "llm", f"Extracted with OpenAI Responses API model {OPENAI_MODEL}.", text)
            return model
        except LLMExtractionError as exc:
            apply_regex_design_text(model, text)
            add_change_event(model, "fallback", f"LLM extraction failed; regex parser used. {exc}", text)
            return model

    apply_regex_design_text(model, text)
    if prefer_llm:
        add_change_event(model, "fallback", "OPENAI_API_KEY is not set; regex parser used.", text)
    else:
        add_change_event(model, "regex", "Regex parser selected manually.", text)
    return model


def reset_model() -> None:
    if MODEL_FILE.exists():
        MODEL_FILE.unlink()
    save_model(DesignModel())


def mermaid(model: DesignModel) -> str:
    lines = ["flowchart LR"]
    if not model.entities:
        lines.append('    start["Describe the design to begin"]')
        return "\n".join(lines)

    for e in model.entities:
        label = f"{e.name}\\n({e.type})"
        lines.append(f'    {e.id.replace("-", "_")}["{label}"]')

    for r in model.relationships:
        source = r.source.replace("-", "_")
        target = r.target.replace("-", "_")
        label = r.label.replace('"', "'")
        lines.append(f'    {source} -->|"{label}"| {target}')

    return "\n".join(lines)


def render_svg(model: DesignModel) -> str:
    width = 1000
    height = max(500, 130 + len(model.entities) * 80)
    left_x = 70
    right_x = 590
    box_w = 330
    box_h = 58

    entities = model.entities
    positions = {}
    for idx, e in enumerate(entities):
        x = left_x if idx % 2 == 0 else right_x
        y = 90 + (idx // 2) * 95
        positions[e.id] = (x, y)

    parts = [
        f'<svg width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">',
        '<defs>',
        '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '<path d="M 0 0 L 10 5 L 0 10 z" fill="#555"/>',
        '</marker>',
        '</defs>',
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="18" fill="#fafafa" stroke="#ddd"/>',
        f'<text x="40" y="42" font-family="Arial" font-size="24" font-weight="700">{html.escape(model.title)}</text>',
        f'<text x="40" y="67" font-family="Arial" font-size="14" fill="#555">Domain: {html.escape(model.domain)} · Updated: {html.escape(model.updated_at)}</text>',
    ]

    # Relationships behind nodes
    for r in model.relationships:
        if r.source not in positions or r.target not in positions:
            continue
        sx, sy = positions[r.source]
        tx, ty = positions[r.target]
        x1 = sx + box_w
        y1 = sy + box_h / 2
        x2 = tx
        y2 = ty + box_h / 2
        if sx > tx:
            x1 = sx
            x2 = tx + box_w
        midx = (x1 + x2) / 2
        path = f"M{x1},{y1} C{midx},{y1} {midx},{y2} {x2},{y2}"
        parts.append(f'<path d="{path}" fill="none" stroke="#555" stroke-width="1.8" marker-end="url(#arrow)"/>')
        parts.append(f'<text x="{midx - 40}" y="{(y1 + y2)/2 - 6}" font-family="Arial" font-size="12" fill="#444">{html.escape(r.label)}</text>')

    # Nodes
    for e in entities:
        x, y = positions[e.id]
        parts.append(f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="12" fill="white" stroke="#333" stroke-width="1.4"/>')
        parts.append(f'<text x="{x+16}" y="{y+25}" font-family="Arial" font-size="16" font-weight="700">{html.escape(e.name)}</text>')
        parts.append(f'<text x="{x+16}" y="{y+45}" font-family="Arial" font-size="12" fill="#666">{html.escape(e.type)}</text>')

    if not entities:
        parts.append('<text x="70" y="150" font-family="Arial" font-size="18" fill="#555">No model yet. Add a conceptual description.</text>')

    parts.append("</svg>")
    return "\n".join(parts)


def markdown_doc(model: DesignModel) -> str:
    lines = [
        f"# {model.title}",
        "",
        f"**Domain:** {model.domain}",
        f"**Updated:** {model.updated_at}",
        "",
        "## Summary",
        "",
        model.summary or "No summary yet.",
        "",
        "## Components",
        "",
    ]

    if model.entities:
        for e in model.entities:
            lines.append(f"- **{e.name}** `{e.type}`")
    else:
        lines.append("- No components yet.")

    lines += ["", "## Relationships", ""]
    if model.relationships:
        by_id = {e.id: e.name for e in model.entities}
        for r in model.relationships:
            lines.append(f"- **{by_id.get(r.source, r.source)}** → **{by_id.get(r.target, r.target)}**: {r.label}")
    else:
        lines.append("- No relationships yet.")

    lines += ["", "## Decisions", ""]
    if model.decisions:
        for d in model.decisions:
            lines.append(f"- {d.timestamp}: {d.text}")
    else:
        lines.append("- No decisions captured yet.")

    lines += ["", "## Change Log", ""]
    if model.change_log:
        for event in model.change_log:
            lines.append(f"- {event.timestamp} `{event.mode}`: {event.note}")
    else:
        lines.append("- No changes captured yet.")

    lines += ["", "## Mermaid", "", "```mermaid", mermaid(model), "```", ""]
    return "\n".join(lines)


def page(model: DesignModel) -> bytes:
    model_json = json.dumps(asdict(model), indent=2)
    svg = render_svg(model)
    md = markdown_doc(model)
    mm = mermaid(model)
    llm_status = (
        f"LLM extraction enabled via OPENAI_API_KEY using {html.escape(OPENAI_MODEL)}"
        if llm_available()
        else "LLM extraction not configured; set OPENAI_API_KEY to enable it"
    )

    sample = """We are designing a community care coordination platform.

A patient app sends symptom updates to an intake API.
The intake API writes events to a care database.
The intake API publishes triage requests to a triage queue.
A triage worker reads from the triage queue and calls an LLM assessment service.
The LLM assessment service uses a clinical knowledge repository.
The triage worker notifies a clinician dashboard.
The clinician dashboard reads from the care database.

Decision: keep the LLM assessment service advisory only; clinicians remain accountable.
"""

    html_page = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8"/>
  <title>Conversation Driven Design POC</title>
  <style>
    body {{ font-family: system-ui, -apple-system, Segoe UI, sans-serif; margin: 0; background:#f3f4f6; color:#111827; }}
    header {{ padding: 18px 28px; background:#111827; color:white; }}
    main {{ display:grid; grid-template-columns: 1fr 1fr; gap:18px; padding:18px; }}
    section {{ background:white; border-radius:16px; padding:18px; box-shadow:0 3px 16px rgba(0,0,0,.08); }}
    textarea {{ width:100%; min-height:190px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:14px; }}
    pre {{ background:#111827; color:#f9fafb; padding:14px; border-radius:12px; overflow:auto; max-height:360px; }}
    button {{ border:0; border-radius:10px; padding:10px 14px; font-weight:700; cursor:pointer; margin-right:8px; }}
    .primary {{ background:#2563eb; color:white; }}
    .danger {{ background:#b91c1c; color:white; }}
    .muted {{ color:#6b7280; }}
    .wide {{ grid-column: 1 / span 2; }}
    .diagram {{ overflow:auto; }}
    input[type=text] {{ width:100%; padding:10px; border-radius:10px; border:1px solid #ddd; }}
    @media(max-width: 900px) {{ main {{ grid-template-columns: 1fr; }} .wide {{ grid-column:auto; }} }}
  </style>
</head>
<body>
<header>
  <h1>Conversation Driven Design POC</h1>
  <div class="muted">Canonical model → generated SVG diagram → generated Markdown/Mermaid</div>
</header>
<main>
  <section>
    <h2>Add / iterate design</h2>
    <p class="muted">Paste a conceptual description or a design change. The app uses an LLM when configured, with the old parser as fallback.</p>
    <p class="muted">{llm_status}</p>
    <form method="post" action="/update">
      <textarea name="text">{html.escape(sample if not model.source_notes else '')}</textarea>
      <p>
        <label><input type="checkbox" name="prefer_llm" value="1" checked> Use LLM extraction</label>
      </p>
      <p><button class="primary" type="submit">Apply to model</button></p>
    </form>
    <form method="post" action="/reset">
      <button class="danger" type="submit">Reset model</button>
    </form>
  </section>

  <section>
    <h2>Generated design documentation</h2>
    <pre>{html.escape(md)}</pre>
  </section>

  <section class="wide diagram">
    <h2>Generated SVG diagram</h2>
    {svg}
  </section>

  <section>
    <h2>Canonical JSON model</h2>
    <pre>{html.escape(model_json)}</pre>
  </section>

  <section>
    <h2>Generated Mermaid</h2>
    <pre>{html.escape(mm)}</pre>
  </section>
</main>
</body>
</html>"""
    return html_page.encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        model = load_model()
        if self.path == "/model.json":
            body = json.dumps(asdict(model), indent=2).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/diagram.svg":
            body = render_svg(model).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/design.md":
            body = markdown_doc(model).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            return

        body = page(model)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("content-length", 0))
        body = self.rfile.read(length).decode("utf-8")
        data = parse_qs(body)

        if self.path == "/reset":
            reset_model()
        elif self.path == "/update":
            model = load_model()
            text = data.get("text", [""])[0]
            prefer_llm = data.get("prefer_llm", ["0"])[0] == "1"
            apply_design_text(model, text, prefer_llm=prefer_llm)
            save_model(model)

        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    display_host = "127.0.0.1" if HOST in {"0.0.0.0", "::"} else HOST
    print(f"Conversation Driven Design POC running at http://{display_host}:{PORT}")
    print("Press Ctrl+C to stop.")
    server.serve_forever()


if __name__ == "__main__":
    main()
