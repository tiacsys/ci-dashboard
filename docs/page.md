<!-- SPDX-FileCopyrightText: 2026 TiaC Systems -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# The page

The start page shows each project with its state, the last 30 days and the number of passed tests.
A day with some pushes or runs has one box: the worst state of the day. A green foot says that a
later one passed. The table has one row for each.
A card with a problem, or with changed tests, shows the changed tests and whether the problem started
without a new commit, and the unusual times and sizes. The rest opens with "Since the last good night": what was not compared, the
commits, the runs and the times of the jobs.
It reads only [`index.json`](api.md). The order is that of the [states](states.md), the worst first,
then the name. A passed project comes before a fresh one if its planned nights stopped or if its
data is old. A pass in which no test ran on a board or emulator says "only built" or
"only configured".
Data is old if the collector did not read the runs for 24 hours.

## Open it on your computer

`data` is a folder with the branch `data`:

```sh
out=$(mktemp -d) && uv run cidashboard site --data data --out "$out" && python3 -m http.server --bind 127.0.0.1 -d "$out" 8000
```

Then open <http://127.0.0.1:8000/>.

## How it is made

- The files are in `src/cidashboard/page`. There is no build step. `cidashboard site` copies them.
- Vue and Chart.js are files in the repo, see [vendor](../src/cidashboard/page/vendor/README.md).
  The page asks no other server.
- The Content-Security-Policy allows only files of the site. It needs no `unsafe-inline` and no
  `unsafe-eval`: the page uses the Vue build without the template compiler.
- Texts from reports become text, never HTML. `v-html`, `innerHTML` and templates are not used.

## Tests

`uv run pytest` runs the calculations (`calc.js`) with `node`, and the page in Chromium or Chrome.
Without these programs, the tests are skipped. If `CI` is set, they fail.
