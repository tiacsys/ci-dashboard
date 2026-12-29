# Personas, stories and needs

This page says for whom the dashboard is, and why. Each feature issue names the numbers of its stories.
If a feature has no story, it is not necessary.

## Personas

| Persona | Task | Uses the dashboard to |
|---|---|---|
| **Maintainer** | keeps the tests of a project healthy | see failures early and find their cause |
| **Developer** | works on a pull request (PR) | see if the PR is unusual |
| **Tech lead** | is responsible for all projects | decide where to look, and where to spend time or money |
| **AI agent** | answers questions and looks for causes, for one of the others | read the same data without the page |

## Stories

1. As a maintainer, I want to see in the morning if the night run was good, so that I notice a failure the same day.
2. As a maintainer, I want to see what changed since the last good night, so that I find the cause quickly.
3. As a maintainer, I want to see how flash and RAM develop, so that a sample does not outgrow its board unnoticed.
4. As a maintainer, I want to register a project with one entry, so that it takes no effort to join.
5. As a developer, I want to compare my PR with the earlier ones, so that I notice if it is unusually slow.
6. As a tech lead, I want to see all projects on one page, so that I know where to look first.
7. As a tech lead, I want to see trends over months, so that I can decide on computing power and clean-up.
8. As a tech lead, I want to send a link to exactly this view, so that we talk about the same numbers.
9. As an AI agent, I want to read the same data at fixed addresses, so that I can answer questions without reading the page.
10. As an AI agent, I want to get the changes with commit and run, so that I can look for the cause myself.
11. As a maintainer, I want to see which nightly failures come from tests that a PR had left out, so that I know if the basic set is still right.

Iteration 1 has the stories 1, 2, 4, 6, 7 and 9.

About story 1: GitHub often starts planned runs hours late. The result can come in the afternoon. The page always shows its age.

## Needs

| Need | A user needs to ... | Story |
|---|---|---|
| N1 | see the state of the last night, and if a test ran at all | 1 |
| N2 | see how old this state is, and which nights are missing | 1 |
| N3 | see what is different from the last good night: tests, times, commits | 2 |
| N4 | see the failed step or the reason, with a link to the run and its logs | 2 |
| N5 | select a sample and a board, and see its flash and RAM over time | 3 |
| N6 | enter a project in one place, and see if the entry is wrong | 4 |
| N7 | compare the times of a PR with those of earlier PRs | 5 |
| N8 | see all projects on one page, with the problems at the top | 6 |
| N9 | select a time range, and see tests, test time, CI time and delays in it | 7 |
| N10 | send an address that opens the same view | 8 |
| N11 | read the newest state as one small file at a fixed address | 9 |
| N12 | know the format, and that a program does not break after a change | 9 |
| N13 | read the changes with commit, run and reason | 10 |
| N14 | see which failures of a night come from tests that a PR had left out | 11 |
