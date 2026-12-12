---
name: huron-issues
description: Manages GitHub issues and the Huron Roadmap in karthedew/huron. Use when creating, editing, triaging, linking, prioritizing, closing or reopening issues, or checking roadmap coverage and blockers.
---

# Huron issues

Use `gh` with `-R karthedew/huron`. For a draft or review, leave GitHub unchanged. A request to create or update issues authorizes the corresponding GitHub changes.

## Find the issue and its place

1. Read the named issue, its discussion and its relationships. For new work, search **open and closed** issues for the outcome. Reuse an open issue that covers it. If a closed issue covers it, read the closing reason before deciding whether any work remains.
2. Start at [Huron Roadmap #35](https://github.com/karthedew/huron/issues/35). It is the single root. A product epic belongs under the roadmap. A task or decision belongs under its closest epic. Project-wide work without a narrower epic can go directly under #35.
3. Follow the native `parent` field to the roadmap. Keep an existing intermediate epic when connecting its subtree. Parentage describes scope. A blocker describes which work must finish first.

```sh
repo=karthedew/huron
gh issue list -R "$repo" --state all --search 'schema pin in:title,body'
gh issue view 35 -R "$repo" --json number,title,subIssues
gh issue view 30 -R "$repo" --json title,body,comments,labels,parent,blockedBy,blocking,state
```

## Create or edit

- Name the outcome in the title. For a task, describe what to build and give observable acceptance criteria. For a bug, include the observed and expected behavior. For a decision, state the question, options and what would settle it.
- Add `epic` to a parent that groups deliverables. Use an existing work label such as `enhancement`, `bug` or `documentation` for the subject.
- Triage and priority are separate. New product issues start with `needs-triage` unless the maintainer specifies another state. Use `needs-info`, `ready-for-agent` or `ready-for-human` when the issue warrants it. Change only the relevant triage label.
- Use `priority:high`, `priority:medium` or `priority:low` when the request establishes the priority. Read `gh label list -R "$repo" --limit 100` for their definitions. Preserve unrelated labels when changing priority.
- For an edit, read the latest body and change the requested sections. Preserve completed criteria, decisions and links. Use a comment to record verification or a dated update. Distinguish local test results from merged or released work.

Write the body to a file and pass `--body-file`. These examples use shell variables for the actual issue numbers, title and body file:

```sh
gh issue create -R "$repo" --parent "$parent" --title "$title" --body-file "$body_file" \
  --label enhancement --label needs-triage
gh issue edit "$issue" -R "$repo" --body-file "$body_file"
gh issue comment "$issue" -R "$repo" --body-file "$update_file"
gh issue edit "$issue" -R "$repo" --remove-label priority:medium --add-label priority:high
```

## Link issues

Set relationships on GitHub. A link or checklist in Markdown helps a reader, but does not set the relationship.

```sh
gh issue edit "$child" -R "$repo" --parent "$parent"
gh issue edit "$dependent" -R "$repo" --add-blocked-by "$prerequisite"
gh issue edit "$dependent" -R "$repo" --remove-blocked-by "$prerequisite"
```

For example, **#29 blocks #30**. The `blockedBy` field on #30 contains #29. Both issues have #28 as their parent, and #28 has #35 as its parent.

Check existing relationships first. Reparent only when the requested move calls for it. For a batch, create parents and prerequisites first. If a write fails partway, read GitHub again and apply only the missing changes.

## Close, reopen or audit

- Close delivered work with `gh issue close "$issue" -R "$repo" --reason completed`. Cite the result that meets the criteria. Keep a maintainer decision open until someone makes the decision.
- Close retired work with `--reason 'not planned'`. For a duplicate, use `--duplicate-of "$canonical"`. Reopen with `gh issue reopen "$issue" -R "$repo"` and check its parent and blockers.
- Keep the closed Wayfinder issues (#2–26, `wayfinder:*`) as history outside the active roadmap. Link to their discussions when they explain new work. Closing keeps comments and links. Permanent deletion requires explicit confirmation of the exact issues.
- For a bulk change, enumerate the full matching set first. The REST issues list includes pull requests. Exclude them and paginate:

```sh
gh api --paginate "repos/$repo/issues?state=open&per_page=100" \
  --jq '.[] | select(.pull_request == null) | [.number, .title] | @tsv'
```

For a roadmap audit, follow each listed issue's parents to #35. Report any missing path or cycle. After a write, read the affected issues again. Check the requested state, labels, parent and blocker direction. Return the issue links and identify any work that still needs a decision.
