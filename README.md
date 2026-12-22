# Vincent Lauriat — Toolkit

A personal collection of Claude Code plugins. Built as a hobby.

## Install

```shell
/plugin marketplace add vincentlauriat/toolkit
```

Then browse with `/plugin` or install directly:

```shell
/plugin install audit-report@vincentlauriat-toolkit
/plugin install marcel@vincentlauriat-toolkit
```

## Plugins

### `audit-report`

Generate exhaustive audit dossiers on any company, product, technology, or market — like a strategy consulting firm.

```shell
/audit-report Apple
/audit-report "marché des LLM" --lang fr
/audit-report OpenAI --depth full --swot --esg
/audit-report Notion --depth quick --brief
```

Produces a structured `audit-{subject}/` folder with up to 10 Markdown sections (history, market, technical, pricing, competition, financials, future outlook, ESG, SWOT, HR) plus machine-readable JSON artifacts (`_data.json`, `_sources.json`, `_manifest.json`).

**Options**: `--depth quick|full` · `--lang en|fr` · `--mode parallel|sequential|solo` · `--swot` · `--esg` · `--rh` · `--brief` · `--watch` · `--app-mode`

### `marcel` — Marcel, frame an app before coding

*Formerly `app-specs`. If you installed it, run `/plugin uninstall app-specs@vincentlauriat-toolkit`, then install `marcel`.*

Marcel speaks as a coach: he explains why each question matters and what each term means, in plain words. He speaks French, English, Brazilian Portuguese and European Portuguese, and writes the documents in any of them.

Frame an app — a new idea (greenfield) or an existing codebase (brownfield) — as a one-page overview plus six consistent documents written in `docs/specs/`.

- **Greenfield**: a short interview (four rounds, multiple-choice where possible), then the seven documents.
- **Brownfield**: reads the code first and asks only what the code cannot tell (goal, audience, out of scope, planned features). Every fact cites the file it was observed in, every feature is marked shipped or planned, contradictions with existing docs are listed (the code wins by default), and the implementation plan covers only the gap.
- **Update**: once specs exist, edits them in place — add a feature, record a technical change, resync with the code — and logs the revision.

```shell
/marcel "an app that suggests recipes from what's left in the fridge"   # greenfield
/marcel                                                                # brownfield, inside an existing repo
```

Produces `00-overview.md` (project presentation and document map, written last), `01-prd.md`, `02-trd.md`, `03-user-flows.md`, `04-design-brief.md`, `05-data-model.md` and `06-implementation-plan.md`. Unknown answers become flagged assumptions collected in the PRD's open questions; a traceability table links every priority feature to its screens, entities and tasks, and is checked before the skill reports done by a shipped script (`check.py`, with a self-test that proves it catches failures).

No terminal? Marcel can also be installed from Cowork in Claude Desktop, then used from the claude.ai chat or the iPhone app (with no control room there): see *Which device?* in the guide.

**User guide**: https://vincentlauriat.github.io/toolkit/marcel/ — what to prepare, a walkthrough of a session (new idea and existing codebase), how to read the result, building from the specs and keeping them up to date.

**Python 3** is needed for the checker and the control room; without it Marcel still interviews and writes the documents, and nothing of the plugin starts Python (on a Mac without the Command Line Tools, it never runs the `python3` stub that would offer to install them). Optional: `mmdc` ([mermaid-cli](https://github.com/mermaid-js/mermaid-cli)) to render the Mermaid diagrams; without it they are only checked statically.

#### The control room

From the first interview question, Marcel opens a local web page that follows the run live: interview rounds, documents as they are written, agents at work, commands, and the checker's results. It speaks the same four languages as Marcel. The chapters after the specs are shown as upcoming: Marcel still stops after the specs.

- **Fact or narration**: agents, commands, written files and the checker's results are recorded by the plugin's hooks, while what Marcel tells you is shown as narration, visibly apart.
- **Hooks stay out of the way**: the hooks start Python only in a folder holding a Marcel run, and always exit quietly. A run belongs to the Claude session that started it: other sessions in the same folder are not recorded. Only Marcel's own checker, with its own verdict line, shows as a check result.
- **Permissions, asked once**: the control room and the checker run through `room`, a small tool the plugin ships as a local MCP server (Python, standard library only). Claude Code starts it with every session, in any folder, but only when a usable Python 3 is there; it then stays idle (one small Python process) until Marcel calls it. Without a usable Python 3 it does not start, and Claude Code lists it as a failed server, with no other effect. Claude Code asks once per project to let Marcel update its control room: choose the option that says not to ask again, and it never asks again in that project. Marcel tells you just before his first call. Where the tool is not available, he falls back to his journal, server and checker commands, pre-approved only during the turn Marcel is invoked in (`allowed-tools`).
- **Requirements**: Claude Code on your computer (terminal, or a local session of the Desktop app's Code tab) and Python 3. Nothing else to install, and no Node at runtime. The claude.ai chat and the iPhone app have no control room.
- **Privacy**: the server listens on `127.0.0.1` only and rejects requests without the run's random key, apart from a bare `/health` probe that only answers `ok`; the control room sends nothing off your machine. Its journal stays in `.marcel/` in your project, which ignores itself for git (and is also added to `.gitignore` if the folder you opened Claude in has a `.git` or a `.gitignore`), with secret-looking values masked in commands.
- **Stopping it**: the closing report gives the stop command with the paths filled in (you can also ask Marcel to stop it). It has this form, and the server also stops by itself after 4 hours with no page open:

  ```shell
  python3 "<plugin-dir>/runtime/marcel_server.py" stop --project "<project>"
  ```

- **Optional**: Marcel works without it. If `python3` is missing (the `room` server then shows as failed in Claude Code's MCP list) or the page cannot start, he says so in one line and the interview carries on.
