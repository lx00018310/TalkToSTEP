<div align="center">

<img src="docs/assets/logo.svg" width="96" height="96" alt="TalkToSTEP logo" />

<h1>TalkToSTEP</h1>

<h3>Your STEP models. Real B-Rep geometry. Any AI agent.</h3>

<p>
  <strong>Hand real industrial STEP/IGES 3D models, sketches, and verbal specs to Claude Code, Codex, Gemini, or any MCP agent.</strong><br/>
  TalkToSTEP extracts millimeter-accurate B-Rep planes and holes, builds companion parts &amp; assemblies inside an AST-validated <code>build123d</code>/OCCT sandbox,<br/>
  runs real boolean interference audits, renders dual offline previews (4-view annotated PNG/SVG + single-file interactive 3D HTML), and exports 1:1 2D engineering drawings (DXF/SVG/PDF).
</p>

<p>
  <img src="docs/assets/badges.svg" alt="TalkToSTEP v0.2.0 · Python 3.11+ · 34 MCP Tools · build123d / OCCT · CLI + stdio MCP · MIT" />
</p>

<p>
  <a href="#quick-start">Quick Start</a> ·
  <a href="#how-it-works">How It Works</a> ·
  <a href="docs/TOOLS.md">34 Tools</a> ·
  <a href="docs/ARCHITECTURE.md">Architecture</a> ·
  <a href="skills/talktostep/SKILL.md">Agent Skill</a> ·
  <strong>English</strong> ·
  <a href="README.zh-CN.md">简体中文</a>
</p>

</div>

---

## What is TalkToSTEP?

**TalkToSTEP** is an open-source, local-first, **AI-agent-native 3D CAD modeling and 2D engineering drawing toolkit** built on **OpenCASCADE (`build123d`)**, **`trimesh`**, **`ezdxf`**, and **`reportlab`**.

Instead of wrapping an LLM API inside a heavyweight desktop CAD UI or resident web server, you connect TalkToSTEP directly to your AI coding agent via **CLI** or **stdio MCP**. Starting from any existing industrial **STEP (`.step`/`.stp`)** or **IGES (`.iges`/`.igs`)** file, your AI agent inspects exact millimeter Z-up planes and cylindrical holes, aligns design constraints with you through conversation, sketches, or interactive 3D face/hole picking, iteratively builds and verifies companion brackets, fixtures, plates, or multi-part assemblies, and delivers **1:1 2D engineering drawings (`.dxf` / `.svg` / `.pdf` / `.png`)** plus a packaged **`.zip`** handoff bundle.

## Why TalkToSTEP?

- **Pure AI-Agent Toolkit (No Built-In LLM API / No Resident Web Server)** — 34 JSON-Schema-validated tools organized across 7 domains, exposed over CLI (`doctor` / `tool` / `mcp`) and zero-SDK-drift JSON-RPC 2.0 `stdio MCP`. Your own AI agent orchestrates everything.
- **Exact CAD Z-up Millimeter B-Rep Grounding** — Read-only STEP/IGES ingestion extracts planar faces and merged cylindrical holes with exact mm centers, normals, diameters, and depths, plus direct `measure_geometry` and `query_region` tools so the agent never guesses dimensions.
- **Dual-Output Offline Previews (Agent Vision + Human 3D Picking)** — Every import and part revision generates both:
  1. **Static 4-View Annotated Preview (`*_preview.svg` + `*_preview.png`)** so multimodal AI agents can visually verify geometry before proceeding;
  2. **Single-File Zero-Network Interactive 3D HTML (`*_3d_viewer.html`)** — double-click in any browser to orbit, pan, zoom, Z-section cut, toggle original model transparency, click any `plane_xxx` or `hole_xxx`, and one-click copy element IDs back to your AI agent.
- **AST-Validated Sandbox & Independent OCCT Interference Gates** — Generated `build123d` Python scripts run in an AST-whitelisted, isolated subprocess worker, followed by real OpenCASCADE boolean intersection checks (`check_interference`, `verify_part` G01–G03).
- **Public Toolkit vs. Private Local Git Workspaces** — The public repository holds only generic tools, skills, docs, and tests. All real customer models, generated parts, and drawings live under `.gitignore`-excluded `workspaces/<project_id>/`, each managed by its own independent local **Git + Git LFS** repository (`project_init`, `project_commit`, `project_history`, `project_diff`, `project_tag`, `project_restore`).

## How It Works

```text
Existing Industrial STEP / IGES 3D Model
        │
        ▼  1. Ingest & Inspect (create_project → import_model / load_sample_model)
  Read-Only Archive + Exact mm Z-up Planes/Holes + Dual Previews (4-View PNG/SVG + Offline 3D HTML)
        │
        ▼  2. Multimodal Alignment & Ledger (inspect_elements / measure_geometry → upsert_requirement → propose_design → confirm_design)
  Combine Verbal Specs, Sketches, Annotated Screenshots & Picked Element IDs — Zero Blind Guessing
        │
        ▼  3. Iterative Part & Assembly Modeling (build_part / build_parametric_part → verify_part → restore_revision / export_assembly)
  AST-Sandboxed build123d Execution + Real OCCT Boolean Interference Check + Updated Dual Previews
        │
        ▼  4. 1:1 Engineering Drawings & Local Git Snapshot (generate_drawing → export_delivery_bundle → project_commit / project_tag)
  1:1 DXF / SVG / PDF / PNG Drawings + STEP Assembly + ZIP Delivery + Private Local Git Commit
```

## Quick Start

### 1. Install (Python 3.11)

```powershell
uv venv --python 3.11 .venv
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"
```

> On macOS/Linux, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`.

### 2. Verify Environment & Explore the 34 Tools

```powershell
# Check Python, build123d/OCCT, trimesh, ezdxf, reportlab, Pillow, Git, and Git LFS readiness
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli doctor

# List all 34 tools grouped across 7 domains
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool list

# Search tools by English or Chinese keyword
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool find "drawing"

# Inspect full JSON Schema contract for any tool
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool describe build_part

# Call any tool directly (workspace defaults to ./workspaces)
.\.venv\Scripts\python.exe -B -X utf8 -m talktostep.cli tool call list_projects --args "{}"
```

### 3. Connect via stdio MCP (Claude Code, Codex, Cursor, Gemini)

Replace `<repo-root>` with your local path to `TalkToSTEP` (defaults to `<repo-root>/workspaces`; override with `--dir` or `TALKTOSTEP_WORKSPACE_DIR`):

```json
{
  "mcpServers": {
    "talktostep": {
      "command": "<repo-root>/.venv/Scripts/python.exe",
      "args": ["-B", "-X", "utf8", "-m", "talktostep.cli", "mcp"]
    }
  }
}
```

## Unified 34-Tool Surface (7 Domains)

Full parameter contracts are documented in [`docs/TOOLS.md`](docs/TOOLS.md).

| # | Domain | Tools (34 total) | Purpose |
|---:|---|---|---|
| **1** | **Environment & Discovery (3)** | `check_environment`, `find_tools`, `describe_tool` | Probe OCCT/CAD/Git dependencies, search tools, inspect JSON Schemas |
| **2** | **Workspace & Local Git (10)** | `list_projects`, `create_project`, `get_context`, `project_init`, `project_status`, `project_commit`, `project_history`, `project_diff`, `project_tag`, `project_restore` | Manage `.gitignore`-excluded private projects in `workspaces/` with independent local Git + Git LFS history |
| **3** | **Step 1: Model Ingestion & Inspection (5)** | `import_model`, `load_sample_model`, `inspect_elements`, `measure_geometry`, `query_region` | Read-only STEP/IGES import, mm Z-up plane/hole extraction, dual previews, pitch/gap measurement |
| **4** | **Step 2: Alignment & Design Ledger (6)** | `upsert_requirement`, `list_requirements`, `add_question`, `resolve_question`, `propose_design`, `confirm_design` | Capture verbal/sketch/picked requirements, log ambiguities, freeze confirmed design specs |
| **5** | **Step 3: Part/Assembly Build & Iteration (6)** | `build_part`, `build_parametric_part`, `list_revisions`, `restore_revision`, `export_assembly`, `render_preview` | AST-sandboxed `build123d` modeling, parametric brackets/plates/collars, rollback, multi-part assemblies, dual previews |
| **6** | **Independent Geometry Audit (2)** | `check_interference`, `verify_part` | Real OCCT boolean intersection checks and G01–G03 engineering quality gates |
| **7** | **Step 4: Engineering Drawings & Delivery (2)** | `generate_drawing`, `export_delivery_bundle` | 1:1 HLR 4-view engineering drawings (DXF/SVG/PDF/PNG) and packaged ZIP deliverables |

## End-to-End Agent Playbooks

1. **Companion Bracket from Existing STEP Model** — `check_environment` → `create_project` → `import_model` (or `load_sample_model`) → inspect `original_preview.png` & open `original_3d_viewer.html` to pick mounting plane/holes → `measure_geometry` → `propose_design` → `confirm_design` → `build_part` / `build_parametric_part` → `verify_part` → `generate_drawing` → `export_delivery_bundle` → `project_commit` & `project_tag`.
2. **Multi-Round Iterative Design Revision** — Review `rev_001_preview.png` & `rev_001_3d_viewer.html` → adjust `build123d` code or parameters → `build_part` (`rev_002`) → compare or `restore_revision` if needed.
3. **Multi-Component Assembly** — Build individual parts (`rev_001`, `rev_002`, …) → `check_interference(revision_id, other_revision_id)` → `export_assembly(revision_ids=[...])` → inspect combined assembly STEP & offline 3D HTML.

## Documentation

- **Agent Skill Guide**: [`skills/talktostep/SKILL.md`](skills/talktostep/SKILL.md)
- **34-Tool Reference**: [`docs/TOOLS.md`](docs/TOOLS.md)
- **System Architecture**: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- **Development Conventions**: [`AGENTS.md`](AGENTS.md)
- **Changelog**: [`CHANGELOG.md`](CHANGELOG.md)
- **AI Crawler Index**: [`llms.txt`](llms.txt)

## Frequently Asked Questions

**How is TalkToSTEP different from traditional desktop CAD software (e.g., SolidWorks, FreeCAD, Fusion)?**
Desktop CAD suites require manual GUI sketching and clicking. TalkToSTEP is a headless, schema-validated local toolkit designed specifically for AI agents to inspect existing STEP/IGES geometry, write and verify parametric `build123d` (OpenCASCADE) parts, produce offline interactive 3D previews, and export 1:1 DXF/PDF engineering drawings.

**Does TalkToSTEP require a cloud LLM API key or an always-on web server?**
No. TalkToSTEP contains zero built-in LLM API calls and no resident web server. It runs 100% locally via CLI or `stdio MCP` so your own AI agent (Claude Code, Codex, Cursor, Gemini, etc.) orchestrates every step directly.

**How does TalkToSTEP prevent AI geometric hallucination?**
Original STEP/IGES files are inspected directly by OpenCASCADE to return exact millimeter Z-up coordinates, normals, hole diameters, and pitches. Every generated part executes inside an AST-validated subprocess sandbox, undergoes real OCCT boolean interference checks (`check_interference`, `verify_part`), and outputs static 4-view annotated previews plus an interactive offline 3D HTML viewer for visual verification.

**Where are proprietary STEP models, generated parts, and customer drawings stored?**
All real engineering projects live under `workspaces/<project_id>/`, which is strictly excluded by `.gitignore` from the public toolkit repository. Each project inside `workspaces/` can be versioned independently with its own local Git + Git LFS repository using `project_init`, `project_commit`, `project_tag`, and `project_restore`.

## License

MIT — see [LICENSE](LICENSE).
