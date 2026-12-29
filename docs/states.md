<!-- SPDX-FileCopyrightText: 2026 TiaC Systems -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Nights and states

The dashboard calculates the nights from the stored runs (`src/cidashboard/nights.py`).
A change of a rule also changes old nights. To print the nights:

```sh
uv run cidashboard nights --data <folder of the branch data>
```

## A night

- A night is a planned run of the lead workflow (`night` in `projects.yaml`), and the runs that it starts.
- A run belongs to it if GitHub created it on `main` in the 60 seconds after the end of the lead run.
- For a project with `event: push`, each push to `main` is a night. Other push runs of the same commit belong to it.
- The id of a night is the id of the lead run, not a date: a night can start after midnight.
- If a run has some attempts, the last one counts. A run in `exclude.yaml` does not count.
- If the lead run is repeated, the following runs start again. The newest run of a workflow counts.

## Date of a night, and missing nights

Each planned start (`planned` in `projects.yaml`) is a slot. A night belongs to the last slot before the start
of its lead run, and has the date of this slot, in the time zone of the project. A run of GitHub can start many
hours late.

- No date occurs twice. If two lead runs belong to one date, the newest wins. This can happen on the day on
  which the start time changes.
- **Missing night:** a date without a night, when the next slot begins. A hidden run leaves such a date too.
- A project without `planned` has no dates and no missing nights.

## State of a job

The first rule that matches counts.

| State | Rule |
|---|---|
| `failed` | A test failed, has an error or is `blocked` (as twister counts it). Or tests passed, but the job is not green (for example `failure` or `cancelled`). The result names the failed step. |
| `entry-does-not-fit` | The job of the entry is not in the run, or its step is not in the job. |
| `no-test-ran` | The test step did not start, or no test passed at the expected depth. |
| `no-report` | The test step started, but there is no complete report. |
| `passed` | At least one test passed at the expected depth, none failed. |

The expected depth is `depth` of the job:

| `depth` | A test counts if it is |
|---|---|
| `configure` | `passed` or `not run` |
| `build` | `passed` or `not run`. In `twister.json` it also needs `build_s` or `run_s`. |
| `run` | `passed`, with `run_s`. A test without a platform needs no `run_s`, if the name of the report does not start with `twister`. |

The result also has the number of tests that did not reach the depth (`not_run`). A job is `passed` if one
test reached it and none failed, also if others did not run.

A report with tests that cannot be read (`report_error`, `bad_tests`) is not complete.

## State of a night

The worst state of its jobs counts: `failed`, `no-test-ran`, `entry-does-not-fit`, `no-report`, `passed`.

- A night **runs** as long as a job is not there, up to 24 hours after the end of the lead run. It has no state.
  The newest complete night counts.
- After 24 hours, a job whose run is not there is `no-test-ran`. If no stored run has its workflow, it is
  `entry-does-not-fit`.
- A job that was added to `projects.yaml` later is not part of older nights.
- A **good night** has only `passed` jobs.

## Changes since the last good night

The newest complete night is compared with the last good night before it. Without a good night in the
data, it is compared with the night before. A night that runs does not count.

A night that passes but lost tests is good. So **missing** tests, removed jobs and a lower depth are
compared with the last 7 good nights. A test that was in one of them and is not in the newest night is
missing, with the date on which it was last there. After 7 good nights it leaves the list. For a project
with `event: push`, the good pushes of the last 7 days count, and at least 7.

| Change of a test | Rule |
|---|---|
| new | It is there now, and was not. |
| missing | It was there and is not: gone or skipped. Or it reached the depth of its job, and now does not. |
| newly failed | It fails now, and did not fail. A new test that fails is both. |
| repaired | It failed, and now reaches the depth of its job, at least as deep as when it failed. A test that failed while it ran must run. |

- A test is compared in its job. A skipped test is not there.
- A job is compared only if its report is complete: the job or its test step is green, or the job is
  red because tests failed. A job that stopped or was cancelled has only a part of its tests. Its
  tests are not compared, and the state of the job shows what happened.
- A job that is red because of tests can also have stopped early. If tests are not in its report,
  they are not called missing: `missing_unknown` is `true`. New failures are listed.
- A job that was removed from `projects.yaml`, and a depth that got lower (for example `run` to
  `build`), are named.
- `same_commit` is `true` only if each job that did not pass had the commit of the last good night in
  the first night of its row of nights with this state. `same_commit_jobs` names the jobs for which
  this is true. A job with a failed test that did not fail in that first night is not one of them.
  The cause is then probably outside of the repo, for example a runner, a server, or a dependency
  that follows a branch.
- Times are shown for both nights, without a mark. A mark for unusual values comes later.
