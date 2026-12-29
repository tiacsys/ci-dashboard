<!-- SPDX-FileCopyrightText: 2026 TiaC Systems -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# The page

The menu on the left has the overview and all projects. On a phone it is a bar on top. The main area
shows one project at a time.

| View | Address | Content |
|---|---|---|
| Overview | `./` | One row for each project: state, last 30 days, time per PR, waiting time, last night. |
| Summary | `./?project=<name>` | The problem in one line, and at most four key numbers with their usual value. |
| Details | `./?project=<name>&view=details` | The newest night, and what changed since the last good night. |

- An address opens the same view for everybody. A name that does not exist gives a message.
- The order is that of the [states](states.md), the worst first, then the name. A passed project comes
  before a fresh one if its planned nights stopped or if its data is old.
- Data is old if the collector did not read the runs for 24 hours. Each view then says so.
- A day with some pushes or runs has one box: the worst state of the day. A green foot says that a
  later one passed.
- A pass in which no test ran on a board or emulator says "only built" or "only configured".
- A number without data is not there. ▲ is longer than usual, ▼ is fewer tests than in the last good
  night. The rules are in [states.md](states.md).
- A broken entry does not hide the others, and a broken part does not hide the rest of a view.

## Open it on your computer

`data` is a folder with the branch `data`:

```sh
out=$(mktemp -d) && uv run cidashboard site --data data --out "$out" && python3 -m http.server --bind 127.0.0.1 -d "$out" 8000
```

Then open <http://127.0.0.1:8000/>.

## How it is made

- The files are in `src/cidashboard/page`. There is no build step. `cidashboard site` copies them.
- `calc.js` has the calculations and texts, without a DOM. `ui.js` has what all views share,
  `details.js` the details, `app.js` the menu, the overview and the summary.
- Vue and Chart.js are files in the repo, see [vendor](../src/cidashboard/page/vendor/README.md).
  The page asks no other server.
- The Content-Security-Policy allows only files of the site. It needs no `unsafe-inline` and no
  `unsafe-eval`: the page uses the Vue build without the template compiler.
- Texts from reports become text, never HTML. `v-html`, `innerHTML` and templates are not used.

## Tests

`uv run pytest` runs the calculations with `node`, and the page in Chromium or Chrome.
Without these programs, the tests are skipped. If `CI` is set, they fail.
