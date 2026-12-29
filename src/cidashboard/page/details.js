// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The details of a project.
"use strict";

(function (root) {
  const { h, onMounted, watch } = Vue;
  const { of, external, table, part } = ui;

  function items(lines) {
    return h("ul", {}, lines.map((line) => (typeof line === "string" ? h("li", {}, line) : line)));
  }

  function problemItem(project, job, problem, now) {
    const url = calc.githubUrl(project.repo, problem.run_url);
    const logs = calc.logsText(problem.logs_until, now);
    return h("li", {}, [
      calc.problemText(project, job, problem),
      url ? " " : null,
      url ? external(url, [`Run of ${job}`, of(project.project)]) : null,
      url && logs ? h("span", { class: "muted" }, ` ${logs}`) : null,
    ]);
  }

  function commitLine(project) {
    const { compare_url: compare, night_commits: commits } = project.changes;
    const url = calc.githubUrl(project.repo, compare);
    if (commits.length < 2) return h("li", {}, `No new commit: ${calc.text(commits[0].commit)}.`);
    const list = commits.map((commit) => `${calc.text(commit.commit)} (${calc.day(commit.date)})`).join(", ");
    return h("li", {}, [
      `Commits of the ${calc.unit(project) === "push" ? "pushes" : "nights"}: ${list}. `,
      url ? external(url, ["All commits between them on GitHub", of(project.project)]) : null,
    ]);
  }

  // A link to the run of the night that is compared with, or of the first bad one.
  function runLine(project, mark, what, now) {
    const url = mark && calc.githubUrl(project.repo, mark.run_url);
    if (!url) return null;
    return h("li", {}, [
      external(url, [`Run of the ${what}, ${calc.day(mark.date)}`, of(project.project)]),
      h("span", { class: "muted" }, ` ${calc.logsText(mark.logs_until, now)}`),
    ]);
  }

  function times(project) {
    const { base, jobs } = project.changes;
    const then = calc.day(base.date);
    const heads = ["Job", `CI time, ${then}`, "CI time now", `Build and run time, ${then}`, "Build and run time now"];
    return table(`Times of the jobs of ${project.project}`, heads, Object.keys(jobs).sort().map((name) => [
      name,
      ...["was_ci_s", "ci_s", "was_build_run_s", "build_run_s"].map((key) => calc.duration(jobs[name][key])),
    ]), "Times of the jobs");
  }

  function changes(project, now) {
    const { base, first_bad: bad } = project.changes;
    const unit = calc.unit(project);
    const cause = calc.causeText(project);
    const marks = calc.markLines(project);
    const judged = calc.judgedText(project, true);
    return h("section", { class: "panel changes" }, [
      h("h3", {}, calc.changesTitle(project)),
      base.good ? null : h("p", {}, `There is no good ${unit} in the data, so this compares with the one before.`),
      items([...calc.testLines(project), ...calc.comparedLines(project)]),
      cause ? h("p", {}, h("strong", {}, cause)) : null,
      items([
        commitLine(project),
        runLine(project, base, base.good ? `last good ${unit}` : `${unit} before`, now),
        runLine(project, bad, `first ${unit} that was not good`, now),
      ]),
      marks.length ? h("h3", {}, `Unusual in this ${unit}`) : null,
      marks.length ? items(marks) : null,
      judged ? h("p", {}, judged) : null,
      times(project),
    ]);
  }

  function rules() {
    return h("details", { class: "rules" }, [
      h("summary", {}, "What is unusual, and what “passed” says"),
      h("p", {}, "A time or size is unusual if it is outside the usual range of the 30 nights before, and differs from "
        + "their middle value by at least 10 % (times) or 1 % (flash, RAM). A time must also differ by 1 minute (waiting), "
        + "3 minutes (CI), 5 seconds (a test) or 30 minutes (start). With fewer than 10 nights, nothing is marked. "
        + "A slow change over many nights is not marked. Look at the curve."),
      h("p", {}, "“Ran”: the test ran. “Built”: it was built, maybe not run. “Only configured”: it was not built."),
    ]);
  }

  // The result of the newest complete night.
  function newest(project, now) {
    const unit = calc.unit(project);
    const problems = calc.problems(project);
    const parts = calc.passedParts(project);
    const url = calc.runUrl(project);
    if (!project.state) return h("p", {}, `There is no complete ${unit} yet.`);
    return h("section", { class: "panel" }, [
      h("h3", {}, `Newest ${unit}, ${calc.day(project.date)}: ${calc.stateWord(project)}`),
      problems.length
        ? h("ul", { class: "problems" }, problems.map(([job, problem]) => problemItem(project, job, problem, now)))
        : null,
      h("p", {}, parts.length ? ["Tests that passed: ", ...parts.flatMap((found, i) => [
        i ? " · " : "", h(found.fewer ? "strong" : "span", {}, found.text),
      ])] : `No test results in this ${unit}.`),
      url ? h("p", {}, external(url, [`This ${unit} on GitHub`, of(project.project)])) : null,
    ]);
  }

  function view(project, now) {
    return [
      h(pulls.Details, { key: `prs of ${project.project}`, project }),
      h(nightviews.Details, { key: `nights of ${project.project}`, project }),
      h("h2", {}, `The newest ${calc.unit(project)}`),
      part(() => newest(project, now)),
      project.changes ? part(() => changes(project, now)) : null,
      rules(),
    ];
  }

  // The parts of the view, and then the one that the address asks for.
  const Details = {
    props: ["project", "now"],
    setup(props) {
      const ready = () => pulls.ready(props.project) && nightviews.ready(props.project);
      const reveal = () => { if (ready()) ui.reveal(); };
      onMounted(reveal);
      watch(() => [ui.route.value, ready()], reveal, { flush: "post" });
      return () => view(props.project, props.now);
    },
  };

  root.details = { Details };
})(globalThis);
