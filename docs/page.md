<!-- SPDX-FileCopyrightText: 2026 TiaC Systems -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# The page

The menu on the left has the overview and all projects. On a phone it is a bar on top. The main area
shows one project at a time.

| View | Address | Content |
|---|---|---|
| Overview | `./` | One row for each project: state, last 30 days, time per PR, waiting time, last night. |
| Summary | `./?project=<name>` | The problem in one line, at most four key numbers with their usual value, and the charts. |
| Details | `./?project=<name>&view=details` | Where the time went: one pull request (`&pr=<number>`), the last 10, one night (`&night=<number>` or its date), and all nights. The failed tests, the unusual values and the changes of a night. The search for a test. |

- An address opens the same view for everybody. `&range=90`, `365` or `all` is the time range of the
  nights, the default is 30 days. If a project, a view, a pull request, a night or a range does not exist, the
  page says it. It never shows another one without a message.
- `&night=<date>` opens the newest night or push of the day. If there are more, the page says so, and the
  list has them with their time (UTC).
- The order is that of the [states](states.md), the worst first, then the name. A passed project comes
  before a fresh one if its planned nights stopped or if its data is old.
- Data is old if the collector did not read the runs for 24 hours. Each view then says so.
- A day with some pushes or runs has one box: the worst state of the day. A green foot says that a
  later one passed.
- A pass in which no test ran on a board or emulator says "only built" or "only configured".
- A number without data is not there. ▲ is longer than usual, ▼ is fewer tests than in the last good
  night. The rules are in [states.md](states.md).
- A broken entry does not hide the others, and a broken part does not hide the rest of a view.

## Charts

- Hover shows the values, and a click opens the details. A click on a name of the legend switches its
  curve or bars off and on. The axis then fits what is visible. If it does not start at 0, the chart
  says so. The numbers are also there as a table, for the keyboard and a screen reader.
- **Time until all checks are done:** grey bars for the earlier pull requests, dots for the last 10. The
  title says if the last 10 took longer, with the rule for [longer than usual](states.md). With fewer
  than 5 earlier ones, nothing is compared.
- If some pull requests took more than 3 times as long as nine of ten, the last bar has all of them.
- **The nights:** a range is calendar days. A night that is missing, or a number that is not known, is a
  gap. No value is left out: a cross marks a job that stopped before its tests, or early.
- **A time line:** a bar is grey while the job waits for a runner, then it has a colour. A workflow or a job
  has the same colour in all charts. A job of an earlier attempt has no start, so it is not in the time
  line of a night. The page names it.
- **Sums:** run times of jobs side by side are added, so the sum is more than the time that a person waits.
- Old runs do not say if a job stopped early. The charts then say from which day on it is known.
- **History of a test:** the axis of flash and RAM does not start at 0, and the chart says so.
- The changes since the last good night are known only for the newest night. The failed tests of a job
  come from the file of its run.
- The page reads `nights-30.json`, and `nights.json` only if it is necessary.

## Open it on your computer

`data` is a folder with the branch `data`:

```sh
out=$(mktemp -d) && uv run cidashboard site --data data --out "$out" && python3 -m http.server --bind 127.0.0.1 -d "$out" 8000
```

Then open <http://127.0.0.1:8000/>.

## How it is made

- The files are in `src/cidashboard/page`. There is no build step. `cidashboard site` copies them.
- `calc.js`, `prs.js` and `nights.js` have the calculations and texts, without a DOM. `ui.js` has what
  all views share, `plot.js` the chart, `pulls.js` the pull requests, `nightviews.js` the nights,
  `search.js` the search and history of a test, `details.js` the details, `app.js` the menu, the overview and the summary.
- Vue and Chart.js are files in the repo, see [vendor](../src/cidashboard/page/vendor/README.md).
  The page asks no other server.
- The Content-Security-Policy allows only files of the site. It needs no `unsafe-inline` and no
  `unsafe-eval`: the page uses the Vue build without the template compiler.
- Texts from reports become text, never HTML. `v-html`, `innerHTML` and templates are not used.

## Tests

`uv run pytest` runs the calculations with `node`, and the page in Chromium or Chrome.
Without these programs, the tests are skipped. If `CI` is set, they fail.
