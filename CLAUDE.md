# CLAUDE.md

Detailed reference for this repository: architecture, contracts, settings, scripts, data layout. `README.md` has only what the project is and how to set it up locally and on a server.

## Conventions

- Never hardcode a home folder in code or scripts: take paths from `HOME` (`os.path.expanduser`, `$HOME` in `bin/`) or from the `CI_*` settings. The only fixed paths are in `deploy/systemd/*.service` (systemd does not expand `$HOME`, and `%h` is `/root` in system units); they name the account to edit on install.
- The file that `CI_ENV` names (the examples call it `~/bb-master.env`) is the one settings file for the CI as a whole. Read the format rules under "Settings files" before editing it. Nothing specific to one repository goes into code or into that file: it belongs in a repo profile (see "Repo profiles").
- A new kind of test suite is a new adapter (see "Adapters"). Nothing outside `hub/adapters/` names a particular suite type.
- Write words in full in everything people read (pages, buttons, dialogs, messages, help texts): "repository", not "repo"; "identifier", not "id"; "differences", not "diff"; "minutes", not "min"; "website", not "UI"; no initials as a logo (the logo is an icon). Code identifiers, addresses and command lines may stay short (`repo_dir`, `/r/<key>/`, `--repo`). `ciweb/repos/tests/test_branches.py: WritingRulesTest` checks the pages for this. The word "regression" belongs only to the Module tests type, where it names the Indian Kanoon regression framework.
- Style sheet: no pixel values anywhere (`rem`, `em`, `%`, `vw`, `clamp()`), also in media queries, so the site follows the reader's text size and fits a phone, a tablet, a laptop and a large screen. A test checks it. Colours and sizes are variables at the top of `app.css`.
- Scripts in `bin/` load the settings file that `CI_ENV` names (there is no default file name: without `CI_ENV` they stop and say so) and use `CI_UI_VENV` (a required setting, usually `$HOME/.buildbotci`) for the Python environment.
- **Nothing has a default.** A setting is never taken from another setting, from a built-in value or from a default file name: every setting in the tables below is in the settings file, and a missing one stops the program with an error that names it. A setting that switches a feature off (`CI_UI_ALLOWED_HOSTS`, `CI_SMTP_HOST`, `CI_SMTP_USER`, `CI_SMTP_PASSWORD`, `CI_SMTP_FROM`, `CI_UI_DB_SCHEMA`) still has its line in the file, with an empty value. In code, a setting is read with `setting()` (`master.cfg`), `required()` (`ciweb/settings.py`) or `ci_value` (`bin/_settings.sh`), never with a default argument. The only values kept in code are those of a repo profile, which belong to each repository (see "Repo profiles").
- The tests of this repository must pass before a change is done (commands in "Tests").

## Overview

The CI runs the test suites of several repositories on a schedule and on demand. A small website lets developers pick a repository, then a branch, pick tests, start runs, watch them, read logs and results, and, for suites that compare output with an expected file, see why a test failed. Administrators add and change repositories in the same website: nothing about a particular repository is in the code or in the settings file.

This is a separate repository. The tested repositories (`indianlaw`, `egazette`, `legal-chatbot`, ...) contain no CI code and never refer to this one. For each *repo profile* the CI reads a git clone you name (its remote is called `origin`): there is no webhook and nothing is cloned; the CI runs `git fetch origin` in that clone.

```
~/
  buildbotci/     this repository (the CI)
  indianlaw/      clone of a tested repository (one per repo profile; any folder)
  egazette/
```

```
                            repo profiles (website, database)
                                       |  writes profiles.json
every night ─────────────┐             v                          ┌─► worker indianlaw-w1: module A ─┐
                         ├─► Buildbot master ───────────────────┼─► worker indianlaw-w2: module B ─┼─► $CI_RESULTS_DIR/indianlaw
developer, website ──────┘   (builders per repo)                  └─► worker indianlaw-w3: module C ─┘          ▲
Website (ciweb, Django) ───────────────── reads run directories ─────────────────────────────────────────────────┘
```

Each module of a run goes to its own worker of that repository. A run with 5 modules and 3 workers runs 3 modules at a time and queues the other 2 for whichever worker frees up first. A worker never runs two modules at once, and a worker serves one repository only.

| Part | Where |
|---|---|
| Repo profile (the description of a repository; shared by master, runner and website) | `hub/repos.py` |
| Test suite types ("adapters") | `hub/adapters/` (`base.py`, `comparison.py`, `pytest_suite.py`, `command.py`, `filematch.py` (the rules for comparing files by base name), `process.py`) |
| Runner commands (`sync`, `checkout`, `release`, `plan`, `shard`, `finalize`, `catalog`, `run`, `select`, `sweep`, `prune`, `install`, `prepare`, `repos`) | `runner.py` → `hub/cli.py` → `hub/commands/` |
| Running and recording one test | `hub/execution.py` |
| Which tests a run covers | `hub/planning.py`, `hub/selection.py`, `hub/impact_map.json` |
| Git clone, checkouts, sweeping | `hub/gitrepo.py` |
| Run directory format | `hub/store.py` |
| Differences between expected and actual output | `hub/diffing.py`, `hub/diffparse.py` |
| Buildbot master configuration | `hub/buildbot/master.cfg` (thin), `hub/buildbot/repo_config.py` (one repository's builders), `hub/buildbot/watcher.py`, `hub/buildbot/cleanup.py` |
| Website (Django project) | `ciweb/`: `ciweb/repos/` (repo profiles: model, form, settings pages, clean-up, worker control), `ciweb/runs/` (results pages), `ciweb/accounts/` (people, sign-in, administration), `manage.py` |
| Scripts | `bin/` (see "Scripts") |
| Server templates | `deploy/` (settings example, systemd units, nginx) |
| Tests for all of the above | `hub/tests/`, `ciweb/*/tests/` |

## Repo profiles

A repo profile (`hub/repos.py: RepoConfig`, stored by `ciweb/repos/models.py: RepoProfile` and its `Branch` rows) holds everything specific to one repository:

| Setting | Meaning |
|---|---|
| `key`, `name`, `description`, `enabled` | the key is the short name used in addresses, folders and Buildbot names (`indianlaw`); it cannot change. A disabled profile keeps its results and stays readable (its card on the start page, its entry in the sidebar marked **blocked**, its repository page and run pages), but it is not tested and nobody can start a run: no **Run tests** button or link, no re-run of failing tests, and the pages to pick tests and to refresh the test list send the person back to the repository page with a message (`views.blocked_text`). An administrator is told "is disabled. Enable it under Manage repositories to run tests."; everybody else is told "is blocked. Please contact the administrator.". Stopping a run that is already going stays possible |
| `repo_dir`, `checkout_name` | the git clone (remote `origin`), and the folder name of a test checkout (default: the name of the clone folder). `indianlaw` code imports itself by name, so its checkout must be called `indianlaw` |
| `python`, `env` | the interpreter of the repository's own environment (written as `$HOME/.indianlaw/bin/python`, `~/...` or an absolute path; `$HOME` and `~` are expanded when the profile loads, because Buildbot and `subprocess` start it without a shell; a bare name such as `python3` is looked up on `PATH`), and extra environment variables the tests run with. The runner itself is started with this Python |
| `requirements_files` | optional dependencies files (**Dependencies files** on the form, step 1: one path on each line, commas also work; a stored list in `profiles.json`). When set, `pip install -r` runs on them with the profile's Python before the tests, see "Installing dependencies" below. Each is the path of a file **inside the repository** (`requirements.txt`, `deploy/requirements.txt`), read in the checkout being tested; a full path, `~`, `$HOME` or `..` is refused (`hub/repos.py: requirements_problem`). Empty: nothing is installed |
| `adapter`, `options` | the test suite type and its settings (see "Adapters") |
| branches | the branches people can pick. Each has a flag **Every night** (`scheduled`) and optionally its own hour and minute (empty: the repository's default hour and minute, each part on its own). **Every branch gets two schedulers**: `<key>-nightly-<branch>` (all tests, only when there are new commits, at the branch's own time) and `force-<key>-<branch>` (on request: all tests or a selection). A branch name is written into scheduler names with every character other than letters, digits, `-` and `_` as `_` (`release/1.0` is `release_1_0`; two branches that give the same name are refused) |
| `schedule`, `cron_hour`, `cron_minute` | the page calls them **Run nightly tests for this repository**, **Default hour** and **Default minute**. `schedule` is the main switch: off, no branch is tested by itself. On, a branch is tested by itself only when it also has **Every night** on (`hub/repos.py: scheduled_branches`), at its own time or else the default. A branch with Every night off is tested only when somebody runs it; it never falls back to the default time. With no new commit the check does nothing |
| `workers` (count or names) | the Buildbot workers of this repository, `<key>-w1`, `<key>-w2`, ... by default; a worker serves one repository only |
| `max_runs`, `max_shards`, `max_parallel`, `step_timeout`, `step_max_time` | limits |

**How a change reaches Buildbot.** Saving a profile in the website writes `profiles.json` (always `$CI_RESULTS_DIR/profiles.json`, mode 600, atomic, unchanged content is not rewritten) and the master follows it by itself:

1. `hub/buildbot/master.cfg` reads the snapshot and, for every enabled profile, `repo_config.build_repo` makes its workers; its nightly (one per automatic branch, at its own time), force (one per branch), catalog and shard schedulers; and its three builders `<key>-run`, `<key>-shard`, `<key>-catalog`. The names come from the `RepoConfig` properties, so the website, the runner and the master always agree. With no profile, a stand-in builder keeps the master running.
2. `watcher.ProfilesWatcher` (a Buildbot service) compares the file with what it loaded every 10 seconds and does the same reconfiguration as `bin/master reconfig` (running builds are kept), then cleans up what Buildbot still holds for anything that was removed (below). It reports in `profiles.applied.json` which version it loaded or why it could not; the repository pages show that as "Buildbot is using these settings", "loads the change within seconds" or "could not load".
3. The runner (on the workers) and the website read the same file. It lives in the results folder because every worker and the website must see that folder anyway.

Everything the master needs from `hub/` is reloaded on each reconfiguration, so changes to `hub/repos.py`, the adapters (their option declarations) and `repo_config.py` apply with `bin/master reconfig`. A profile that cannot be loaded (for example a worker used by two repositories) is rejected as a whole: the master keeps the old configuration and the page shows the error.

### Deleting, disabling and changing a repository: the clean-up

Taking something out of the profiles only removes it from the *configuration*. Buildbot would keep its rows (inactive builders, schedulers and workers) and its waiting build requests for ever, and the worker processes would keep trying to log in. Two parts clean up.

**In the master (`hub/buildbot/cleanup.py: reconcile`)**: it runs after every reconfiguration the watcher does, and once when the master starts, so it also covers a change made while the master was stopped. It makes Buildbot's database match the loaded configuration:

- waiting build requests of builders that are no longer configured are cancelled and their buildsets completed;
- running builds of such builders are stopped;
- schedulers that are no longer configured are deleted (a dropped branch, a lower `max_shards`, a deleted repository);
- workers that are no longer configured, not connected and without builds are deleted;
- builders that are no longer configured and have no builds are deleted. A builder with builds keeps them, so old runs stay readable in Buildbot, unless the website asked for its history to be erased (it writes the builder names to `cleanup.json` next to `profiles.json`; the master erases them once they are unconfigured and removes them from the file). Deleting a builder takes its builds, steps, logs and requests with it (`delete_cascade`, which follows `ON DELETE CASCADE` links only).

**In the website (`ciweb/repos/decommission.py`)**: **Manage repositories → the repository → Delete…** opens a page that shows what will happen and offers three options: stop and delete the worker folders on this machine (default on), delete the results of the repository (off: results are kept), erase Buildbot's history of the repository (off). It then, in this order:

1. cancels the waiting requests and stops the running builds of the repository's builders, and waits up to 30 seconds for their last steps (`finalize`, `release checkout`) to run;
2. closes the run records that are still open as `aborted`;
3. deletes the profile (the master then drops the rest);
4. stops each worker with `buildbot-worker stop` and deletes its folder and checkouts (only folders named like the repository's workers, directly inside `CI_WORKERS_DIR`);
5. deletes `<results>/<key>` if asked.

If Buildbot cannot be reached the delete still happens and says so. Workers under systemd need `systemctl disable --now buildbot-worker@<name>` (the page prints it); workers on other machines must be stopped there. **Disable** stops the repository's queued and running runs as well (after a confirmation) and keeps everything else; **Enable** brings it back. The same from a shell: `python manage.py ci_repos remove KEY` shows what would happen, `--yes` does it (`--keep-workers`, `--erase-results`, `--erase-history`). To remove only some workers and keep the repository, see "Deleting some workers".

## How the CI reads a repository

The CI only watches the branches of the repo profile, and only through `origin`:

- Every run starts with `git fetch origin` in the profile's clone, and takes the latest commit of `origin/<branch>`.
- It **never** switches branches, resets files, or writes into your working copy. Each run, and each worker, gets its own throwaway checkout made with `git worktree` from that clone. They share its objects, so nothing is cloned again.
- A run's checkout is removed when the run ends, and so is a module build's checkout. The last steps of each build, `release checkout` (and, for a run, `clean up`, which removes its `run-N` folder), always run: after a pass, a failure, an abort, a stop from the website, and a stop in the very first step (they have no condition, because a build stopped before `git fetch origin` has not yet said what it will do). Where no step can run, the leftovers are removed by other means, in this order of speed: **when the master stops** (`bin/master stop` and `restart` run `bin/clean-worktrees --all` once it has stopped; `buildbot-master.service` does the same in `ExecStopPost`, which also fires after a crash; a reload keeps the checkouts of the builds that go on), **once a day at 18:00, and 5 minutes after the machine boots** (`ci-clean-worktrees.timer`; a missed night runs when the machine is next up: it asks Buildbot first, so it also catches a worker killed with SIGKILL or a lost machine, but never a build that is running), and **at the start of the next run**. Checkouts that a crash or a kill left behind are removed too: every run starts with the step `remove old checkouts` (`runner.py sweep`), which reads the worker folders (`CI_WORKERS_DIR`) first, then asks Buildbot which builds are running, and removes every checkout that is not theirs, whether git still lists it or not (in that order, so a build that starts in between, which every overlapping run does, never loses a checkout it made after the question was asked). If Buildbot is not running to do this, use `bin/clean-worktrees` (`--dry-run` only lists; `--all` when Buildbot is stopped: it **refuses while Buildbot answers and reports builds running**, so a mistaken `--all` cannot take a running build's checkout; `--force` overrides). The sweep only ever reads from Buildbot (workers, builders, unfinished builds): it never reads or changes the queue of waiting requests, which only `bin/clear-queue --yes` (master stopped) and deleting or disabling a repository touch. `bin/clear-queue --yes` runs the same cleanup at its end. Checkouts of the repository that are not under a worker's `<key>-run` or `<key>-shard` folder, for example your own, are never touched.
- Git commands on a clone are serialised with a lock file (`.git/ci.lock`), so concurrent runs cannot collide.
- On a machine with several workers, each machine needs this repository and the clones at the same paths as on the master.

It is safe to point a profile at the clone you develop in. Do not delete worker checkouts by hand: use `git worktree prune` in that clone if you ever do.

## Adapters: test suite types

An adapter (`hub/adapters/base.py: Adapter`) is the only code that knows how one kind of suite lists and judges its tests. Everything else (git, Buildbot, sharding, run directories, pages) is the same for all. An adapter provides:

| Member | Meaning |
|---|---|
| `kind`, `label`, `summary`, `fields` | identity and its settings; the repository form is built from `fields` (`Field(name, label, kind, default, help, required, choices)`; kinds `text path lines bool int choice`), so a new type needs no form code |
| `catalog()` | `{'modules': {...}, 'tests': [{'id', 'module', 'name', 'doc', 'output', 'has_expected'}]}`; an identifier is `<module>.<name>` and a valid folder name. Modules are the unit of parallel work |
| `open()` | what is loaded once per process (a `Session`; its `error` makes every test report it) |
| `run_test(session, entry, scratch)` | runs one test, returns an `Outcome(status, reason, actual, expected, diff, stats, hunks, extra)`. Printing goes to the test's log; an exception is the status `error` |
| `reproduce(entry)`, `baseline_note(entry)` | how to run it by hand; how to create the missing baseline (shown on the test page) |
| `activate()`, `prepare_checkout()`, `has_prepare(options)` | making a checkout importable; an optional build step after the checkout |
| `impact_map_path()`, `diff_rules()` | optional: map from changed files to tests; record rules that make differences readable |

`hub/execution.py: execute_test` wraps every test the same way: log capture into `log.txt`, `result.json`, and keeping `actual`, `expected` and `diff.txt` for a test that did not pass.

The three types:

- **Module tests** (key `comparison`; for suites whose tests are listed by modules in the repository's own code, such as the Indian Kanoon regression framework): the contract below. An expected file that is not found under its exact name is looked for by base name (`header.out` finds `header.txt`), only when exactly one file in `expected/` has that base name (`OutputComparisonAdapter.expected_file`). Settings: environment profile (`-P`; optional, empty means `local`), optional machine settings file (merged into `.env.<profile>` by the step `prepare`; only listed settings change and the log names them, never their values; needed because the code loads `.env.<profile>` with override), and optionally the settings to save in it (`profile_contents`, one `NAME=value` per line, stored in the profile like the environment variables). With the text filled in, `prepare` on each worker saves it into the file first (`hub/dotenv_merge.py: save`): a new file and its folders are created (mode 600), and in an existing file a setting with the same name is changed and the others are added, with no other line touched; the file is replaced in one step, so workers doing it together never leave half a file, and a file that already has the settings is not rewritten. The file can also be made by hand before the repository is saved (for `indianlaw`: `~/.buildbotci/private/indianlaw.env` with one line `DATADIR=$HOME/indianlaw_data`, written out in full by the shell, mode 600; the folder it names must exist on every worker's machine). Saving the repository in the website never writes the file. For an existing file it works out which settings would go in (`Adapter.file_plan`, `ciweb/repos/fileplan.py`), shows only their names in the box `#machine-change`, and saves only when the box (`confirm_machine_file`, a token of the path, the names and the text) is ticked; for a new file it says it will be created. The settings need the path (a text without a path is refused), and a path that is not a file or cannot be read stops the save, log level. Tests run inside the runner process, in the repository's Python.
- **pytest (Python tests)** (key `pytest`): `pytest --collect-only` lists tests; a module is a test file; each test runs as its own `pytest <nodeid>` process with a time limit, and the result is pytest's exit code and the first failure message of its JUnit report. Settings: paths, extra options, folder, time limit.
- **Command checks** (key `command`): each check is a line `name | command` (a name like `smoke.imports` puts it in the module `smoke`). It passes on the expected exit code; in *golden* mode its output must also equal `<golden folder>/<name>.txt`, and a difference is shown like an output comparison (a missing file is `no_expected`). Commands run in the checkout with the repository's Python first on `PATH`. A third way, the **files** mode, makes each case of a list its own test: see "Testing a list of files" below.

**Names.** A test suite type has a *key* (stored in the database and in `profiles.json`), a *label* (what people read) and an adapter class named after the key: key `comparison`, label **Module tests** (it was called Output comparison; the key and the class `OutputComparisonAdapter` keep their names), key `pytest`, label **pytest (Python tests)**, `PytestAdapter`; key `command`, label **Command checks**, `CommandAdapter`. Name a type after what it does, never after a repository. A renamed type keeps its old key working through `ADAPTER_ALIASES` in `hub/repos.py` (the type `comparison` was once called `indianlaw`; the database was migrated, and old `profiles.json` files and run records are still read).

### Testing a list of files (Command checks, the *files* mode)

In one sentence: **for each file in a list, run your command, then compare what it saved with the saved correct result that has the same name.** Choose it under **How a check passes** → "A list of files, compared with saved results". Each file is its own test with its own page showing what differs, instead of one check for the whole list. Nothing in it names a repository: `hub/adapters/filematch.py` holds the rules and `hub/adapters/command.py` (`catalog_of_cases`, `run_case`) uses them.

The form shows only the settings of the chosen way (`Field.when`, read by `static/repos/when.js`, tested under node): by default five, with the list-of-files settings appearing only for that choice. A setting that is hidden is still sent, so switching back and forth loses nothing; without script all are shown.

| Setting | Meaning |
|---|---|
| **List of files** | one line each, paths inside the repository. A line ending in `.csv` is a CSV file (the first row is a heading, the first column names the files, for example `act1.pdf`; blank rows and rows starting with `#` are skipped, and a name used by several rows is one file). Any other line is a pattern such as `test/inputs/*.pdf`. Each line is run separately, so two lines run at the same time on different workers (internally a line is a module and a file is the test `<module>.<name>`; the module has no dot in it) |
| **Command to run for each file** | `{file}` is the name in the list (`act1.pdf`), `{name}` the name without its type (`act1`), `{list}` the CSV it came from (`test_cases.csv`). Each value is quoted for the shell, so a name in a file of the repository cannot add a command. It must use `{file}` or `{name}` |
| **Folder where the command saves its result** | a result of the same name that is already there is removed before each run, so what is found afterwards was written by this run |
| **Folder of saved results** | the correct results (default `expected`; for example `test/expected_html`) |
| **Compare** | `text` (default): the text is the same, ignoring blank space at the start and the end (a file that is not text is compared byte for byte); `bytes`: every byte exactly |

**Which files belong to a file of the list.** A saved result belongs to `act1.pdf` when its name without the last type is `act1`, or starts with `act1` followed by a character that is not a letter or a digit: `act1.html`, `act1.bluebell` and `act1_scanned.html` are act1's, `act10.html` is not (`filematch.claims`). The same rule finds the saved results and the files the command saved. The file passes when every saved result has a saved file of the same name that matches, and every saved file has a saved result:

- a saved result that was not written, or a file that differs, is `failed`; the reason names the files, and one page shows all the differences (several files are put one after the other under `=== name ===` lines; files that match are left out);
- a file with no saved result, or a written file with no saved result, is `no_expected` (a missing baseline);
- a command that wrote nothing is `failed`, with its exit code and the results that were expected; a command that exits badly when it finds a difference still shows the difference ("also exited with code 1"); matching files with a bad exit code are `failed`;
- **the saved results are read before the command runs.** Some tools write a missing baseline themselves and pass; reading afterwards would let such a file pass in the CI without a committed baseline.

Not covered by the rule: a written name that does not start with the file's name (for example `borderless_table2pg:3_pg:186.bluebell`, where a page range is glued to the name) is not found for it. Put a separator before such a suffix.

### Adding a new type of test suite

1. Subclass `Adapter` in `hub/adapters/<name>.py` (standard library only at import time: the master imports it too; import heavy things inside methods).
2. Add it to `ADAPTERS` in `hub/adapters/__init__.py`, and its module to the reload list in `master.cfg`.
3. Add its tests in `hub/tests/test_adapters.py`. The form, the pages and Buildbot need no change.

If an existing type almost fits, prefer adding a setting to its `fields`.

### The contract of Module tests with its repository

The adapter imports `regressions/regression.py` from a checkout of `indianlaw`. It needs these names, and nothing else, from it:

| Name | Meaning |
|---|---|
| `MODULES` | dict of module name to `(class, factory)`; `factory(storage, datasrcs)` builds the object |
| `get_class_tests(cls)` | names of the test methods of a class |
| `output_filename(test)` | name of the expected file of a test |
| `compare_files(expected, actual, labels)` | `(status, unified diff)`; the status decides pass or fail. For a failed test the runner replaces the diff text with `git diff --no-index --histogram` of the same two files (the worker needs `git`; if git cannot run, the diff from `compare_files` is kept) |
| `load_regress_objs(storage, datasrcs, modules)` | objects for the given module names |
| `PASSED`, `FAILED`, `ERROR`, `NO_EXPECTED` | status strings |

It also imports `indianlaw.setup.data_srcs.DataSrcFactory`, `indianlaw.utils.commonfuncs.setup_logging` and `indianlaw.storage_manager.StorageManager`, and reads `regressions/expected/`. A branch without `MODULES` in its `regression.py` cannot be tested. The checkout folder must be named `indianlaw` (the profile's checkout name), because the code imports `indianlaw.*`. `hub/tests/test_contract.py` checks all of this against a real checkout (`CI_REPO_DIR`, default `../indianlaw`); run it after every change to `regression.py`. It is skipped when there is no checkout.

## Runs

### On a schedule

1. At each scheduled time of a repo profile (for example every night at 21:00 in the master's `TZ`), the master starts one `<key>-run` build per branch that is marked "test automatically".
2. The first step runs `git fetch origin` and compares `origin/<branch>` with the last commit that was scheduled for that branch (`<key>/state/last_tested.json`). If it is the same commit, the build ends there with "No new commits. Nothing to run." Otherwise the commit is recorded and the run goes on. The first scheduled check after a fresh install always runs, since nothing was recorded yet.
3. A scheduled run tests **all modules** of that commit and is recorded as requested by `Auto`.
4. The build makes a private checkout of that commit and runs `runner.py plan`, which groups the tests by module. Each module becomes one shard.
5. The build triggers one `<key>-shard` build per module. Buildbot assigns each to a free worker of that repository, which updates its own checkout to the same commit, runs the suite type's `prepare` step if it has one, and runs `runner.py shard` for that module only. Each test runs in isolation, and failures never stop the shard. Each shard writes its own progress file, so the website shows live progress per worker.
6. When every shard has ended, the `finalize` step (it always runs) merges the shards into the final run result. A shard that never reported, because its worker was lost or cancelled, marks its tests `aborted` and the run `aborted`.
7. `finalize` exits 1 if any test is not `passed`, so the Buildbot build goes red. The private checkout of the run is removed.

### On demand

A developer signs in to the website, opens a repository, clicks one of its branches (the branch cards show the latest result of each; the run list below follows the branch you clicked), then **Run tests**, picks the modules or tests, and clicks **Queue run**. The same steps follow, except: `git fetch origin` is always followed by a run (it never skips), only the selected tests run, and the run is recorded under the developer's name. The reason shown in Buildbot starts with that name.

The test list in the picker belongs to the branch you chose, and is read from `origin/<branch>` by Buildbot (`catalog`). Every run refreshes the list of its branch. The **Refresh test list** button refreshes it without running anything.

### Installing dependencies

With **Dependencies files** in the profile, every run installs its dependencies before any test runs (`hub/commands/install.py`, runner command `install`: one `<python> -m pip install -r <file> -r <file> ...` for all the files, so pip works out one set of versions that suits them all; run in the checkout, with the profile's environment variables). It is a step `install dependencies` in two places, so that each worker has what it needs: in the `<key>-run` build after `checkout` and before `plan` (only when the run goes on, like `checkout`), and in each `<key>-shard` build after `checkout` and before `prepare` and the module's tests. Both steps are absent when the setting is empty (`repo_config.install_step`).

- **A failed install does not stop the run**: the step turns orange (a warning) and the tests go on, because the environment may already have what they need; if it does not, the tests fail with their own reason. The log of the step has pip's whole output. A file that does not exist is named ("dependencies file not found: <path>") and makes the step a warning too, but the files that do exist are still installed.
- Workers of one machine that start together install one after the other: pip runs under a lock file (`ci-install-<hash of the Python>.lock` in the temporary folder), because two pip processes in one environment can corrupt it. With nothing new to install, pip only says "Requirement already satisfied".
- The file is always inside the repository, so it is the one of the commit being tested and a branch that changes its dependencies tests with them. Workers on other machines install into their own copy of the Python environment.
- Tests: `hub/tests/test_install.py`, `hub/tests/test_master_config.py` (the steps and their order), `ciweb/repos/tests/test_settings.py` (saving).

### Choosing tests

- **Scheduled runs**: every module.
- **Manual runs**: in the website, tick modules or single tests, or pick everything. Module names (`header`), test identifiers (`header.bombay_hdr`), globs (`*.aft_*`) and `all` are all accepted, which is also what the Buildbot "Run <repo> tests" form takes in its Tests box. An empty selection means all.

The impact map (`hub/selection.py`, `hub/impact_map.json`) is an `indianlaw` feature that Buildbot and the website do not use. It serves the command line only: `python runner.py --repo indianlaw select --base <rev>` previews which tests changed files would map to, and `runner.py run` with no arguments uses it. Suite types without a map run in full.

### Stopping a run

**Who may stop a run.** The person who started it, and administrators (accounts marked staff or superuser). Nobody else: the button is not shown to them, and the address refuses them. When an administrator stops somebody else's run, or an automatic (`Auto`) one, the button leads to a page that names whose run it is, how far it got, and asks for confirmation (`runs/stop_confirm.html`); the stop only happens after "Yes, stop ...", and the server insists on that confirmation too. The website does this check itself (`ciweb/runs/views.py: stop_rights`), because Buildbot sees only the website's one shared account (`CI_BUILDBOT_USER`, role `forcers`).

**What happens.** The website asks Buildbot, with that account, to cancel the run's queued requests and stop its running builds: the run's own build (`<key>-run`) and every module build (`<key>-shard`). Cancelling a queued request is sent to Buildbot as `cancel`, which Buildbot's stock stop rule does not cover (it would demand the `admins` role), so `master.cfg` has `StopOrCancelMatcher` for it. Each worker then sends SIGTERM to its runner, which gives the test a moment, marks the unfinished tests `aborted`, and the `finalize` step writes the final result. The run ends as `aborted` with the message "Stopped by <user>", usually within seconds. A run that was still waiting in the queue is closed by the page itself. Tests that already finished keep their result. The request is kept in `stop.json` in the run directory.

### Runs overlap

Runs do not wait for each other. Each run has its own checkout and run directory, and a worker handles one module at a time. The repo profile's "runs at once" (default 8) caps how many runs of that repository are in progress at once, and an extra run waits. Repositories do not share workers, so a long run of one repository never delays another.

What is **not** isolated: the databases. Two runs at the same time can run the same module against the same databases. If a module writes shared data (for example, in `indianlaw`, `header` and `layout` can write TIDDB), two overlapping runs can disturb each other's results. Check that before relying on overlapping runs.

### Test statuses

| Status | Meaning |
|---|---|
| `passed` | The suite type says so: for Module tests, output identical to `regressions/expected/<name>` (or a non-output test returned truthy); for `pytest`, pytest passed it; for `command`, the exit code (and, in golden mode, the output) is as expected |
| `failed` | Output differs, the exit code or the pytest result is wrong, or a non-output test returned falsy |
| `no_expected` | The test ran but its expected file (`expected/<name>`, or the golden file) does not exist. This is a failure |
| `error` | The test, or its module's setup, raised. Traceback, partial output and log are kept |
| `aborted` | Buildbot cancelled or timed out the run (the runner gets SIGTERM first) |

## Scripts

All scripts are in `bin/`, load the settings file themselves and build every path from `$HOME`. Those that act on runs, checkouts or workers take a repository key (`KEY`) or `--repo KEY`; without one they cover every repository.

| Script | Does |
|---|---|
| `bin/master update` | **The way to apply `master.cfg`.** Copies `hub/buildbot/master.cfg` into the master folder, checks it, then starts the master, or reloads it when it already runs (running builds are kept). Stops before touching anything if the check fails |
| `bin/master check\|start\|stop\|restart\|reconfig\|status` | `check` only runs `buildbot checkconfig` on what is installed; `reconfig` reloads without copying (for changes to `hub/repos.py`, `hub/adapters/`, `hub/buildbot/repo_config.py`); `status` exits 3 when the master is stopped. `stop` and `restart` also remove every build checkout once the master has stopped (no build can go on without it) |
| `bin/create-workers [KEY]` | Makes the worker folders that do not exist yet (the website does this by itself when a repository is saved; use it for another machine, or after a problem) |
| `bin/workers start\|stop\|restart\|status [KEY] [--worker NAME]` | Controls the workers on this machine |
| `bin/delete-workers [KEY] [--worker NAME] [--orphans]` | Deletes chosen workers; the repository stays |
| `bin/run-ui` | Migrates, collects static files, starts gunicorn (reads the required `CI_UI_BIND`, `CI_UI_WORKERS` and `CI_UI_PID_FILE`) |
| `bin/apply-update` | Installs `requirements.txt`, migrates, collects static files, reloads the website |
| `bin/wait-for-db [SECONDS]` | Waits until the database accepts logins (the given seconds, or else the required `CI_DB_WAIT_SECONDS`); never prints the password |
| `bin/prune-runs --days N` | Lists runs older than N days; `--yes` deletes them |
| `bin/clean-worktrees` | Removes leftover checkouts (`--dry-run`; `--all` for a stopped Buildbot, refused while builds run unless `--force`) |
| `bin/clear-queue` | Shows unfinished work the master would resume after a crash; `--yes` cancels it. Stop the master first |

`bin/master` takes `--systemd` or `--direct`, and so does `bin/workers`: by default they use systemd when the unit (`buildbot-master.service`, `buildbot-worker@.service`) is installed, and the `buildbot` or `buildbot-worker` command on the folder otherwise. A refused `systemctl` prints the `sudo systemctl ...` line to run. The master folder is `$CI_MASTER_DIR` (a required setting; the examples use `$HOME/.buildbotci/master`).

### Starting and stopping workers

`bin/workers status` lists every worker folder on this machine (running or stopped, busy with a build or not). Which workers: `KEY` (all of that repository's), `--worker NAME` (repeat for several; it must belong to `KEY` when both are given), or neither (every worker folder here, also those no repository lists). `--dry-run` only says what would happen. Examples: `bin/workers start`, `bin/workers stop egazette`, `bin/workers restart --worker egazette-w2`.

Under systemd it runs `systemctl <action> buildbot-worker@<name>`; directly it runs `buildbot-worker start|stop|restart <folder>` and finds out whether a worker runs from `twistd.pid`. A direct start inherits the environment of the script. A worker that is already in the wanted state is reported and skipped. **A worker that is running a build is not stopped or restarted** (it would end that module's build and the run would mark its tests `aborted`): Buildbot is asked first, and when it cannot be reached a running worker is left alone; `--force` overrides both. The script exits with an error if any worker could not be handled, including a folder that does not exist (`bin/create-workers` makes it). Starting does not enable the unit at boot (`systemctl enable --now` does). Workers on other machines are handled there.

### Workers are made and started when a repository is saved

When an administrator saves an enabled repository in the website, the website (1) makes the worker folders that do not exist yet on **its own machine** and (2) starts the workers that are not running (`ciweb/repos/workerctl.py: create_and_start`; the same code as `bin/create-workers` and `bin/workers start`). It tells the administrator what it made and started. Saving again, or raising the number of workers, handles only what is missing or not running. A problem (for example `BUILDBOT_WORKER_PASSWORD` not set in the website's settings file, or a refused `systemctl`) is a warning on the page and never undoes the save. A disabled repository gets nothing.

For a repository that already exists, the **Workers** card on its page has a **Create and start workers** button (administrators only; shown while a worker is not created or not connected). The button follows the two switches exactly as saving a repository does (`workerctl.button`, `workerctl.create_and_start`): its words are **Create and start workers** when both are `1`, **Create workers** when only `CI_AUTO_CREATE_WORKERS` is, **Start workers** when only `CI_AUTO_START_WORKERS` is, and with both `0` there is no button: the Workers card (and the alert on the repository page) says "Please create your own workers" and gives the two commands with the real repository key in them, `bin/create-workers <key>`, then `bin/workers start <key>`. With creating only, the page also says the workers are not started. Starting follows the same choice as `bin/workers`: under systemd the website runs `systemctl start buildbot-worker@NAME`, which a non-root account is usually refused, and the page then prints the `sudo systemctl ...` line to run; without systemd it runs `buildbot-worker start <folder>`.

**A worker started by the website or by `bin/workers` gets a clean environment** (`workerctl.clean_environment`: `PATH`, `HOME`, `USER`, `LANG`, `LC_*`, `TZ`, ... and nothing else). The settings file holds the database password and the website secret, and the tests of the repositories run on the workers, so none of it is passed on: the master gives each build step the few settings it needs (`CI_RESULTS_DIR`, `CI_UI_URL`), like the systemd unit, which does not load the settings file either.

Switches: `CI_AUTO_CREATE_WORKERS=0` and `CI_AUTO_START_WORKERS=0` stop the automatic part, and the button with it (it only does what the switches allow). **A production server sets both to `0`** (a local machine sets both to `1`): saving a repository then only writes its profile, and the administrator makes the folders with `bin/create-workers KEY` and starts the workers with `sudo systemctl enable --now buildbot-worker@NAME` (or `bin/workers start KEY`); the README's "Server setup", step 7, has the order. If the workers run on another machine than the website, switch both off too: the folders and processes belong there (`bin/create-workers`, `bin/workers start` on that machine).

### Changing the number of workers of a saved repository

Raising or lowering the workers (the number, or the list of names under "Worker names") creates or deletes folders, so saving does not do it at once. `ciweb/repos/workerplan.py: describe` works out the change first (the old and the new list), and `views.repo_edit` then **does not save** until the administrator confirms it:

- **Raising** (for example 3 to 5): the dialog says "Add 2 workers?", names the new workers and the folder each one gets (or that the folder already exists and is kept), and that up to 5 modules of a run then run at the same time. On a server with systemd it adds that one command is shown after saving, so they also start after a reboot (`sudo systemctl enable --now buildbot-worker@NAME`). Saving creates only the missing folders and starts only those workers (`workerctl.create_and_start`); a disabled repository creates them when it is enabled.
- **Lowering** (for example 5 to 3): the dialog says "Delete 2 workers?", names each worker and its folder, and says that the folders go with the checkouts inside them while **the test results are not touched** (they are in `CI_RESULTS_DIR`, never in a worker folder). After the save, `workerplan.delete_removed` stops those workers and deletes their folders through `decommission.remove_named_workers`, the same rules as `bin/delete-workers`: only folders directly inside `CI_WORKERS_DIR` that hold a `buildbot.tac`; a worker systemd runs is kept and its `sudo systemctl disable --now ...` line is shown; when Buildbot cannot be asked, the save goes on but the folders are kept (`bin/delete-workers --orphans --yes` deletes them later).
- **A removed worker that is running a build stops the whole save**: nothing is saved or deleted, and the page says which worker and to wait or stop the run. This is checked again when the confirmation arrives.
- **The confirmation belongs to one change.** The server compares `confirm_workers` with a token made from the repository key and the old and new lists (`workerplan.token`). An approval of "3 to 5" does not carry over to "5 to 1" after the form was edited again; the dialog then opens again.
- **With and without script.** The server answers an unconfirmed change by showing the form again with the box `#worker-change` (text, list of workers and folders, and the tickable `confirm_workers` box). `static/repos/worker_change.js` opens the shared warning dialog with that same text, and "yes" ticks the box and sends the form. Without script the administrator reads the box, ticks it and saves.
- Creating a repository, and any edit that leaves the list of workers as it is, need no confirmation.
- Tests: `ciweb/repos/tests/test_workerplan.py` (what is worked out), `ciweb/repos/tests/test_settings.py: AutoCreateWorkersTest` (the saving, with real temporary folders), `ciweb/repos/tests/test_worker_change_script.py` (the script, run under node; skipped without node).

### Seeing which workers are connected

Whether a worker is *connected to the master* is Buildbot's knowledge, not the website's, so the pages ask the master (`ciweb/runs/buildbot_client.py: worker_states`, which reads Buildbot's workers and running builds). The repository page (**Manage repositories → the repository**) has a **Workers** card with one row for each worker: **Connected**, **Busy** (running builds), **Not connected** (the folder exists here but the worker is not running or cannot log in: `bin/workers start --worker NAME`), **Not created** (no folder here and not connected: `bin/create-workers KEY`) or **Unknown** (Buildbot could not be asked). A worker on another machine counts as connected without a folder here. The repository list shows a chip for each worker and "2 of 3 connected". `bin/workers status` prints the same for this machine, and for a running worker the master does not see it names the file to read (`<worker folder>/twistd.log`). The card appears once the repository is saved: the add page has no workers to show yet.

### Deleting some workers

`bin/delete-workers` (`manage.py ci_repos remove-workers`) stops each chosen worker with `buildbot-worker stop`, deletes its folder, and makes the clones forget its checkouts (`git worktree prune`). Without `--yes` it only lists what it would do. To delete a whole repository see "Deleting, disabling and changing a repository".

| Command | Deletes |
|---|---|
| `bin/delete-workers --worker egazette-w3 --shrink --yes` | that worker, and takes it out of its repository: the worker count goes down (or its name is dropped from "Worker names"), `profiles.json` is rewritten, and the master drops the worker from Buildbot |
| `bin/delete-workers --worker egazette-w3 --keep-profile --yes` | only the folder (a fresh start); the repository still lists the worker, so `bin/create-workers` makes it again |
| `bin/delete-workers KEY --keep-profile --yes` | every worker folder of that repository, which stays listed (with `--shrink` this is refused: a repository needs at least one worker) |
| `bin/delete-workers --orphans --yes` | folders in `CI_WORKERS_DIR` that no repository lists any more (left after a lowered count or a deleted repository) |

Safety rules:

- A worker that a repository still lists is refused unless `--shrink` or `--keep-profile` says what to do with the listing.
- A worker that is running a build is skipped. Buildbot is asked; `--force` overrides this, also when Buildbot cannot be reached.
- A worker that runs under systemd is always skipped and the command to stop it is printed (`sudo systemctl disable --now buildbot-worker@<name>`), because systemd would start it again.
- Only folders directly inside `CI_WORKERS_DIR` whose `buildbot.tac` names a `workername` count as workers, so the master folder and other folders are never touched.
- `--worker` can be repeated. A worker name must belong to the `KEY` when both are given.

### Worker folders

Each worker lives in `$CI_WORKERS_DIR/<name>` (`~/.buildbotci/indianlaw-w1`, ...), made by `bin/create-workers` (which runs `buildbot-worker create-worker` with the master's address, the name and `BUILDBOT_WORKER_PASSWORD`, for every worker of every repo profile that does not exist yet). The names come from the repo profile: `<key>-w1`, `<key>-w2`, ... for the number of workers set, or the names listed in "Worker names" (to keep workers that already exist). Every worker must have the same `BUILDBOT_WORKER_PASSWORD`, and belongs to one repository. The two files in `info/` are shown on Buildbot's workers page: `info/admin` (the text of `CI_WORKER_ADMIN`, which is required) and `info/host` (`<worker name> runs test modules of <repository name> (<key>)`, for example "indianlaw-w1 runs test modules of Indian Law (indianlaw)"; no folder or machine name). `bin/create-workers` writes both, and also replaces Buildbot's own placeholder texts ("Your Name Here", "Please put a description of this build host here") in workers that were made another way; texts somebody wrote are left alone. The worker sends them when it connects, so restart it after a change. The builder folders `<key>-run/`, `<key>-shard/` and `<key>-catalog/` hold the throwaway checkouts of the repository while a build runs; `runner.py sweep` removes the leftovers and looks only under `CI_WORKERS_DIR`.

## Settings

### Settings files

The file that `CI_ENV` names (the examples call it `~/bb-master.env`) is the one settings file. Format: one `KEY='value'` per line, a comment only on a line of its own, never after a value. systemd (`EnvironmentFile=`) skips lines that start with `export` and keeps a trailing comment as part of the value; the `bin/` scripts load the file with `set -a`, and the website reads it itself. Write paths as `'$HOME/...'` (or `'~/...'`) in single quotes, or as absolute paths; the master, the runner and the website expand them for the account that runs them. Do not set `HOME=` in the file and do not nest variables. Use absolute paths in the systemd units and inside `BUILDBOT_DB_URL`, which expand nothing.

**Order and values.** The file, and `deploy/bb-master.env.example`, have the same six groups in the same order, each with a comment line that says what it is for: **Buildbot master**, **Scripts in bin/**, **Folders and workers**, **Django web UI**, **HTTPS**, **Outgoing email**. Local and production differ in these lines only (the database role, passwords and secrets are your own in both):

| Setting | Local | Production server |
|---|---|---|
| `CI_AUTO_CREATE_WORKERS`, `CI_AUTO_START_WORKERS` | `1`, `1` | `0`, `0` |
| `CI_UI_DEBUG` | `1` | `0` |
| `CI_UI_URL` | `http://127.0.0.1:8020` | `https://<your-ci-domain>` |
| `CI_UI_BEHIND_PROXY`, `CI_UI_SECURE_COOKIES` | `0`, `0` | `1`, `1` |
| `CI_UI_HSTS_SECONDS`, `CI_UI_SSL_REDIRECT` | `0`, `0` | `0`, `0` until HTTPS works, then `31536000`, `1` |
| `CI_SMTP_*` | empty host and sender | the mail server, or empty to send nothing |

Never write a real password or secret into `README.md`, `CLAUDE.md` or `deploy/`: they carry `CHANGE-ME`.

`requirements.lock` has the exact versions the website was tested with: `pip install -r requirements.lock`. `deploy/bb-master.env.example` lists every setting a server needs.

### The CI as a whole (environment of the master)

Everything that belongs to one repository is a repo profile, not a setting.

| Variable | Purpose |
|---|---|
| `BUILDBOT_DB_URL`, `BUILDBOT_WORKER_PASSWORD`, `BUILDBOT_ADMIN_PASSWORD` | required. Every worker of every repository uses the same worker password |
| `CI_ENV` | **required**: the settings file every script and `manage.py` read (there is no default file name; `manage.py test` and the unit tests need none). Set it by hand in each terminal (`export CI_ENV="$HOME/other.env"`; nothing is written to `~/.bashrc`), or per command (`CI_ENV=$HOME/other.env bin/master update`). It cannot be set inside the file itself. Under systemd, name the file in the unit instead (`EnvironmentFile=` for the master, `Environment=CI_ENV=...` for the website) |
| `CI_DIR` | where this repository is on the master and the workers, **required** |
| `CI_WORKERS_DIR` | folder that holds the worker folders on the worker machine (`~/.buildbotci/indianlaw-w1`, ...), **required**; the cleanup of old checkouts looks only there |
| `CI_RESULTS_DIR` | where run directories go (one folder per repository) and where `profiles.json` is, **required**. All workers and the website must see it |
| `CI_MASTER_DIR` | **required** by `bin/master`: the master folder (`$HOME/.buildbotci/master`) |
| `CI_UI_VENV`, `CI_UI_PID_FILE`, `CI_UI_BIND`, `CI_UI_WORKERS`, `CI_DB_WAIT_SECONDS` | **required** by the scripts in `bin/`: the Python environment (`$HOME/.buildbotci`), the website's pid file, the address and port gunicorn listens on (`127.0.0.1:8020`), how many gunicorn workers it starts, and how many seconds `bin/wait-for-db` waits |
| `TZ` | **required**: the time zone of the master and the website (`Asia/Kolkata`); "every night at 21:00" means that zone |
| `CI_UI_URL` | public URL of the website; the build log prints a link to its run page |
| `CI_UI_SITE_NAME` | the name of the site in the header, page titles, emails and Buildbot's title (**required**, for example `Indian Kanoon CI`) |
| `BUILDBOT_ADMIN_USER` | **required**: login name of the administrator (`admin`); it can also force and stop builds |
| `BUILDBOT_URL`, `BUILDBOT_WWW_PORT`, `BUILDBOT_WORKER_PORT` | all **required**: the address Buildbot publishes for itself, and its web and worker ports (`8010` and `9989`) |
| `BUILDBOT_WWW_INTERFACE`, `BUILDBOT_WORKER_INTERFACE` | **required**: the address the master listens on for its web page and for workers (`127.0.0.1`; `0.0.0.0` for every address) |
| `CI_AUTO_CREATE_WORKERS`, `CI_AUTO_START_WORKERS` | `0` stops the website from making the worker folders, or from starting the workers, when a repository is saved (both **required**, `1` or `0`; the button on the repository pages says and does only what they allow). Local: `1` and `1`. **Production server: `0` and `0`**, and the workers are made and started by hand (README, "Server setup", step 7) |
| `CI_WORKER_MASTER`, `CI_WORKER_ADMIN` | **required** to make a worker (`bin/create-workers`, and the website when it saves a repository): how workers reach the master (`localhost:9989`, the host and `BUILDBOT_WORKER_PORT`), and the text of `info/admin` (`CI admin`) |

**Names.** Every setting of the CI starts with `CI_` (`CI_RESULTS_DIR`, `CI_UI_SECRET`, ...), or with `BUILDBOT_` when Buildbot itself reads it. `CI_ENV` names the settings file itself.

Settings that moved into the repo profile (setting them in the file has no effect any more; `manage.py ci_repos seed-legacy` reads them once): `CI_BRANCHES`, `CI_WORKERS`, `CI_PYTHON`, `CI_REPO_DIR`, `CI_REGRESSION_PROFILE`, `CI_PROFILE_FILE`, `CI_CRON_MINUTE`, `CI_CRON_HOUR`, `CI_MAX_RUNS`, `CI_MAX_SHARDS`, `CI_MAX_PARALLEL_SHARDS`, `CI_STEP_TIMEOUT`, `CI_STEP_MAX_TIME`.

Nothing outside has to reach the master, so it works on a private network. Build logs never contain the environment of a step, because it holds the passwords.

### The website

| Variable | Purpose |
|---|---|
| `CI_UI_SECRET` | **required**. Signs the login cookies. Keep it the same between restarts, or everyone is signed out |
| `CI_UI_DB_URL` | **required**: the database for the accounts (the same Postgres as Buildbot's, without the `?options` part). `postgresql://` and `sqlite:///file` are supported. `bin/wait-for-db` reads it too |
| `CI_UI_DB_SCHEMA` | Postgres schema for the account tables. Use `ciweb`: `migrate` creates it. The line is required; an empty value means Postgres's normal schema |
| `CI_UI_URL` | **required**: the public address of the website. Links in emails and reset links use exactly this, and it is also the only host Django accepts besides `localhost` |
| `CI_UI_ALLOWED_HOSTS` | extra host names the website may be reached by, comma separated; the line is required, empty means none |
| `CI_SMTP_HOST`, `CI_SMTP_PORT`, `CI_SMTP_USER`, `CI_SMTP_PASSWORD`, `CI_SMTP_FROM`, `CI_SMTP_SECURITY` | outgoing email for confirmation and reset links. All six lines are required; the port is for example `587`, security `starttls` (or `ssl`, `none`). With an empty host or sender, or no `CI_UI_URL`, nothing is emailed and administrators issue reset links by hand |
| `CI_UI_SECURE_COOKIES` | **required**: `1` when the website is served over HTTPS, so the cookies are never sent over plain HTTP |
| `CI_UI_BEHIND_PROXY` | **required**: `1` when a reverse proxy (nginx) in front sets `X-Forwarded-Proto` |
| `CI_UI_SSL_REDIRECT`, `CI_UI_HSTS_SECONDS` | `1` and a number of seconds, to redirect plain HTTP to HTTPS and tell browsers to insist on HTTPS. Both **required** (`0` and `0` for off); the proxy can do the redirect |
| `CI_BUILDBOT_URL`, `CI_BUILDBOT_USER`, `CI_BUILDBOT_PASSWORD` | where Buildbot is (`CI_BUILDBOT_URL` is also required by the master and the runner), and the login the website uses to start runs (the master creates it from the same name, so set it the same on both). `CI_BUILDBOT_USER` and `CI_BUILDBOT_PASSWORD` are both **required**, by the master and by the website: the master creates the account with them (`master.cfg: WEB_USER`, `WEB_PASSWORD`) and the website signs in with them (`ciweb/settings.py: BUILDBOT_USER`, `BUILDBOT_PASS`), so they come from the one settings file both read (make a value with `python3 -c "import secrets; print(secrets.token_hex(32))"`). Nothing stands in for the password, and the name must not be the administrator's (`BUILDBOT_ADMIN_USER`). A website and a master that read different values give "Buildbot login failed (HTTP 401)". Apply a change to `master.cfg` with `bin/master update`, and restart the website after changing either value |
| `CI_UI_SITE_NAME`, `CI_WORKERS_DIR` | the site name; where the workers are, to tell administrators which are missing. The website writes the repo profiles to `<CI_RESULTS_DIR>/profiles.json`, always |
| `CI_UI_LOG_LEVEL` | **required**: how much the website logs (`INFO`) |
| `CI_UI_DEBUG` | **required**: `1` shows detailed error pages (only on your own machine; `runserver` refuses them on any other address), `0` turns them off. It is not decided by how the website is started |

Serve it over HTTPS (a reverse proxy such as nginx in front of gunicorn) and set `CI_UI_SECURE_COOKIES=1` and `CI_UI_BEHIND_PROXY=1`. Without HTTPS, passwords and cookies cross the network in clear text. `python manage.py check --deploy` lists what Django still advises for your settings. Static files (the style sheet, the administration look) are served by WhiteNoise from the same process, so no extra web server is needed for them.

The website and the worker must see the same `CI_RESULTS_DIR` (same machine, or a shared mount). After adding a repository, open it and press **Refresh test list** for each branch so the picker has a test list.

### Using a settings file with another name

The settings file has no default name: `CI_ENV` must name it, in every terminal you start a script or `manage.py` from (`export CI_ENV="$HOME/bb-master.env"`), and in the systemd units (the templates in `deploy/systemd/` set it). Keep **one** settings file. A second file with another `CI_RESULTS_DIR` or `CI_BUILDBOT_USER` makes the website save repositories where the master does not look (the master then rejects the workers as unknown users) and fail to queue runs with "Buildbot login failed (HTTP 401)".

Both the master and the website must read the **same** file. When it has another name, `CI_ENV` says which. In every terminal you start them from:

```bash
export CI_ENV="$HOME/other.env"     # by hand, per terminal; not in ~/.bashrc
echo $CI_ENV
```

- The `bin/` scripts (`bin/master`, `bin/workers`, `bin/run-ui`, ...) load `$CI_ENV` themselves; `manage.py` and `runserver` read the same file by themselves. Never `source` it or export single settings by hand: a setting already exported in a terminal beats the file for the website (that is how the master and the website once ended up with different accounts and a "login failed (HTTP 401)").
- The master and the website read the file only when they start: restart both after editing it.
- To check that both agree, compare `CI_RESULTS_DIR` and `CI_BUILDBOT_USER` as the master has them (`tr '\0' '\n' < /proc/$(cat ~/.buildbotci/master/twistd.pid)/environ | grep -E '^CI_(RESULTS_DIR|BUILDBOT_USER)='`) with what a new website process gets (`python manage.py shell -c "from django.conf import settings; print(settings.RESULTS_DIR, settings.BUILDBOT_USER)"`).
- Under systemd nothing is exported: `buildbot-master.service` has `EnvironmentFile=/home/<account>/<file>`, `ci-ui.service` has `Environment=CI_ENV=/home/<account>/<file>`, both with absolute paths, and the file is owned by the service account with mode 600. The workers do not load it.

### Run modes of the website

- `python manage.py runserver` (development): loads the file `CI_ENV` names by itself as plain data (never run as commands; anything already set in the terminal wins), reloads on code, template and style sheet changes, shows detailed error pages when `CI_UI_DEBUG` is `1`, port 8020. It refuses detailed error pages on an address other than this machine's own. It does not notice a changed settings file.
- `manage.py migrate`, `createsuperuser`, `ci_users ...` and `ci_repos ...` find the settings the same way.
- `bin/run-ui` (real use): see "Scripts". `deploy/systemd/ci-ui.service` runs it.

## Server: systemd and the database

`deploy/` has templates (replace the account, folders and host names; nothing in it is installed by itself): `deploy/bb-master.env.example`, `deploy/systemd/` and `deploy/nginx/ci.conf` (HTTPS in front of the website).

| Unit | Notes |
|---|---|
| `buildbot-master.service` | `Requires=` and `After=postgresql@localdbs.service`; `ExecStartPre` runs `bin/wait-for-db`; `ExecReload` is `buildbot reconfig` (running builds are kept); `ExecStopPost` runs `bin/clean-worktrees --all` after every stop or crash; start limit 5 in 10 minutes; memory and task limits; hardening |
| `ci-ui.service` | same database dependency and wait; runs `bin/run-ui` (migrates first, so the longer start timeout); `ExecReload` sends `HUP` to gunicorn |
| `ci-clean-worktrees.service` and `.timer` | once a day at 18:00 (and 5 minutes after boot) runs `bin/clean-worktrees` (no `--all`: it asks Buildbot and leaves running builds alone). Install both and `systemctl enable --now ci-clean-worktrees.timer` |
| `buildbot-worker@.service` | one instance per worker; memory limit (size it as total memory minus 2 GB, divided by the number of workers); no database dependency (workers talk only to the master); `ConditionPathExists` on the worker's `buildbot.tac` so a deleted worker does not start; 90 seconds to stop, `KillMode=control-group`; does **not** load the settings file |

Why the database is `postgresql@localdbs.service` and a wait script: that unit is "started" when `pg_ctl` returns, which can be before logins work, and with `Requires=` the master and the website follow a deliberate stop or restart of Postgres. If your cluster instance has another name, change it in `buildbot-master.service` and `ci-ui.service`. The CI never installs or edits the Postgres unit itself, and `hub/tests/test_deploy_units.py` checks that the units keep these properties and that `deploy/systemd/` holds no `postgresql*` file.

### Database layout

One PostgreSQL database, `cidb`, owned by the role `ci`, with one schema for each program:

| Schema | Used by | How the program is told |
|---|---|---|
| `buildbot` | the Buildbot master (its own tables) | `BUILDBOT_DB_URL` ends with `?options=-csearch_path%3Dbuildbot` |
| `ciweb` | the website (`ci_users`, `ci_repos` and `ci_repo_branches` for the repo profiles, sessions, Django tables) | `CI_UI_DB_SCHEMA='ciweb'`; `ciweb/db.py` turns it into `-c search_path=ciweb` |

- `CI_UI_DB_URL` is the website's own address (same role and database, no `?options` part). Do not give it Buildbot's address with the `?options` part: `ciweb/db.py` keeps only the SSL and timeout options of an address, and the website needs its own schema (`CI_UI_DB_SCHEMA`).
- `manage.py migrate` runs `CREATE SCHEMA IF NOT EXISTS ciweb` first, then creates the tables. Buildbot does not create its schema: create `buildbot` before `buildbot create-master`.
- Run results are not in the database. They are files under `CI_RESULTS_DIR/<repository key>/`. The repo profiles are in the database and are also written to `profiles.json` for the master and the runners. If `profiles.json` is lost, `manage.py ci_repos export` writes it again.
- To wipe one program only: `DROP SCHEMA ciweb CASCADE` removes the accounts and the repo profiles; dropping and recreating `buildbot` resets Buildbot.

## After you change something

| You changed | What to do |
|---|---|
| Website code, templates, style sheet | With `runserver`: nothing, reload the browser (Ctrl+Shift+R for the style sheet). With gunicorn: `bin/apply-update` |
| A model or a migration (`ciweb/*/migrations`) | `bin/apply-update`, or restart `bin/run-ui` (both run `migrate`; with `runserver` stop it, start it again, then run `python manage.py migrate`) |
| A repo profile (website → Manage repositories) | Nothing: the master follows within seconds. New workers: `bin/create-workers`, then `bin/workers start` |
| `runner.py` or the code a run uses | Nothing. Every Buildbot run reads the files fresh from `CI_DIR` |
| `hub/buildbot/master.cfg` | `bin/master update` |
| `hub/repos.py`, `hub/adapters/`, `hub/buildbot/repo_config.py` (read from `CI_DIR` on every reconfiguration) | `bin/master reconfig`, no copy |
| `~/bb-master.env` | Restart the program that reads it (the master, the worker, `runserver` or `bin/run-ui`) |
| `requirements.txt` | `bin/apply-update` |
| `deploy/systemd/*.service` | Copy to `/etc/systemd/system/`, then `sudo systemctl daemon-reload` and restart the unit |

## The website: layout and warnings

**Look.** The reader picks one of four colour themes with the swatches at the bottom of the sidebar (kept in the browser, applied before the page is drawn): **Paper** (default: warm ivory page, deep teal), **Ocean** (cool page, dark blue sidebar), **Slate** (neutral grey, indigo, dark sidebar) and **Midnight** (dark; also the default on a system that asks for a dark screen). A theme is only a block of colour variables at the top of `app.css` (`:root[data-theme="..."]`, including the sidebar's `--nav-*`). To add one, copy a block, give it a name, add a swatch in `base.html` and `app.js`; the tests check that it defines every variable and that every text colour has at least 4.5 to 1 contrast. The text size starts at 100% of the reader's setting and grows gently with the screen (`html { font-size: clamp(...) }`); body text is 1rem, small text 0.9rem, and nothing is smaller than 0.8rem. Buttons and fields are at least 2.75rem high (`--touch`) so a finger can hit them. Breakpoints (in `rem`): above 90rem the page is centred and stops growing; up to 70rem a narrower sidebar; up to 56rem the sidebar becomes a drawer behind a menu button; up to 40rem one column, stacked buttons, full-width dialogs, tables that scroll sideways. Times and sizes are written out ("5 minutes 19 seconds", "2.0 kilobytes").

**Layout.** The site is called by `CI_UI_SITE_NAME` (a required setting). Every page has a sidebar (a drawer on a phone): Overview, each repository with a status dot (latest result; blue and pulsing while a run is in progress) and, for the open repository, its branches and **Run tests**; then, for administrators, **Manage repositories** and **People**; and at the bottom the account. The page itself starts with a title and its main buttons. Long forms (add and edit repository) end with their buttons as ordinary content, never fixed to the screen. **Unsaved changes** (`static/repos/unsaved.js`): leaving the add or edit form by Cancel, or by any link of the site, when a value differs from when the page was drawn, opens the warning dialog ("Leave without saving?", naming what changed, with Keep editing, Save changes and Discard changes). The back arrow, a refresh and closing the tab cannot show a page's own dialog: the browser's standard question is asked there, only when something changed. The security token, the counters of the branch table and a new branch row nobody filled in are not changes; a form that comes back from a save that did not happen (`data-unsaved="1"`: a mistake, or a change of workers waiting for confirmation) starts as changed. Tested under node in `ciweb/repos/tests/test_unsaved_script.py`. A successful save closes the form and returns to **Manage repositories**, which shows what happened (saved, workers made, started or deleted) next to the Buildbot status and the workers; a form with a mistake, or a change of workers waiting for confirmation, stays open. The variable for the name in templates is `ci_name` (not `site_name`: Django's login view sets that one to the host name).

**The add and edit repository form** (`ciweb/repos/templates/repos/edit.html`, `static/repos/repo_form.js`, `ciweb/repos/probe.py`) is four steps, with links at the top that turn green as each is filled in: **1 Code** (the clone folder comes first, everything else follows from it), **2 Tests** (the test suite type as cards, each with a one-line `Adapter.best_for`), **3 Branches**, **4 Workers**. While the administrator types the clone folder or the Python, the page asks `POST /settings/repos/probe` (administrators only, read-only: it asks git a few questions and looks for files, and never runs a program of the repository and never shows the address of `origin` (the answer says only "Git repository with a remote called origin.")). The answer fills in what was not typed by hand: the key and name (from the folder name), the checkout name, the Python (`~/.<key>/bin/python` or the clone's `.venv` when one exists; the default `python3` may be replaced, a value somebody typed never is), the test suite type (`regressions/regression.py` means Module tests, pytest files mean pytest, otherwise Command checks; the card says "Looks right" and why), and the branches known to the clone (as of its last fetch), which appear as buttons that add or remove a branch row, with the clone's default branch added to a new repository. Under the branches, each row says in words what that branch will do ("Tested by itself at 21:00 (the default time).", "Tested only when someone runs it."), and a sentence below the repository's nightly switch sums it up (`static/repos/nightly.js`, which applies the rules above and is tested under node in `ciweb/repos/tests/test_nightly_script.py`). A save that is refused shows one box at the top of the form, "Nothing was saved. N settings need attention", listing every problem in the order of the steps, each with its step and a link to its field (`forms.error_summary`); the steps with a problem turn amber and the box takes focus. Cron syntax, duplicate branches and worker conflicts are checked in a second phase, only once the basic fields are valid, so they appear after the first mistakes are fixed. A new branch row that nobody typed a name in is ignored whatever its boxes say (`BranchForm.has_changed`). The folder check puts its suggested Python into the form once, and never asks again for a value it already put there (`static/repos/probe_rules.js`, tested under node). Less common settings (description, checkout name, environment variables, worker names and limits) are under **Advanced** disclosures that open by themselves when one has an error. A sentence above the buttons says what Save will create ("Indian Law: Module tests, 3 branches (1 tested every night), 3 workers."). The buttons stay at the end of the form, never fixed to the screen. The settings of a test suite type still come from `Adapter.fields`; a new type only adds `label`, `summary` and `best_for`.

**The overview** (`/`) has no counters ("1 repository, 0 runs in progress" says nothing a reader can act on). There is no headline over the cards: a headline such as "Everything is passing" is wrong as soon as one repository fails and another passes, so a card carries no overall label either: each branch row shows its own latest result. It is one card for each repository, with no summary label and no coloured stripe on the card itself (each branch row shows its own latest result), a strip of the last 12 results of each branch (one bar for each run, newest on the right and taller; hover for the result and its age), the latest result with its failing count, revision and age, what is in progress (the same numbers as the sidebar) and a **Run tests** button. The card's title is its link (a stretched link, so the button inside it is a real button).

**The repository page** (`/r/<key>/`) answers "can a run start?" before anything is pressed: a strip of two facts (**Workers** connected, **Nightly runs**) and, when nothing can run, an alert that says why and what to do: the repository is disabled (an administrator is told to enable it; everybody else is told it is blocked and to contact the administrator, and the earlier results stay readable); Buildbot cannot be reached (a three second wait at most, so the page never hangs); no worker is connected (it counts the runs waiting, and offers administrators the button, worded by the two switches); or Buildbot could not load the repository's settings (the only time the page speaks about Buildbot's settings: when they are fine nothing is said).

**What "in progress" means** (`ciweb/runs/activity.py`). A run's record (`run.json`) says `running` until the run writes its end, and nothing writes it when Buildbot gives a build back (state RETRY, for example after its worker went away) or loses it. So the sidebar, the overview and the repository page never trust the record alone: they ask Buildbot (`buildbot_client.live_runs`: executing builds and requests no worker has taken; remembered 5 seconds, a failure too) and show each run as **running** (a build is executing), **waiting for a worker** (a request waits, which is what a RETRY leaves) or **stalled** (the record says in progress, Buildbot has nothing; not counted as in progress; pressing Stop closes it as aborted). A run younger than 90 seconds keeps its record, and when Buildbot cannot be asked every record is shown as written. All three pages use `activity.settle` and `activity.summary`, so their numbers cannot differ. **Add branch** is a small button next to the Branches heading. The test list (`/r/<key>/new` ) keeps the modules in the catalog's order, has **Expand all / Collapse all**, and shows no failing counts or "select failing" shortcut (the run page has **Re-run failing**).

**Every risky action asks first, in a dialog** (one shared `<dialog id="confirm-dialog">` in `base.html`, driven by `app.js`). Put `data-confirm="what happens"`, `data-confirm-title`, `data-confirm-items="one|two"`, `data-confirm-ok` and `data-confirm-tone="danger|warn"` on a form or its submit button, or call `window.ciConfirm({...}, callback)` from script. Used for: stopping a run, disabling a repository, removing a branch, rejecting or disabling a person. Deleting a repository has its own dialog that lists what the ticked options will delete (`repos/delete.html`). Without JavaScript the forms are sent without the dialog; the server still requires the typed key for a delete, and the confirmation page for stopping someone else's run. Do not use `window.confirm`. `window.ciConfirm` also takes `cancel` (the text of the button that closes the dialog) and `alt: {text, run}` (a third button between the two, hidden unless given), for a choice such as Keep editing, Save changes and Discard changes.

## Accounts

Developers need an account to start a run or refresh a test list. Reading runs, logs and differences needs no login. This is Django's own account system, with a few additions.

- **Where they live:** Django's tables in the database named by `CI_UI_DB_URL`, in the schema `CI_UI_DB_SCHEMA`. The users are in the table `ci_users`. They are separate from Buildbot's own tables, and Buildbot never touches them.
- **Passwords:** stored only as **Argon2id** hashes with a random salt for each password, never encrypted and never readable. A password needs at least 10 characters, must not be a common or all-number one, and must not contain the user name or email.
- **Sign up:** `/signup`. The account starts as `pending` and cannot sign in, whatever its email address. It becomes active only when an administrator approves it (the People page, or `python manage.py ci_users approve NAME`). With email set up, the owner can also open the emailed link to confirm the address: that proves the address is theirs (the People page shows it) and nothing more, it never lets the account in. There is no list of trusted domains: the old setting `CI_SIGNUP_DOMAINS` is gone, and a settings file that still has it is simply ignored.
- **Sign in:** `/login`, by user name or email, in any letter case. Five wrong passwords lock the account for 15 minutes. The messages never say whether the name or the password was wrong. The words "waiting for approval" or "disabled" only appear after the right password.
- **Forgot password:** `/forgot` emails a one-time link that is valid for 1 hour and stops working as soon as the password is changed. Asking for it never reveals whether an address has an account, and only active accounts get one. Using the link signs the account out everywhere. Without email settings, an administrator issues the link (below).
- **Change password:** `/account/password`, which needs the current password and signs out the other devices.
- **Sessions:** server-side rows in `django_session`, valid for 12 hours, in a cookie that is `HttpOnly` and `SameSite=Lax`. Disabling an account or changing its password ends its sessions at once.
- **Forms:** every form carries a secret token (Django's CSRF protection), so another website cannot make your browser start a run.
- **Approval queue:** administrators (accounts marked staff) see a **People** link with a red count in the header and a banner on every page while anyone is waiting. The **People** page (`/people`) lists the waiting sign-ups with **Approve** and **Reject** buttons, and everyone else with **Disable**, **Enable** and **Unlock**. Rejecting removes the sign-up, so the person can try again. Nobody can disable themselves, and ordinary users cannot open the page.
- **Email about approvals:** with email set up, every active administrator is emailed when someone signs up (name, email address and a link to the People page), and the person is emailed when they are approved or rejected. Without email settings, the banner and the People page still work; an administrator just has to look.
- **Header:** signed-in people see their name in an account chip (it opens their account page) and a **Sign out** button on every page.

The run list records the signed-in name, and scheduled runs are recorded as `Auto`, a name nobody can register.

**Administrator tools.** In the same environment as the website (`manage.py` reads the file `CI_ENV` names by itself):

```bash
cd ~/buildbotci
python manage.py ci_users list                          # everyone, with state
python manage.py ci_users add alice alice@example.com   # active at once; asks for the password
python manage.py ci_users approve bob                   # let a pending account in (also: enable)
python manage.py ci_users disable bob                   # stop an account signing in
python manage.py ci_users reset bob                     # print a one-time reset link to send them
python manage.py ci_users passwd bob                    # set a new password yourself
python manage.py ci_users unlock bob                    # clear a lock from wrong passwords
python manage.py ci_users mail-test me@example.com      # check the SMTP settings
```

The People page covers the daily work in a browser. For everything else, `/admin/` is available to accounts marked staff (the one from `createsuperuser` is); the People page does not point to it: a list of users with filters, and the actions **Approve**, **Disable** and **Unlock** for the ones you tick. Whoever can run `manage.py` can reach the database, so it is the administrator. Not included: two-factor sign-in, and limits per network address. Buildbot's own web page keeps its separate `admin` and website logins from the settings above.

## Run directory layout

Each repo profile has its own folder inside the results folder, so results are kept per repository:

```
$CI_RESULTS_DIR/
  profiles.json                 the repo profiles, written by the website (mode 600); read by the master and the runners
  profiles.applied.json         what the master reports it has loaded
  cleanup.json                  builders whose Buildbot history the website asked to erase
  <repo key>/
    catalogs/<branch>.json      tests and modules of each branch, refreshed by every run (a branch release/1.2 is release__1.2.json)
    state/last_tested.json      last scheduled commit per branch
    runs/<run id>/
      run.json                  repository, suite type, state, requested by, selection, per-test status, counts, shards (written by plan and finalize)
      shards/<n>.json           one per module build: worker, state, build link, its tests' status (written live by that worker)
      stop.json                 the request to stop the run, if any
      runner.log                console output of the run, shard lines prefixed with [shard n]
      tests/<test id>/
        result.json             status, reason, timings, hunks, exception, how to reproduce it
        log.txt                 stdout, stderr and logging of that test
        actual, expected, diff.txt   only kept when the test did not pass (diff.txt and expected only for suites that compare output)
```

Deleting a repo profile keeps its folder unless you ask to delete the results. Results from before there were repo profiles are moved into `indianlaw/` by `manage.py ci_repos seed-legacy`.

Every failed test keeps its **complete** files: `diff.txt` (the whole unified diff made by git's histogram algorithm, however large), `expected` and `actual`. The test page shows them in a **Full files** box at the top, with sizes, download buttons and the exact path on disk, and the Buildbot log of the module prints the same paths (and, with `CI_UI_URL` set, links) right under each failed test.

The runner cuts the diff at record boundaries, so a region never mixes two documents, cases or blocks (for example the end of one document and the header of the next). In the Module tests type, how an expected file is divided into records is described by `record_formats` in `hub/impact_map.json`. Each rule names the output files it applies to (`outputs`, glob patterns) and then either `start` (alternative lists of regular expressions for consecutive lines that begin a record, for example `=====`, `docid:`, `RELURL:`) or `key` (a regular expression whose group is the record's key; a new record begins when the key changes, as in the `resolve_*` CSV files, where many rows share a docid). `label` is an optional regular expression with a group, looked for in the first lines of a record (by default the first line of the record is the label). Rules exist for every output of every module that has a record structure: layout documents, `header` cases, `structural` blocks, `FILE:` texts, cited-document files, resolution CSVs, causelists, lawsik, query `TEST` blocks and the files with one record per line. Outputs without a rule (for example `xml_deserialization`) are shown as git made them, and so are the golden-file differences of the `command` type. To support a new output, add a rule; a rule that finds no record is ignored. Only context lines of the neighbouring record are dropped; every changed line is kept, in order. The label of each region is written after its `@@ … @@` line in `diff.txt`, like git's function context. The Diff tab shows the differences in pages of 15 documents: all the differing regions of one document are shown together under one number, with the count of regions. The downloads are the whole file. Runs saved before this existed only know the document of their first 1000 regions; the rest show one number per region.

Passing tests keep only `log.txt` and `result.json`, because the expected files together are about 0.5 GB. Nothing prunes old runs by itself: run `bin/prune-runs --days N --yes` (without `--yes` it only lists) from cron.

## Using it from a shell

Every runner command needs the repo profile (`--repo KEY`, or `CI_REPO`) and finds `profiles.json` through `CI_RESULTS_DIR` (or `--profiles-file`). With the settings file loaded (`set -a; . ~/bb-master.env; set +a`):

```bash
python runner.py repos                                       # the repo profiles
python runner.py --repo indianlaw sync --branch 2026         # git fetch origin, print the latest commit
python runner.py --repo indianlaw catalog --branch 2026      # read the test list of origin/2026
python runner.py --repo indianlaw select                     # what would run for changes since last tested
python runner.py --repo indianlaw run --tests "header.bombay_hdr layout"
python runner.py --repo egazette run --all                   # one process, no Buildbot, no shards (uses the clone as it is)
python runner.py prune --days 30                             # all repositories; add --repo KEY for one
```

Run it with the repository's own Python (the one in its profile). The original command line of `indianlaw` is unchanged and does not use the CI: `python regression.py -P local -m layout -t analyze_paras`, and `-p` to write or refresh an expected file.

Repo profiles from a shell (in the website's environment; `manage.py` reads the file `CI_ENV` names by itself):

```bash
python manage.py ci_repos list                  # the profiles, their branches and workers
python manage.py ci_repos export                # write profiles.json again from the database
python manage.py ci_repos workers [KEY]         # which workers exist on this machine (--create makes them)
python manage.py ci_repos start-workers|stop-workers|restart-workers|status-workers [KEY] [--worker NAME]   # what bin/workers runs
python manage.py ci_repos remove-workers ...    # what bin/delete-workers runs
python manage.py ci_repos remove KEY [--yes]    # delete a whole repository
python manage.py ci_repos seed-legacy --dry-run # make the indianlaw profile from the old settings and move the old results
```

## Tests

Run this repository's own tests in the Buildbot environment (it has Django, argon2 and Buildbot):

```bash
cd ~/buildbotci
python manage.py test ciweb                                   # the website, the repo profiles, the accounts, worker control
PYTHONPATH=. python -m unittest discover -s hub/tests -t .    # runner, adapters, git handling, store, differences, master configuration, systemd units
```

The contract tests need the project's own Python, so run them there: `python -m unittest hub.tests.test_contract`. They are skipped when `indianlaw` is not next to this folder (set `CI_REPO_DIR`) or its branch has no `regression.MODULES`. The pytest adapter tests need pytest in the Python that runs them (they are skipped otherwise). The website tests use a temporary SQLite database and temporary folders; they never touch Postgres or your real worker folders.

### Testing this repository with the CI itself

The suite needs no settings file, no secrets and no database server (`manage.py test` switches the website to a temporary SQLite database by itself), so a worker can run it as it is. Add this repository as a repository in the website (**Manage repositories → Add**) with the type **Command checks**:

| Setting | Value |
|---|---|
| Folder of the clone | this repository's clone (for example `~/buildbotci`) |
| Python | the Python of the Buildbot environment (`$HOME/.buildbotci/bin/python`): it has Django, argon2 and Buildbot, which the tests need |
| Checks | the five lines below |
| Branches | the branches you want tested; workers: one or more |

```
accounts.tests | python manage.py test ciweb.accounts
repos.tests    | python manage.py test ciweb.repos
runs.tests     | python manage.py test ciweb.runs
site.tests     | python manage.py test ciweb.tests
hub.tests      | python -m unittest discover -s hub/tests -t .
```

Each name before the dot is a module, which is the unit of parallel work: with several workers the five run at the same time. A check passes when its command exits 0, and its complete output is the test's log. The contract tests inside `hub.tests` are skipped unless `indianlaw` is next to this folder and the Python can import it.
