# Register a project

A project joins the dashboard with one entry in [`projects.yaml`](../projects.yaml).
The project does not change and needs no key.

## Before you start

- The repo is a public repo of `tiacsys`. The dashboard does not read other repos.
- The workflows of the project ran on `main` at least once.

## Steps

1. Add the entry to `projects.yaml`. Use the example below.
2. Copy the names from the project (see [Find the names](#find-the-names)).
3. Optional: check the entry on your computer (see [Check](#check)).
4. Open a pull request. The job "Check the project list" checks the entry.
5. If the job fails, read the message in the log of the job and correct the entry.

## Find the names

| Name | Where |
|---|---|
| workflow file | In the repo, folder `.github/workflows/`. |
| job | On GitHub, open **Actions** and then a finished run of `main`. The jobs are in the list on the left. |
| step | Open the job. The log shows one line for each step. |
| report | On the **Summary** page of the run, section **Artifacts**. |

A job from a reusable workflow has two parts in its name, for example `check / check`. Write both.

## Example

```yaml
affirmatrix:                    # short name: a-z, 0-9, "-" and "_"
  repo: tiacsys/affirmatrix
  night:
    workflow: checks.yml        # file name in .github/workflows/
    event: push
  pull_requests:                # optional
    workflow: checks.yml
  jobs:
    tests:                      # short name of the job in the dashboard
      workflow: checks.yml
      job: "Tests (Python 3.14)"
      step: "Run the tests"
      report: [test-report-3.14]
      depth: run
```

## Fields

| Field | Content |
|---|---|
| `repo` | `tiacsys/<name>` |
| `night.workflow` | The lead workflow. One finished run of it is one night. |
| `night.event` | `schedule` for a night run. `push` if there is no night run: then each push to `main` counts. |
| `night.planned` | Only for `schedule`, and necessary there. See [Planned time](#planned-time). |
| `pull_requests` | Optional. Without it, the dashboard has no times of pull requests. |
| `pull_requests.workflow` | File name of the workflow with the tests of a pull request. The checks of a pull request count when it passed. |
| `pull_requests.ignore` | Optional. File names of workflows that do not count, for example one that starts when a pull request is closed. |
| `logs_days` | Optional. How many days GitHub keeps the logs of the repo. The default is 90. |
| `jobs` | The jobs that have tests. The workflow can be a different one from the lead workflow. |
| `jobs.<name>.workflow` | File name of the workflow. |
| `jobs.<name>.job` | Job name as GitHub shows it. A matrix job includes the value, for example `Test (board_a)`. |
| `jobs.<name>.step` | Name of the step that runs the tests. |
| `jobs.<name>.report` | Optional. Names of the artifacts with the report. The dashboard uses the first one that exists. |
| `jobs.<name>.depth` | What the job does with the tests: `configure`, `build` or `run`. |

Two jobs of a project cannot have the same `workflow` and `job`.

### No report yet

Leave out `report`. Then the dashboard shows only the state and the times of the job.
If you already know the name of the artifact, you can write it. Then the check gives a warning until a run has it.

### Depth

Some jobs only configure or build the tests. Without the depth, their numbers look like passed tests.

### Planned time

`planned` says when GitHub is asked to start the night run. It is the time of the `cron` line of the lead workflow:

```yaml
on:                                # in the workflow of the project
  schedule:
    - cron: "0 2 * * *"            # minute 0, hour 2
      timezone: 'Europe/Berlin'    # without this line, the time is in UTC
```

```yaml
    planned:                       # in projects.yaml
      - {from: 2026-01-01, at: "02:00 Europe/Berlin"}
```

If the workflow has no `timezone`, write `UTC`, for example `"02:00 UTC"`.

`from` is the first day on which this time is valid. In the first line, use a day before the oldest run.
If the project moves its night run, add a line with the day of the change. Do not change the old line:
old nights keep their old value.

## Check

The check reads the last 20 finished runs of each workflow on `main` of the repo itself.
For `pull_requests`, it reads the list of workflows and the newest run that passed in a pull request.

| Result | Cause |
|---|---|
| error | The format is wrong. |
| error | The repo is not public. |
| error | A workflow, job or step is not in these runs. The message shows the names that are there. |
| error | A workflow of `pull_requests` does not exist. |
| error | The newest report of a job cannot be downloaded or converted. |
| warning | The workflow of `pull_requests` has not passed in a pull request yet. |
| warning | No run has a report with these names. The project can join before it uploads reports. |

To run the check on your computer, with the [GitHub CLI](https://cli.github.com/) logged in:

```sh
GH_TOKEN="$(gh auth token)" uv run cidashboard check
```

To check only the format, without the network:

```sh
uv run cidashboard check --offline
```

## Remove a project and its data

Do this for example if a repo is private now. The collector and **Publish** leave such a repo out
by themselves, but its stored data stays on the branch `data`, which everybody can read.

1. Remove the entry from `projects.yaml`, and its lines from `exclude.yaml`, by a pull request.
2. Delete the files:

   ```sh
   git clone --branch data https://github.com/tiacsys/ci-dashboard data
   git -C data rm -r --ignore-unmatch runs/<project> pulls/<project>
   git -C data commit --signoff -m "Remove <project>"
   git -C data push
   ```

3. Start the workflow **Publish**. The new site does not have the project.

The history of the branch still has the files. To remove them from the history too, replace the branch
by one new commit, and ask GitHub Support to delete the old commits:

```sh
git -C data switch --orphan new
git -C data checkout data -- runs pulls collected.json
git -C data commit --signoff -m "Import runs"
git -C data push --force origin new:data
```
