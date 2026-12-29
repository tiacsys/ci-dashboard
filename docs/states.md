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
- Times are shown for both nights. Which of them are unusual says the next part.

## Unusual times and sizes

A time or a size gets a **mark** if it is outside the usual range of the 30 nights before it, and
differs from their median by at least 10 % (times) or 1 % (flash, RAM). A time must also differ by a
least amount:

| Value | Least difference |
|---|---|
| waiting time | 60 s |
| CI time of a job | 3 min |
| run time and build time of a test | 5 s |
| start delay | 30 min |
| flash, RAM | none |

All three must be true. The limits are one table, `LIMITS` in `usual.py`. A mark is information: it
never changes a state.

- The usual range is the middle half of the values, plus 1.5 times its width on both sides.
- With fewer than 10 earlier nights that have the value, nothing is marked. `judged` and `not_judged`
  count the values that could be judged and those that could not: a night or job without `marks` and
  with `not_judged` was not judged in full.
- Marked: the start delay of the night, waiting time and CI time of a job, and build time, run time,
  flash and RAM of a test.
- CI time counts only if the job or its test step is green: a job that stopped early is not faster.
  It is also not judged if clearly fewer tests ran than usual: less than 90 % of the median of the
  30 nights before. Without a report, the number is not known and the CI time is judged.
- The values of a test count if it passed or was built, in a green job or in a job that is red
  because of tests. A copied job does not count.
- **A slow change over many nights is not marked**: the usual range moves with it. A rise of 0.5 to
  5 % a night gets no mark. Look at the curve.

## Longer than usual

`index.json` compares three times with their usual value (`src/cidashboard/times.py`):

| Time | Now | Usual |
|---|---|---|
| Total time of a pull request | median of the last 10 | median of up to 100 before |
| Waiting time of a pull request | median of the last 10 | median of up to 100 before |
| Duration of a night | newest complete night | median of the 30 nights before |

- Each pull request counts once, with the newest checks whose test run passed. If it has a run in `exclude.yaml`, these
  checks do not count.
- The waiting time is that of the job that ended last, from the start of the first check.
- The duration of a night includes the time until a person repeats a run. The time of a pull request does not.
- A night in which a job stopped early is shorter, not faster. A job stopped early if no test ran, if a step
  failed before the tests, or if it was cancelled in the tests.
- For old runs, GitHub gives no steps and no reports. Then nobody knows if a job stopped early, and the night has
  no `stopped_early`. A short time is no evidence.
- Only nights in which no job stopped early count for the usual value, if there are at least 5. If not, all count.

A time is **longer than usual** if one of these rules is true:

- It is above the usual range, and longer than the median by at least 10 % and 60 s. For a night, the usual
  range ends as in the part before. For pull requests it ends with the middle half of the values, because the value of
  now is a median itself.
- It is more than 3 times the median, and at least 5 minutes longer. This also finds a change that a wide range hides.

With fewer than 5 earlier values, there is no usual value.
