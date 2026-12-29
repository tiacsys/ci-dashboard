// SPDX-FileCopyrightText: 2026 TiaC Systems
// SPDX-License-Identifier: Apache-2.0
// The details of a project.
"use strict";

(function (root) {
  const { h, onMounted, watch } = Vue;
  const { of, alert, external, link, table, part } = ui;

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
      h("p", {}, "The duration of a night includes the time until a person repeated a run."),
      h("p", {}, "“Ran”: the test ran. “Built”: it was built, maybe not run. “Only configured”: it was not built."),
    ]);
  }

  const SHOWN = 50; // failed tests of a job

  // The failed tests of a job that did not pass, from the file of its run.
  function failedJob(project, night, name, job, newest, now) {
    // Older data has no attempt. For the newest night, latest.json has the address.
    const known = night.night === newest?.night ? newest.jobs?.[name]?.run_file : null;
    const address = job.attempt ? `runs/${job.run}-${job.attempt}.json` : known;
    if (!address) return null;
    const { data, error } = ui.file(calc.file(project.project, address));
    if (error) return alert(`The run of ${name} does not load. ${error}`, { role: "alert" });
    if (!data) return h("p", { role: "status" }, `Loading the run of ${name}…`);
    const tests = nights.failedTests(data, name);
    const url = calc.runUrl({ repo: project.repo, night: job.run });
    const logs = calc.logsText(data.logs_until, now);
    return h("div", { class: "failures" }, [
      h("p", {}, [
        h("strong", {}, `${name}: ${calc.state(job.state).word.toLowerCase()}`),
        tests.length ? `, ${calc.several(tests.length, "failed test")}. ` : ". ",
        url ? external(url, [`Run of ${name}`, of(project.project)]) : null, logs ? ` ${logs}` : null,
      ]),
      tests.length ? items(tests.slice(0, SHOWN).map((test) => (
        `${test.name}${test.platform ? ` (${test.platform})` : ""}: ${test.state}${test.reason ? `, ${test.reason}` : ""}`))) : null,
      tests.length > SHOWN ? h("p", {}, `${tests.length - SHOWN} more are in the run.`) : null,
    ]);
  }

  // What else to know about a night: jobs that did not pass, unusual values, and the changes.
  function nightParts(project, night, newest, now) {
    const unit = calc.unit(project);
    const bad = Object.entries(night.jobs).filter(([, job]) => job.run && !["passed", "running"].includes(job.state));
    const marks = nights.marks(night);
    const isNewest = night.night === project.night;
    return [
      (isNewest ? calc.problems(project) : bad).length ? part(() => h("section", { class: "panel" }, [
        h("h3", {}, "Jobs that did not pass"),
        isNewest ? h("ul", { class: "problems" }, calc.problems(project).map(([job, problem]) => problemItem(project, job, problem, now))) : null,
        ...bad.filter(([, job]) => !isNewest || job.failed > 0).map(([name, job]) => failedJob(project, night, name, job, newest, now)),
      ])) : null,
      marks.length ? part(() => h("section", { class: "panel" }, [
        h("h3", {}, `Unusual in this ${unit}`), items(calc.markLines({ count: marks.length, list: marks })),
      ])) : null,
      isNewest && project.changes ? part(() => changes({ ...project, changes: newest?.changes || project.changes }, now)) : null,
      isNewest || !project.night ? null : h("p", { class: "muted" }, [
        `What changed since the last good ${unit} is known for the `,
        link({ ...ui.route.value, night: null, at: "night" }, {}, `newest ${unit}`), ".",
      ]),
      rules(),
    ];
  }

  function view(project, now) {
    const { data: newest, error } = ui.file(calc.file(project.project, "latest.json"));
    return [
      h(pulls.Details, { key: `prs of ${project.project}`, project }),
      h(nightviews.Details, {
        key: `nights of ${project.project}`, project, more: (night) => nightParts(project, night, newest, now),
      }),
      h(nightviews.Sums, { key: `sums of ${project.project}`, project }),
      h(search.Tests, { key: `tests of ${project.project}`, project, newest, error }),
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
