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

Interviews you about an app idea as a coach, then writes a one-page overview and six consistent documents: PRD, TRD, user flows, design brief, data model and implementation plan. Also documents an existing codebase and updates existing specs. A local web page follows the run live. Speaks French, English, Brazilian Portuguese and European Portuguese.

```shell
/marcel "an app that suggests recipes from what's left in the fridge"
```

Marcel has its own repository: [vincentlauriat/marcel](https://github.com/vincentlauriat/marcel) (source, issues, roadmap). [User guide](https://vincentlauriat.github.io/marcel/).
