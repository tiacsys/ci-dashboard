# The collector

The collector reads the finished runs of the projects and stores their times and tests, and the times
of the checks of their pull requests.
It only reads the projects.

## Start it

The workflow **Collect** starts every three hours. It stores the files on the branch `data`.
To start it by hand: **Actions**, workflow **Collect**, button **Run workflow** (branch `main`).

As long as the branch `data` does not exist, the workflow does nothing and shows a notice.
The first import creates the branch:

```sh
git clone https://github.com/tiacsys/ci-dashboard import
git -C import switch --orphan data
GH_TOKEN="$(gh auth token)" uv run cidashboard collect --data import
git -C import add runs pulls collected.json
git -C import commit --signoff --message "Import runs"
git -C import push origin data
```

On your computer, with the [GitHub CLI](https://cli.github.com/) logged in:

```sh
GH_TOKEN="$(gh auth token)" uv run cidashboard collect --data data
```

| Option | Content |
|---|---|
| `--data <folder>` | Where the files go. Necessary. |
| `--days <number>` | How old a run can be, also a run of a pull request. The default is 30. |
| `--since <date>` | First day, for example `2026-01-31`. Instead of `--days`. |
| `--copy <folder>` | A local copy of one repo, see [Import old runs](#import-old-runs). |

If the collector reaches the request limit of GitHub, it stops. The next start continues.

## Import old runs

GitHub deletes reports after some weeks (`bridle`: 30 days), and later the steps of old jobs.
An import stores what is still there, once:

```sh
GH_TOKEN="$(gh auth token)" uv run cidashboard collect --since 2026-01-01 --data data
```

This also stores the checks of old pull requests.

Old runs have less data: no `tests` if GitHub deleted the report, no `failed_step` and `test_step`
if GitHub gives no steps.

A copy that was made earlier has more. `--copy` reads it in the same way as GitHub, and takes from
GitHub what the copy does not have, also for a zip that is damaged. The folder has `runs-main.jsonl` (one run of `main` in each line),
`jobs/<run id>.json`, `artifacts.tsv` (id, name, size, created, expires, run id, branch) and `zip/<artifact id>.zip`.

To create the branch `data` with such an import, use the commands in [Start it](#start-it), with
`--since <date> --copy <folder>`. A file that is stored stays, also if the copy has more for this run.
So import before the first start of **Collect** that finds the branch.

## What it stores

The collector stores runs of the workflows in `projects.yaml`, on `main` of the repo itself.
The checks of pull requests have files of their own, see [Pull requests](#pull-requests).
It refuses a repo that is not public.

`collected.json` has, for each project, the time when the collector last read its list of runs.

One file for each run and attempt: `runs/<project>/<year-month>/<run>-<attempt>.json`.
A stored file is not changed, with one exception (see [Reports that cannot be read](#reports-that-cannot-be-read)).
The next start stores only what is missing.
So a job that you add to `projects.yaml` later is not in the runs that are stored already.

A run is stored when each of its jobs has a result. If not, the next start takes it.
If a run that is more than one day old cannot be stored, the collector stores all others and then ends with an error.

| Field | Content |
|---|---|
| `format` | Version of this format: 1. |
| `project`, `workflow` | Names from `projects.yaml`. |
| `run`, `attempt` | Id and attempt of the run on GitHub. |
| `event` | `schedule`, `push`, `workflow_run`, or `workflow_dispatch` (started by hand). |
| `branch`, `commit` | `main`, and the first 8 characters of the commit. |
| `conclusion` | Result of the run. |
| `planned` | Planned start. Only for the first attempt of a scheduled night run. |
| `created`, `ended` | Creation of the run, and end of its last job. UTC. |
| `logs_until` | The last day of the logs on GitHub. |
| `jobs` | The jobs of `projects.yaml` that the run has. |

| Field of a job | Content |
|---|---|
| `job` | Name in `projects.yaml`. |
| `depth` | `configure`, `build` or `run`, from `projects.yaml` at the time of storage. |
| `conclusion` | Result of the job. |
| `failed_step` | Name of the first failed step, or `null` if no step failed. |
| `test_step` | Result of the test step, for example `success` or `skipped`. |
| `copied` | `true` if the job ran in an earlier attempt. Do not count its time again. |
| `wait_s` | Seconds from the creation of the job to its start. |
| `ci_s` | Seconds from the start of the job to its end. |
| `steps` | The steps that ended, see below. |

| Field of a step | Content |
|---|---|
| `name`, `conclusion` | Name and result. |
| `start_s` | Seconds from the start of the job to the start of the step. |
| `duration_s` | Seconds from the start of the step to its end. |

A missing value has no field.

- A job that never started has no `wait_s` and no `ci_s`. A copied job has no `wait_s`.
- GitHub gives no steps for old runs. Then `failed_step`, `test_step` and `steps` are missing.
- A step that was skipped has no times. Older files have no `steps`.

## Pull requests

If a project has `pull_requests` in `projects.yaml`, the collector stores how long the checks of each pull
request took. One file for each pull request and commit: `pulls/<project>/<number>-<commit>.json`.
A stored file never changes, also if somebody repeats a check later.

Rules:

- The test run is the newest run of `pull_requests.workflow` for the commit that passed.
- The pull request is the one that was open for this branch when the test run started.
- A run belongs to it if it has the same commit and branch, and GitHub created it less than 10 minutes before or
  after the test run. Of each workflow, the newest one counts.
- These runs do not count: skipped, cancelled, of a workflow in `ignore`, or created when the pull request
  was closed.
- The collector stores the file when all these runs have ended, at the earliest 10 minutes after the start of the
  test run. Some of them can have failed.
- Only jobs that had a runner count. Actions can add a report to a run as a job, also days later. It has no
  runner. A job that ends before it starts, because clocks differ, has a run time of 0.
- If a run was repeated, its last attempt counts, and its times start with this attempt.

Some checks can never be stored. The answers of GitHub that say so:

- A run did not end in 7 days.
- No pull request has the commit.
- No job had a runner.
- GitHub does not have the jobs of a run any more.
- The answer has an unexpected form.

One such answer can be a fault of GitHub. So the collector tries again after one day, and stops after 3 tries. It does
this only for a test run that is older than one day. `pulls/<project>/left-out.json` has these commits, with the
reason, the number of tries and the time of the last one. To try again earlier, remove the entry.

A request that fails for another reason, also "not found" for a list of runs or pull requests, says nothing
about the commit. The next start tries again. After 5 failures in a row, the collector stops for this project.

| Field | Content |
|---|---|
| `format`, `project` | As for a run. |
| `pr`, `title` | Number, and title at the time of storage. The title is untrusted text. |
| `commit`, `branch` | The first 8 characters of the commit, and the branch of the pull request. |
| `fork` | Only for a pull request from a fork: the id of its repo on GitHub. |
| `runs` | The runs, see below. The name of the author is not stored. |

| Field of a run | Content |
|---|---|
| `workflow`, `name` | File name and name of the workflow. |
| `run`, `attempt`, `conclusion` | Id, last attempt and its result. |
| `created` | Creation of the first attempt. UTC. |
| `started` | Start of the last attempt. UTC. |
| `jobs` | All jobs that had a runner. |

| Field of a job | Content |
|---|---|
| `job`, `conclusion` | Name on GitHub, and result. |
| `wait_s` | Seconds from the start of the run to the start of the job. This includes waiting for other jobs. |
| `ci_s` | Seconds from the start of the job to its end. |
| `copied` | `true` if the job ran in an earlier attempt. Then there is no `wait_s`. |
| `steps` | As for a run. |

A start with nothing new needs 2 requests to GitHub for each project, and 1 more for each 100 test runs that passed.
A new file needs about 6 requests.

## Tests

The collector reads the first artifact of `report` that the job uploaded: `twister.json`, or JUnit XML.

| Field of a job | Content |
|---|---|
| `report` | Name of the artifact. |
| `tests` | One entry for each test that was not skipped. |
| `skipped` | Names of the skipped tests: `{"reason": {"platform": ["name"]}}`. |
| `bad_tests` | Number of tests or test cases that cannot be read. They are left out. |
| `report_error` | Why the report cannot be converted. Then there are no `tests`. |
| `report_id` | Id of the artifact, as long as the collector tries it again. |

| Field of a test | Content | Source |
|---|---|---|
| `name`, `state` | State: `passed`, `failed`, `error`, `blocked`, `not run`, `unknown`. | both |
| `platform` | Board. A JUnit report that is not from twister has none: then `""` in `skipped`. | both |
| `run_s` | Run time in seconds. | both |
| `reason` | Why it failed, see [Reasons](#reasons). | both |
| `build_s` | Build time in seconds. | `twister.json` |
| `flash_b`, `ram_b` | Memory in bytes. | `twister.json` |
| `retries` | Number of repeats. | `twister.json` |
| `cases` | `[name, state, seconds]`; without a time, `[name, state]`. | `twister.json` |

A time of 0 in a report means "no value", so the field is missing. Log lines are not stored.

One report can hold more than one twister run. Then one `name` and `platform` can occur twice in a job,
for example one row that only configured and one that ran. All rows are stored.
A program that needs one result for the pair uses this rule:

1. A row with `failed` or `error` wins.
2. If not, the row with the greatest depth counts: run, then built, then configured.

A row shows "run" if it has `run_s`, and "built" if it has `build_s` and no `run_s`. Else it shows "configured".
A JUnit report has no `build_s`, so it cannot tell "built" from "configured": the `depth` of the job says it.
No row is deeper than the `depth` of its job.
`blocked` (no result, because of another failure) counts as failed. `not run` never counts as passed for a job with
the depth `run`.
A skipped test does not count. A row in `tests` wins against the same pair in `skipped`.

### Reasons

A message can hold paths, host names and user names. So the collector does not store it as it is.

- A failed test: the known words of twister (for example `Timeout`, `Build failure`, `rc=1`),
  or the type of a Python error (for example `ValueError`). If there is neither, there is no `reason`.
- A skipped test: the known words of twister, or `pytest.skip`. A text that starts with `Quarantine: ` is kept,
  but it becomes `Quarantine` if a part of it looks like a path, a host name, an address or `user@host`.

The names of tests are stored as the report has them.

### Reports that cannot be read

A job has no `report` if it uploaded none, or if GitHub deleted it already. This is normal.

A report can be damaged or too large (20 MB as archive or `twister.json`, 100 MB unpacked),
or the collector can have a fault. Then the run is stored with `report_error`, or with `bad_tests`
if only some tests are wrong. The collector ends with an error once.
Each later start converts the report again. If it gets more tests, the file changes:
this is the one case in which a stored file changes. When all tests are read, or when GitHub does not
have the report any more, `report_id` is removed and the file is final.

## Hide a run

Add the run to [`exclude.yaml`](../exclude.yaml) in a pull request, with the reason.
The id of the run is the number at the end of its address on GitHub.

```yaml
bridle:
  - {run: 52250775627, reason: "The runner had no network."}
```

The stored file stays. The pages that come later do not show the run.
