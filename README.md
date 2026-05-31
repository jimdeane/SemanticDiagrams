# Conversation Driven Design POC

A deliberately small working proof of concept for **conversation-driven design**.

It demonstrates the pattern:

```text
Conceptual text / design discussion
    ↓
Canonical JSON design model
    ↓
Generated SVG diagram
    ↓
Generated Markdown documentation
    ↓
Generated Mermaid
```

The app is intentionally built using only the Python standard library so that it will run almost anywhere without dependency misery, package managers, or other small modern tragedies.

It can now use a real LLM via the OpenAI Responses API. If no API key is configured, it falls back to the original simple parser so the POC still works offline.

## Run

```bash
python app.py
```

Open:

```text
http://localhost:8765
```

## Enable LLM extraction

PowerShell:

```powershell
$env:OPENAI_API_KEY="sk-..."
$env:OPENAI_MODEL="gpt-4.1-mini"
python app.py
```

Command Prompt:

```bat
set OPENAI_API_KEY=sk-...
set OPENAI_MODEL=gpt-4.1-mini
python app.py
```

`OPENAI_MODEL` is optional and defaults to `gpt-4.1-mini`. You can also override `OPENAI_API_URL` if you are using a compatible gateway.

To run on a different local port:

```powershell
$env:PORT="8766"
python app.py
```

## One-command Docker run

From this folder:

```powershell
.\run-container.ps1 -Branch main -HostPort 8765
```

That command builds the Docker image and runs the app at:

```text
http://127.0.0.1:8765
```

To run a branch from a Git remote:

```powershell
.\run-container.ps1 -RepositoryUrl "https://github.com/OWNER/REPO.git" -Branch feature/my-branch -HostPort 8766
```

With LLM extraction:

```powershell
$env:OPENAI_API_KEY="sk-..."
.\run-container.ps1 -Branch main -HostPort 8765
```

Useful options:

- `-Branch`: Git branch to switch to or clone.
- `-RepositoryUrl`: optional remote repository URL. If omitted, the current folder is used.
- `-HostPort`: local port to expose.
- `-ContainerName`: Docker container name.
- `-ImageName`: Docker image name.
- `-NoCache`: rebuild without Docker cache.

The container stores runtime design data in a Docker volume named after the container, for example `semantic-diagrams-data`.

## What it does

Paste design text such as:

```text
A patient app sends symptom updates to an intake API.
The intake API writes events to a care database.
The intake API publishes triage requests to a triage queue.
A triage worker reads from the triage queue and calls an LLM assessment service.
The LLM assessment service uses a clinical knowledge repository.
The triage worker notifies a clinician dashboard.

Decision: keep the LLM assessment service advisory only; clinicians remain accountable.
```

The app will:

- infer components with typed descriptions
- infer relationships from conversational text
- update a persistent JSON model
- render an SVG diagram
- generate Markdown documentation
- generate Mermaid syntax
- preserve design decisions
- record whether each iteration used the LLM or the fallback parser

## Files generated at runtime

```text
design_data/design_model.json
```

## Design principle

The canonical model is the source of truth.

The diagram and documentation are generated projections.

This avoids the traditional disaster pattern:

```text
diagram updated
documentation forgotten
implementation diverges
everyone attends another meeting
civilisation declines
```

## LLM behavior

When `OPENAI_API_KEY` is set, each design entry is sent to the OpenAI Responses API with the current canonical model. The model returns a strict JSON delta containing:

- model metadata
- entities
- relationships
- decisions

The app then merges that delta into `design_data/design_model.json` and regenerates the projections.

If the API key is missing, or if the API request fails, the app uses the original pattern-based parser and records that fallback in the generated design documentation.

## Limitations

The LLM extraction step is intentionally conservative. It asks for structured model deltas rather than full rewrites, but it still needs review like any AI-assisted modelling tool.

Obvious next steps:

1. Add explicit entity editing.
2. Add model validation rules.
3. Add ArchiMate-like entity and relationship types.
4. Add Git commit integration.
5. Add export to D2 and Structurizr DSL.
6. Add multi-user locking or CRDT/event-sourced updates.
7. Add an approval screen that shows the proposed LLM delta before merge.
