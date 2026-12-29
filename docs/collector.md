# The collector

The collector reads the finished runs of the projects and stores their times.
It only reads the projects. It does not store the test results yet.

## Start it

On your computer, with the [GitHub CLI](https://cli.github.com/) logged in:

```sh
GH_TOKEN="$(gh auth token)" uv run cidashboard collect --data data
```

| Option | Content |
|---|---|
| `--data <folder>` | Where the files go. Necessary. |
| `--days <number>` | How old a run can be. The default is 30. |

## What it stores

The collector stores runs of the workflows in `projects.yaml`, on `main` of the repo itself.
It does not store runs of pull requests. It refuses a repo that is not public.

One file for each run and attempt: `runs/<project>/<year-month>/<run>-<attempt>.json`, on the branch `data`.
A stored file is never changed. The next start stores only what is missing.
So a job that you add to `projects.yaml` later is not in the runs that are stored already.

A run is stored when each of its jobs has a result. If not, the next start takes it.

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
| `conclusion` | Result of the job. |
| `failed_step` | Name of the first failed step, or `null` if no step failed. |
| `test_step` | Result of the test step, for example `success` or `skipped`. |
| `copied` | `true` if the job ran in an earlier attempt. Do not count its time again. |
| `wait_s` | Seconds from the creation of the job to its start. |
| `ci_s` | Seconds from the start of the job to its end. |

A missing value has no field.

- A job that never started has no `wait_s` and no `ci_s`. A copied job has no `wait_s`.
- GitHub gives no steps for old runs. Then `failed_step` and `test_step` are missing.

## Hide a run

Add the run to [`exclude.yaml`](../exclude.yaml) in a pull request, with the reason.
The id of the run is the number at the end of its address on GitHub.

```yaml
bridle:
  - {run: 52250775627, reason: "The runner had no network."}
```

The stored file stays. The pages that come later do not show the run.
