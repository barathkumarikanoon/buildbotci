# Indian Kanoon CI

## What it is

Our applications have test suites that are slow to run by hand, and nobody knows what broke until someone runs them. This repository is the CI that runs them for us. It tests **any number of repositories**, each described once, in the website, as a *repo profile*:

- **Automatically**, at a time you set for each repository, it checks the branches you mark and, if there is a new commit, runs all the tests.
- **On demand**, a developer opens a repository, clicks a branch, picks tests and clicks **Queue run**.
- Tests are split by module and run in parallel on the repository's own workers (three by default).
- The website shows live progress, logs and results, kept separately for each repository and branch. Suites that compare output with an expected file also show the exact difference.

Each repository says how its tests are found and judged (its *test suite type*):

| Type | For | A test passes when |
|---|---|---|
| **Module tests** | `indianlaw` (the Indian Kanoon regression framework) | its output equals `regressions/expected/<name>` |
| **pytest (Python tests)** | a suite run by pytest, for example `legal-chatbot` | pytest says so |
| **Command checks** | anything runnable from a shell, for example `egazette`, or a list of files to convert and compare | the command ends without an error; or what it prints equals a saved text file; or, for a list of files, what your command saves for each file equals the saved correct result of the same name (`act1.pdf` has `act1.html`, `act1.bluebell`, ...) |

A new type is one small class (`CLAUDE.md`, "Adding a new type of test suite").

It is made of three parts:

| Part | What it does |
|---|---|
| **Buildbot master** | Creates the builders, schedules and workers of every repo profile by itself, queues runs, hands each module to a free worker |
| **Buildbot workers** | Check out the commit and run the tests of one module at a time. Every repository has its own workers |
| **Website** (`ciweb/`, Django) | Add and edit repositories, pick tests, start and stop runs, read results. Starting a run needs an account; reading needs none. Administrators manage repositories and people |

The CI never changes a repository's working copy. It runs `git fetch origin` in the clone you name and tests throwaway `git worktree` checkouts. Nothing in the tested repositories refers to this one.

How it works inside (run flow, repo profiles, test suite types, every setting, accounts, data layout) is in `CLAUDE.md`.

## Folders

```
~/
  buildbotci/     this repository
  indianlaw/      a clone of a tested repository, remote named origin (one clone per repo profile)
  egazette/
  .buildbotci/    Buildbot virtual environment, master/ and the worker folders (made below)
  ci-results/     results of every repository, one folder each (made by the CI)
```

`git fetch origin` in each clone must work without a password (an SSH key or a deploy key).

## Local setup

One machine: the master, the workers of each repository and the website, all started by you.

**You need:** Python 3, git, PostgreSQL, a clone of each repository to test, and the Python environment each repository's tests need (for example `~/.indianlaw/bin/python`).

**1. Database** (once, as the Postgres administrator: `sudo -u postgres psql`)

One database holds everything, with one schema for each program:

| Name | What |
|---|---|
| role `ci` | the database login both programs use |
| database `cidb` | the one database |
| schema `buildbot` | Buildbot's tables (the master) |
| schema `ciweb` | the website's tables (accounts, sessions, repo profiles) |

```sql
CREATE ROLE ci LOGIN PASSWORD 'CHANGE-ME';
CREATE DATABASE cidb OWNER ci;
\c cidb
CREATE SCHEMA buildbot AUTHORIZATION ci;
CREATE SCHEMA ciweb    AUTHORIZATION ci;
```

Make the password with `python3 -c "import secrets; print(secrets.token_hex(12))"` and use the same one in both database addresses below.

**2. Buildbot environment**

```bash
python3 -m venv ~/.buildbotci
. ~/.buildbotci/bin/activate
pip install -r ~/buildbotci/requirements.txt
```

**3. Settings file `~/bb-master.env`**

One `KEY='value'` per line. Put a comment on a line of its own, never after a value: the website and systemd read a trailing comment as part of the value. Write paths as `'$HOME/...'`. Leave out `export` on a server (systemd ignores those lines); locally it works either way.

```bash
# ================= Buildbot master =================
# Its database, its accounts, its address, and the ports and addresses it listens on.
# The part after ? makes Buildbot use the buildbot schema.
BUILDBOT_DB_URL='postgresql+psycopg2://ci:CHANGE-ME@localhost/cidb?options=-csearch_path%3Dbuildbot'
BUILDBOT_WORKER_PASSWORD='CHANGE-ME'
BUILDBOT_ADMIN_USER='admin'
BUILDBOT_ADMIN_PASSWORD='CHANGE-ME'
BUILDBOT_URL='http://127.0.0.1:8010/'
BUILDBOT_WWW_PORT='8010'
BUILDBOT_WORKER_PORT='9989'
BUILDBOT_WWW_INTERFACE='127.0.0.1'
BUILDBOT_WORKER_INTERFACE='127.0.0.1'

# ================= Scripts in bin/ =================
# Where the Python environment and the master live, and how the website is started and waited for.
CI_UI_VENV='$HOME/.buildbotci'
CI_MASTER_DIR='$HOME/.buildbotci/master'
CI_UI_PID_FILE='$HOME/.buildbotci/ui.pid'
CI_UI_BIND='127.0.0.1:8020'
CI_UI_WORKERS='2'
CI_DB_WAIT_SECONDS='90'

# ================= Folders and workers =================
# Where the CI, its results and its workers are, how workers reach the master, and the time zone.
CI_DIR='$HOME/buildbotci'
CI_RESULTS_DIR='$HOME/ci-results'
CI_WORKERS_DIR='$HOME/.buildbotci'
# 1: saving a repository in the website makes and starts its workers (local use). 0: you do it by hand (server).
CI_AUTO_CREATE_WORKERS='1'
CI_AUTO_START_WORKERS='1'
# How workers reach the master (host and worker port), and the text of the Admin column on Buildbot's workers page.
CI_WORKER_MASTER='localhost:9989'
CI_WORKER_ADMIN='CI admin'
TZ='Asia/Kolkata'

# ================= Django web UI =================
# The website: its secret, name, address and database, and the login it uses to talk to Buildbot.
CI_UI_SECRET='CHANGE-ME-long-random-value'
CI_UI_SITE_NAME='Indian Kanoon CI'
CI_UI_URL='http://127.0.0.1:8020'
# 1 shows detailed error pages: only on your own machine.
CI_UI_DEBUG='1'
CI_UI_LOG_LEVEL='INFO'
# Empty means none.
CI_UI_ALLOWED_HOSTS=''
CI_UI_DB_SCHEMA='ciweb'
# Same role, password and database as above, without the ?options part.
CI_UI_DB_URL='postgresql+psycopg2://ci:CHANGE-ME@localhost/cidb'
CI_BUILDBOT_URL='http://127.0.0.1:8010/'
CI_BUILDBOT_USER='ci-ui'
# The password of the website's own Buildbot account (CI_BUILDBOT_USER).
CI_BUILDBOT_PASSWORD='CHANGE-ME'

# ================= HTTPS =================
# Locally the website runs over plain HTTP, so these are 0; on a server see "Server setup", step 6.
CI_UI_BEHIND_PROXY='0'
CI_UI_SECURE_COOKIES='0'
CI_UI_HSTS_SECONDS='0'
CI_UI_SSL_REDIRECT='0'

# ================= Outgoing email =================
# Empty host and sender: nothing is emailed (keep the lines).
CI_SMTP_HOST=''
CI_SMTP_PORT='587'
CI_SMTP_USER=''
CI_SMTP_PASSWORD=''
CI_SMTP_FROM=''
CI_SMTP_SECURITY='starttls'
```

Replace every `CHANGE-ME` with your own value and keep the file private (`chmod 600 ~/bb-master.env`). Make each password and the secret with `python3 -c "import secrets; print(secrets.token_hex(32))"`, and give every one its own random value.

- **The website's Buildbot account.** `CI_BUILDBOT_USER` and `CI_BUILDBOT_PASSWORD` are the name and password of the website's own Buildbot account: the master creates that account from them and the website signs in with them, both from this one file. People who sign in to Buildbot's own pages use the `admin` account (`BUILDBOT_ADMIN_PASSWORD`).
- **Nothing has a default.** Every setting in the block above must be in the file, and none stands in for another: the master, the runner, the website and the scripts stop with an error that names the missing one. `CI_ENV` itself has no default either. A setting that switches a feature off (`CI_UI_ALLOWED_HOSTS`, the `CI_SMTP_...` lines, `CI_UI_DB_SCHEMA`) keeps its line with an empty value.
- **Local values.** Keep `CI_UI_SECURE_COOKIES` and `CI_UI_BEHIND_PROXY` at `0` locally: the website runs over plain HTTP there. The server values are in "Server setup".
- **Other files.** The repo profiles are always written to `<CI_RESULTS_DIR>/profiles.json`. The complete list is `deploy/bb-master.env.example`; what each setting does is in `CLAUDE.md`.
- **After a change.** After changing `hub/buildbot/master.cfg` run `bin/master update`, and restart the website after changing a password.

Settings are named `CI_...` (or `BUILDBOT_...`).

**Making both programs use this file.** One file serves the master and the website, and `CI_ENV` names it: there is no default file name, so every script in `bin/`, `manage.py` (except `manage.py test`) and the units stop with "CI_ENV is not set" until it is named. Keep **only one** settings file: a second one with another `CI_RESULTS_DIR` or `CI_BUILDBOT_USER` is how the website ended up saving repositories where the master does not look and failing to queue runs with "login failed (HTTP 401)". In **every terminal** you start the master, the workers or the website from, run this first:

```bash
export CI_ENV="$HOME/bb-master.env"      # the settings file; use your own file name here
echo $CI_ENV                            # check it
```

The setting lasts until you close that terminal; nothing is written to `~/.bashrc` or any other file, so type it again in each new terminal. For one command only, put it in front: `CI_ENV=$HOME/bb-master.env bin/master status`.

- The master and the workers are started with the scripts in `bin/` (`bin/master`, `bin/workers`, ...). They load `$CI_ENV` themselves.
- The website (`python manage.py ...`, `runserver`) reads the same file by itself.
- You never `source` the file or export single settings by hand (the one-time `create-master` in step 4 loads it inside brackets, so nothing stays exported). A setting already exported in a terminal beats the file for the website, which is how the master and the website end up with different accounts and a "login failed (HTTP 401)".
- After you edit the file, restart the master and the website. They only read it when they start.
- To check that both agree:

```bash
tr '\0' '\n' < /proc/$(cat ~/.buildbotci/master/twistd.pid)/environ | grep -E '^CI_(RESULTS_DIR|BUILDBOT_USER)='
python manage.py shell -c "from django.conf import settings; print(settings.RESULTS_DIR, settings.BUILDBOT_USER)"
```

Both lines must show the same results folder and the same account name.

On a server you do not export it by hand: systemd starts the programs, so the units name the file (see "Server setup", step 3).

Nothing about one particular repository goes in this file. Its folder, Python, branches, schedule, workers and test suite type are entered in the website (step 6).

**4. Master**

```bash
# once: makes the tables in the buildbot schema. The brackets load the file for this one command only,
# so none of its settings stay exported in your terminal (CI_ENV must be set, see above)
( set -a; . "$CI_ENV"; set +a; buildbot create-master --db "$BUILDBOT_DB_URL" ~/.buildbotci/master )
cd ~/buildbotci
bin/master update       # copies master.cfg, checks it, starts the master
```

Buildbot's own page is at http://localhost:8010. Until the first repository exists the master runs with a stand-in builder; adding a repository needs no restart and no new `master.cfg`. `bin/master status`, `stop`, `restart` and `check` do what they say.

**5. Website**

```bash
cd ~/buildbotci
python manage.py migrate            # creates the tables in the ciweb schema
python manage.py createsuperuser    # your administrator login
python manage.py runserver          # http://127.0.0.1:8020
```

`manage.py` reads the file `CI_ENV` names by itself. `runserver` reloads when you change code, templates or the style sheet. It is for your own machine only.

**6. Add your first repository** (in the browser)

Sign in as the administrator, open **Manage repositories** and press **Add a repository**. For `indianlaw`, for example:

| Field | Value |
|---|---|
| Key / Name | `indianlaw` / `Indian Law` |
| Clone folder | `$HOME/indianlaw` |
| Checkout name | `indianlaw` (its code imports itself by that name) |
| Python | `$HOME/.indianlaw/bin/python` |
| Test suite type | Module tests, environment profile `local` (and, if needed, a private settings file such as one with `DATADIR=...`) |
| Branches | `main`, `2026`; tick the ones tested automatically |
| Workers | 3 (named `indianlaw-w1` to `indianlaw-w3`) |

**A private settings file for Module tests** (`indianlaw` needs its data folder on every machine that runs its tests). Make it before you save the repository, one `NAME=value` per line, and name it in the repository's **Machine settings file** box:

```bash
mkdir -p ~/.buildbotci/private
echo "DATADIR=$HOME/indianlaw_data" > ~/.buildbotci/private/indianlaw.env
chmod 600 ~/.buildbotci/private/indianlaw.env
```

Then enter `$HOME/.buildbotci/private/indianlaw.env` as the machine settings file. Each worker merges it into the checkout's `.env.<profile>` before its tests; only the settings listed in it change. Instead of making the file by hand you can type `DATADIR=...` into **Settings to save in that file**. Saving the repository never writes the file: each worker creates it when it prepares its first run, and for a file that already exists the website shows the names of the settings it would add and saves only when you tick the confirmation box. The folder named in `DATADIR` must exist.

For a repository without a test framework of its own, such as `egazette`, choose **Command checks** and list the checks one per line (`name | command`). For a pytest suite such as `legal-chatbot`, choose **pytest (Python tests)** and give the paths. Each repository can use its own Python.

Coming from the time before repo profiles? `python manage.py ci_repos seed-legacy` makes the `indianlaw` profile from the old settings (`CI_BRANCHES`, `CI_PYTHON`, `CI_WORKERS`, ...) and moves the old results into their new folder. Afterwards remove those lines from `~/bb-master.env`.

Saving writes the repository to Buildbot within seconds (the page says when Buildbot has it). Running builds are not interrupted.

**7. Workers** (every repository has its own)

Saving a repository in the website makes its worker folders on this machine **and starts the workers**, as far as the two settings `CI_AUTO_CREATE_WORKERS` and `CI_AUTO_START_WORKERS` allow; the page says what it did. For a repository that already exists, press the button on its page (the **Workers** card shows each worker as Connected, Busy, Not connected or Not created). The button says what the two settings allow, and does only that: **Create and start workers** when both are `1`, **Create workers** or **Start workers** when only one is, and no button when both are `0` (the page then says what to run by hand). From a shell:

```bash
cd ~/buildbotci
bin/workers start indianlaw      # or no name: every worker here
bin/workers status               # "running, connected to the master"
```

`bin/create-workers` makes the folders from a shell, for a worker machine other than the website's, or after a warning on the save. Raising a repository's number of workers handles the new ones the same way, and lowering it deletes the removed workers' folders; before either happens, the website asks in a dialog that names the workers and their folders, and says that the test results are not touched (`CLAUDE.md`, "Changing the number of workers of a saved repository"). Started this way, workers get none of the CI's settings (no passwords): the master hands each build the few it needs. A worker needs `git`, the repository's Python, its data (for `indianlaw`, `DATADIR` must exist) and write access to `CI_RESULTS_DIR`. On a server with systemd the website cannot start units without sudo, so it shows the `sudo systemctl enable --now buildbot-worker@NAME` line to run; workers on another machine than the website are made and started there (set `CI_AUTO_CREATE_WORKERS=0` and `CI_AUTO_START_WORKERS=0`). On a production server both are `0`: see "Server setup", step 7.

Open the repository in the website and press **Refresh test list** once for each branch, so the test picker has a list. Then queue a run.

**Stopping**

```bash
bin/workers stop          # all workers (one that is running a build is skipped; --force stops it anyway)
bin/master stop
```

**After you change something**

| You changed | Do this |
|---|---|
| A repository in the website | Nothing. The master follows within seconds. With both worker settings `1` the website also makes and starts any new workers; with both `0` you run `bin/create-workers KEY` and start them |
| `~/bb-master.env` | Restart the program that reads it |
| `hub/buildbot/master.cfg` | `bin/master update` |
| `hub/repos.py`, `hub/adapters/`, `hub/buildbot/repo_config.py` | `bin/master reconfig` |
| Other code under `hub/`, `runner.py` | Nothing: every run reads it fresh |
| Website code | Nothing with `runserver`; reload the browser |

**Tests of this repository**

```bash
cd ~/buildbotci
python manage.py test ciweb
PYTHONPATH=. python -m unittest discover -s hub/tests -t .
```

The suite needs no settings file and no secrets, so the CI can test this repository too: add it as a repository of the type **Command checks** with the five checks listed in `CLAUDE.md`, "Testing this repository with the CI itself".

## Server setup

The same parts, kept running by systemd, with HTTPS in front of the website. Everything needed is in `deploy/`. Nothing in it installs itself: copy a file, edit it, install it.

| File | Use |
|---|---|
| `deploy/bb-master.env.example` | The full settings file for a server (HTTPS, email) |
| `deploy/systemd/buildbot-master.service` | Runs the master |
| `deploy/systemd/buildbot-worker@.service` | Runs one worker per instance (`@indianlaw-w1`, `@egazette-w1`, ...) with a memory limit |
| `deploy/systemd/ci-ui.service` | Runs the website with gunicorn through `bin/run-ui` |
| `deploy/systemd/ci-clean-worktrees.service`, `.timer` | Once a day at 18:00, and 5 minutes after boot, removes the checkouts that builds left behind (a worker that was killed or lost). Enable with `systemctl enable --now ci-clean-worktrees.timer` |
| `deploy/nginx/ci.conf` | HTTPS in front of the website |

The master and the website need the database, so their units `Require` and start after the Postgres unit `postgresql@localdbs.service`, and `bin/wait-for-db` holds their start until the database accepts logins. If your cluster instance has another name (`systemctl list-units 'postgresql@*'`), change it in those two files. The CI never installs or edits the Postgres unit itself. Workers talk only to the master, so they depend on the master and not on Postgres.

**What differs from the local setup**

| | Local | Server |
|---|---|---|
| Who starts the programs | you, in a terminal (`bin/master update`, `runserver`) | systemd |
| Settings file | named by `export CI_ENV=...` in each terminal | named in the units (`EnvironmentFile=`, `Environment=CI_ENV=`) |
| `CI_AUTO_CREATE_WORKERS`, `CI_AUTO_START_WORKERS` | `1` (saving a repository makes and starts its workers) | **`0` for both**: workers are made and started by hand (step 7) |
| `CI_UI_DEBUG` | `1` | `0` |
| `CI_UI_URL` | `http://127.0.0.1:8020` | the real `https://` address |
| `CI_UI_BEHIND_PROXY`, `CI_UI_SECURE_COOKIES` | `0` | `1` |
| `CI_UI_HSTS_SECONDS`, `CI_UI_SSL_REDIRECT` | `0` | `0` until HTTPS works, then `31536000` and `1` |
| Website | `manage.py runserver` | gunicorn through `bin/run-ui` |

**1. Prepare the machine.** As the account that runs the CI (the examples use `~/buildbotci`, `~/.buildbotci` and `~/bb-master.env`): install Python 3, git, PostgreSQL and nginx; clone this repository and each repository to test (`git fetch origin` in each clone must work without a password); make each repository's own Python environment. Then do local steps 1 (database) and 2 (Buildbot environment).

**2. Settings file.**

```bash
cp ~/buildbotci/deploy/bb-master.env.example ~/bb-master.env && chmod 600 ~/bb-master.env
nano ~/bb-master.env
```

Fill in every `CHANGE-ME` and `<...>` value, with these on a server:

- `CI_AUTO_CREATE_WORKERS='0'` and `CI_AUTO_START_WORKERS='0'`. The website then never makes or starts a worker by itself: you do it in step 7. The repository page says "Please create your own workers" and shows the two commands with the repository's key in them.
- `CI_UI_URL='https://<your-ci-domain>'`, `CI_UI_DEBUG='0'`, `CI_UI_BEHIND_PROXY='1'`, `CI_UI_SECURE_COOKIES='1'`.
- The role in `BUILDBOT_DB_URL` and `CI_UI_DB_URL` is the one from local step 1 (`ci`), with the same password in both.
- Every password and secret its own random value: `python3 -c "import secrets; print(secrets.token_hex(32))"`.

Keep every line of the file, even those that switch a feature off (an empty `CI_SMTP_HOST=''` and the others): nothing has a default, and a missing line stops the program with an error that names it. For your own terminal use, `export CI_ENV=~/bb-master.env` before the scripts.

**3. Edit the units.** They are written for the account `sushant` and `/home/sushant/...`. For another account, replace those in all of `deploy/systemd/*.service`. systemd does not expand `$HOME`, and `%h` means `/root` in system units, so write absolute paths.

Name the settings file in the units, not with `export` (a service does not see what you type in a terminal):

- `buildbot-master.service`: `EnvironmentFile=/home/<account>/bb-master.env` and `Environment=CI_ENV=/home/<account>/bb-master.env` (so `bin/wait-for-db` and `bin/clean-worktrees` read the same file)
- `ci-ui.service`: `Environment=CI_ENV=/home/<account>/bb-master.env` (so `bin/run-ui` reads the same file)

Use the real file name in both, owned by the service account with mode 600 (it holds the passwords). After you edit the file, run `sudo systemctl restart buildbot-master ci-ui`. The workers do not load it.

**4. Create the master** (once, as the CI account):

```bash
export CI_ENV=~/bb-master.env
( set -a; . "$CI_ENV"; set +a; ~/.buildbotci/bin/buildbot create-master --db "$BUILDBOT_DB_URL" ~/.buildbotci/master )
```

**5. Install and start the master and the website.**

```bash
export CI_ENV=~/bb-master.env
sudo cp ~/buildbotci/deploy/systemd/*.service ~/buildbotci/deploy/systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
cd ~/buildbotci
bin/master check        # puts master.cfg into the master folder (create-master leaves only a sample) and checks it
~/.buildbotci/bin/python manage.py migrate && ~/.buildbotci/bin/python manage.py createsuperuser     # once: the tables, then your administrator
sudo systemctl enable --now buildbot-master
sudo systemctl enable --now ci-ui
sudo systemctl enable --now ci-clean-worktrees.timer     # removes checkouts that no build step could remove (daily at 18:00 and after a boot)
```

Check with `systemctl status buildbot-master ci-ui` and `journalctl -u buildbot-master -n 50`. After a later change to `hub/buildbot/master.cfg`, run `bin/master update`; with the unit installed it uses systemd, and when systemd refuses it prints the `sudo systemctl ...` line to run.

**6. HTTPS.** Edit the host name and certificate paths in `deploy/nginx/ci.conf`, put it in nginx's configuration folder, then:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

When `https://<your-ci-domain>` works, set `CI_UI_HSTS_SECONDS='31536000'` and `CI_UI_SSL_REDIRECT='1'` in `~/bb-master.env` and run `sudo systemctl restart ci-ui`. Without HTTPS, passwords cross the network in clear text.

**7. Add the repositories and start their workers (by hand).** Because both automatic settings are `0`, saving a repository in the website changes only its profile (Buildbot has it within seconds); nothing is created or started. For each repository:

1. In the website, sign in as the administrator and add the repository (local step 6), including its private settings file if it needs one (for `indianlaw`, `DATADIR`).
2. Make its worker folders, as the CI account:

   ```bash
   export CI_ENV=~/bb-master.env
   cd ~/buildbotci
   bin/create-workers indianlaw
   ```

3. Start them, one systemd instance each, and enable them at boot:

   ```bash
   sudo systemctl enable --now buildbot-worker@indianlaw-w1 buildbot-worker@indianlaw-w2 buildbot-worker@indianlaw-w3
   bin/workers status indianlaw        # "running, connected to the master"
   ```

4. Open the repository in the website, check that the **Workers** card shows every worker as **Connected**, press **Refresh test list** once for each branch, then queue a run.

The same three steps again when you add a repository or raise its number of workers: the website asks first, then saves, and you run `bin/create-workers KEY` and the `systemctl enable --now` line for the new names. Lowering the number deletes the removed workers' folders, except those of a worker that systemd runs: they are kept until you stop it with `sudo systemctl disable --now buildbot-worker@NAME` (the page prints the line). `enable` makes a worker start at boot. `bin/workers` and `bin/master` use systemd on their own when the units are installed. Size the worker memory limit as `(total memory - 2 GB) / number of workers`.

**More worker machines.** Each needs this repository and the clones it serves at the same paths as on the master (a repository's clone folder and Python are the same on every machine), the worker unit, and a worker folder made with `buildbot-worker create-worker ... <master-host>:9989 <name> "$BUILDBOT_WORKER_PASSWORD"`. Name the workers as the repo profile does (the repository's edit page, "Worker names"). All workers and the website must see the same `CI_RESULTS_DIR` (the same machine or a shared mount), because the repo profiles file lives in it. Workers on other machines are started, stopped and deleted on those machines. For the master to accept them, set `BUILDBOT_WORKER_INTERFACE` to an address they can reach (`0.0.0.0` for every address) and, in the settings file of the worker machine, `CI_WORKER_MASTER` to the master's host and worker port.

**Updating**

```bash
cd ~/buildbotci && git pull
bin/apply-update        # installs requirements, migrates, reloads the website without dropping requests
bin/master update       # only if hub/buildbot/master.cfg changed (running builds are kept)
```

After you edit `~/bb-master.env`, restart the service that reads it.

## The `bin/` scripts

All load the file `CI_ENV` names by themselves (they stop if it is not set) and build every path from `$HOME`. Run them from `~/buildbotci` as the CI account. Those that act on runs, checkouts or workers take a repository key (`KEY`) or `--repo KEY`; without one they cover every repository.

| Command | What it does |
|---|---|
| `bin/master update` | Copies `master.cfg` into the master folder, checks it, then starts the master, or reloads it when it already runs (builds are kept). Also `check`, `start`, `stop`, `restart`, `reconfig`, `status` |
| `bin/create-workers [KEY]` | Makes the worker folders that do not exist yet on this machine and says how to start them |
| `bin/workers start\|stop\|restart\|status [KEY] [--worker NAME]` | Starts, stops, restarts or shows the workers on this machine: all, one repository's, or chosen ones. A worker running a build is not stopped unless `--force` |
| `bin/delete-workers [KEY] [--worker NAME] [--orphans]` | Stops and deletes chosen workers on this machine; the repository stays. Shows what it would do; `--yes` does it |
| `bin/run-ui` | Migrates, collects static files and starts the website with gunicorn (what `ci-ui.service` runs) |
| `bin/apply-update` | Installs requirements, migrates, reloads the website |
| `bin/wait-for-db [SECONDS]` | Waits until the database accepts logins (run by the units before they start) |
| `bin/prune-runs --days 30` | Lists runs older than 30 days; `--yes` deletes them. Put it in cron: nothing prunes runs by itself |
| `bin/clean-worktrees` | Removes build checkouts that crashed builds left behind, never those of running builds; `--all` only while Buildbot is stopped (it refuses otherwise) |
| `bin/clear-queue` | Shows unfinished work the master would resume after a crash; `--yes` cancels it. Stop the master first |

Deleting a whole repository (its profile, workers and, if asked, its results) is **Manage repositories → the repository → Delete…** in the website, or `python manage.py ci_repos remove KEY`.
