"""Any suite you can run from a shell. Each check is a command, judged by its exit code, or by its printed output compared
with a golden file, or (the `files` mode) each case of a list is a test: the command runs once for the case and the files it
writes are compared with the expected files that have the case's base name (see `hub/adapters/filematch.py`)."""
import os
import shlex

from hub import diffing
from hub.adapters import filematch
from hub.adapters.base import Adapter, Field, Outcome, CHOICE, INT, LINES, PATH, TEXT
from hub.adapters.process import run_streaming
from hub.store import ERROR, FAILED, ID_RE, NO_EXPECTED, PASSED

DEFAULT_MODULE = 'checks'


def parse_checks(text):
    """`name | command` lines to [(name, command)]. A name such as `smoke.import` puts the check in the module `smoke`;
    without a dot it goes in the module `checks`. Raises ValueError with the line number of a bad line."""
    checks, seen = [], set()
    for number, raw in enumerate((text or '').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        name, sep, command = line.partition('|')
        name, command = name.strip(), command.strip()
        if not sep or not name or not command:
            raise ValueError('line %d: write it as  name | command' % number)
        if not ID_RE.match(name) or '..' in name:
            raise ValueError('line %d: %r is not a usable name (letters, digits, dot, dash, underscore)' % (number, name))
        if name in seen:
            raise ValueError('line %d: the name %s is used twice' % (number, name))
        seen.add(name)
        checks.append((name, command))
    return checks


class CommandAdapter(Adapter):
    kind        = 'command'
    label       = 'Command checks'
    best_for    = 'Anything else: list the shell commands to run, or the files to convert and compare.'
    summary     = ('Each check is a shell command run in the repository. It passes when it ends without an error, or when what it prints equals a saved file. '
                   'Or give a list of files: your command is run for each one, and the result it saves is compared with the saved correct result of the same name.')
    fields = (
        Field('compare', 'How a check passes', CHOICE, 'exit',
              choices = (('exit', 'The command ends without an error (exit code 0)'),
                         ('golden', 'What the command prints equals a saved text file'),
                         ('files', 'A list of files, compared with saved results')),
              help = 'Choose "A list of files" when you have many input files, for example PDFs, and a saved correct result for each: your command is run '
                     'for each file and what it saves is compared with the saved result of the same name. Each file becomes its own test, '
                     'with its own page showing what differs.'),
        Field('checks', 'Checks', LINES, '', when = ('compare', ('exit', 'golden')),
              placeholder = 'smoke.imports | python -c "import sync"\nlint.compile | python -m compileall -q .',
              help = 'One check per line:  name | command. A name like smoke.imports puts the check in the group "smoke"; different groups '
                     'run at the same time on different workers. Commands run in the repository with its Python first on PATH.'),
        Field('cases', 'List of files', LINES, '', when = ('compare', ('files',)), placeholder = 'test/test_cases.csv\ntest/inputs/*.pdf',
              help = 'The files to test, one line each, as paths inside the repository. A line is either a CSV file (its first row is a '
                     'heading and its first column names the files, for example test/test_cases.csv) or a pattern such as test/inputs/*.pdf. '
                     'Each line is run separately, so two lines can run at the same time on different workers.'),
        Field('case_command', 'Command to run for each file', TEXT, '', when = ('compare', ('files',)),
              placeholder = 'python convert.py --list {list} --only {name}',
              help = 'Run once for every file in the list. Write {file} for its name (act1.pdf), {name} for the name without its type '
                     '(act1) and {list} for the CSV it came from (test_cases.csv). It must save its result in the folder below.'),
        Field('output_dir', 'Folder where the command saves its result', PATH, '', when = ('compare', ('files',)), placeholder = 'test/actual',
              help = 'Inside the repository. A result of the same name that is already there is removed before each run.'),
        Field('golden_dir', 'Folder of saved results', PATH, 'expected', when = ('compare', ('golden', 'files')),
              help = 'Inside the repository. For printed text: one <check name>.txt file for each check. For a list of files: the correct '
                     'results, found by name, so act1.html and act1.bluebell both belong to act1.pdf (act10.html does not).'),
        Field('match', 'Compare', CHOICE, 'text', when = ('compare', ('files',)),
              choices = (('text', 'the text (ignore blank space at the ends)'), ('bytes', 'every byte exactly'))),
        Field('cwd', 'Run in folder', PATH, '.', help = 'Folder inside the repository the commands run in.'),
        Field('expected_exit', 'Expected exit code', INT, 0),
        Field('timeout', 'Time limit (seconds)', INT, 1800, help = 'For each check, or for each file of a list.'),
    )

    @classmethod
    def check_options(cls, options, problems):
        found = {}
        inside = 'Use a folder inside the checkout (no leading / and no ..).'
        if options.get('compare') == 'files':
            lines = [l.strip() for l in (options.get('cases') or '').splitlines() if l.strip() and not l.strip().startswith('#')]
            if not lines:
                found['cases'] = 'This setting is required.'
            elif any(os.path.isabs(l) or '..' in l.split('/') for l in lines):
                found['cases'] = 'Use paths inside the checkout (no leading / and no ..).'
            command = options.get('case_command') or ''
            if not command:
                found['case_command'] = 'This setting is required.'
            elif '{file}' not in command and '{name}' not in command:
                found['case_command'] = 'Use {file} or {name} in it, or every file runs the same command.'
            if not options.get('output_dir'):
                found['output_dir'] = 'This setting is required.'
        elif not options.get('checks'):
            found['checks'] = 'This setting is required.'
        elif 'checks' not in problems:
            try:
                parse_checks(options['checks'])
            except ValueError as exc:
                found['checks'] = str(exc)
        for name in ('cwd', 'golden_dir', 'output_dir'):
            value = options.get(name) or ''
            if os.path.isabs(value) or '..' in value.split('/'):
                found[name] = inside
        if int(options.get('timeout') or 0) < 1 and 'timeout' not in problems:
            found['timeout'] = 'Must be at least 1.'
        return found

    def golden_path(self, entry):
        return os.path.join(self.tree, self.options['golden_dir'], '%s.txt' % entry['id'])

    def catalog(self):
        if self.options['compare'] == 'files':
            return self.catalog_of_cases()
        modules, tests = {}, []
        for name, command in parse_checks(self.options['checks']):
            module, _, short = name.partition('.')
            if not short:
                module, short = DEFAULT_MODULE, name
            modules.setdefault(module, {'class': '', 'source': ''})
            golden = self.options['compare'] == 'golden'
            tests.append({'id': name, 'module': module, 'name': short, 'doc': command,
                          'output': ('%s.txt' % name) if golden else None,
                          'has_expected': golden and os.path.exists(self.golden_path({'id': name}))})
        if not tests:
            raise RuntimeError('No checks are configured for this repository profile. Add them in the website.')
        return {'modules': modules, 'tests': tests}

    # ---- the files mode: each case of a list is a test -----------------------------------------------------------

    def case_lines(self):
        return [l.strip() for l in self.options['cases'].splitlines() if l.strip() and not l.strip().startswith('#')]

    def catalog_of_cases(self):
        modules, tests = {}, []
        golden = os.path.join(self.tree, self.options['golden_dir'])
        for line in self.case_lines():
            source = os.path.splitext(os.path.basename(line))[0] if line.lower().endswith('.csv') else (os.path.basename(os.path.dirname(line)) or line)
            module = filematch.safe_name(source, taken = modules, dots = False)
            modules[module] = {'class': '', 'source': line}
            names = set()
            for case, base in filematch.read_cases(line, self.tree):
                name = filematch.safe_name(base, taken = names)
                names.add(name)
                tests.append({'id': '%s.%s' % (module, name), 'module': module, 'name': name, 'doc': '%s, from %s' % (case, line),
                              'output': '%s.*' % base, 'has_expected': bool(filematch.files_of(golden, base)),
                              'case': case, 'base': base, 'source': line})
        if not tests:
            raise RuntimeError('No cases are configured for this repository profile. Add them in the website.')
        return {'modules': modules, 'tests': tests}

    def case_of(self, entry):
        """(case, base, source) of a test of the files mode; read from the catalog when the entry does not carry them."""
        if all(key in entry for key in ('case', 'base', 'source')):
            return entry['case'], entry['base'], entry['source']
        for test in self.catalog_of_cases()['tests']:
            if test['id'] == entry['id']:
                return test['case'], test['base'], test['source']
        raise RuntimeError('The case %s is no longer in the list' % entry['id'])

    def case_command(self, entry):
        case, base, source = self.case_of(entry)
        return filematch.fill(self.options['case_command'], case, base, source)

    def run_case(self, entry, scratch):
        case, base, source = self.case_of(entry)
        out_dir  = os.path.join(self.tree, self.options['output_dir'])
        gold_dir = os.path.join(self.tree, self.options['golden_dir'])
        how      = self.options['match']
        wanted   = self.options['expected_exit']
        # The expected files as they are now, before anything runs: a command that writes a missing baseline itself (and then
        # passes) must not be able to make a case without one pass.
        expected = filematch.read_all(gold_dir, filematch.files_of(gold_dir, base))
        os.makedirs(out_dir, exist_ok = True)
        filematch.clear(out_dir, base)                         # what is there afterwards was written by this run
        command = filematch.fill(self.options['case_command'], case, base, source)
        cwd     = os.path.join(self.tree, self.options['cwd'])
        printed = os.path.join(scratch, 'command-output')
        print('$ %s' % command)
        code, timed_out = run_streaming(command, cwd, self.process_env(), printed, self.options['timeout'], shell = True)
        if timed_out:
            return Outcome(ERROR, 'Timed out after %s seconds' % self.options['timeout'], actual = printed)
        actual = filematch.read_all(out_dir, filematch.files_of(out_dir, base))
        where  = os.path.relpath(out_dir, self.tree)
        if not actual:
            reason = 'The command wrote no file for %s in %s' % (base, where)
            if code != wanted:
                reason = 'Exited with code %s instead of %s, and wrote no file for %s in %s' % (code, wanted, base, where)
            if expected:
                reason += ' (expected: %s)' % ', '.join(sorted(expected))
            return Outcome(FAILED, reason, actual = printed)
        if not expected:
            return Outcome(NO_EXPECTED, 'No expected file for %s in %s; the command wrote %s' % (
                base, os.path.relpath(gold_dir, self.tree), ', '.join(sorted(actual))), actual = filematch.bundle(actual, os.path.join(scratch, 'actual')))
        result = filematch.compare(expected, actual, how)
        if not (result['differ'] or result['missing'] or result['extra']):
            if code != wanted:
                return Outcome(FAILED, 'The files match, but the command exited with code %s instead of %s' % (code, wanted), actual = printed)
            return Outcome(PASSED)
        expected_path, actual_path, diff, stats, hunks = filematch.explain(result, expected, actual, scratch, label = base)
        only_new = not (result['differ'] or result['missing'])
        outcome = Outcome(NO_EXPECTED if only_new else FAILED, filematch.describe(result), actual = actual_path, expected = expected_path)
        if diff:
            outcome.diff, outcome.stats, outcome.hunks = diff, stats, hunks
            outcome.reason += '. ' + diffing.describe_diff(stats, hunks)
        if code != wanted:
            outcome.reason += ' (the command also exited with code %s instead of %s)' % (code, wanted)
        return outcome

    def command_of(self, entry):
        for name, command in parse_checks(self.options['checks']):
            if name == entry['id']:
                return command
        raise RuntimeError('The check %s is no longer configured' % entry['id'])

    def run_test(self, session, entry, scratch):
        if self.options['compare'] == 'files':
            return self.run_case(entry, scratch)
        command = self.command_of(entry)
        actual  = os.path.join(scratch, 'actual')
        cwd     = os.path.join(self.tree, self.options['cwd'])
        print('$ %s' % command)
        code, timed_out = run_streaming(command, cwd, self.process_env(), actual, self.options['timeout'], shell = True)
        if timed_out:
            return Outcome(ERROR, 'Timed out after %s seconds' % self.options['timeout'], actual = actual)
        wanted = self.options['expected_exit']
        if code != wanted:
            return Outcome(FAILED, 'Exited with code %s instead of %s' % (code, wanted), actual = actual)
        if self.options['compare'] != 'golden':
            return Outcome(PASSED)
        return self.compare_golden(entry, actual, scratch)

    def compare_golden(self, entry, actual, scratch):
        expected = self.golden_path(entry)
        if not os.path.exists(expected):
            return Outcome(NO_EXPECTED, 'No golden file at %s; the check printed %s bytes' % (
                os.path.relpath(expected, self.tree), diffing.file_size(actual)), actual = actual)
        with open(expected, 'rb') as one, open(actual, 'rb') as two:
            if one.read() == two.read():
                return Outcome(PASSED, expected = expected)
        labels = ('expected/%s' % entry['id'], 'actual/%s' % entry['id'])
        text   = diffing.histogram_diff(expected, actual, labels, scratch)
        outcome = Outcome(FAILED, actual = actual, expected = expected)
        if text is None:
            outcome.reason = 'Output differs from the golden file (git could not make the diff)'
            return outcome
        outcome.diff, outcome.stats, outcome.hunks = diffing.analyze_failure(text, expected, [], None)
        outcome.reason = diffing.describe_diff(outcome.stats, outcome.hunks)
        return outcome

    def reproduce(self, entry):
        try:
            command = self.case_command(entry) if self.options['compare'] == 'files' else self.command_of(entry)
            return 'cd %s\n%s' % (self.options['cwd'], command)
        except RuntimeError:
            return None

    def baseline_note(self, entry):
        if self.options['compare'] == 'files':
            try:
                base = shlex.quote(self.case_of(entry)[1])
                return ('cd %s\n%s\ncp %s/%s[!A-Za-z0-9]* %s/' % (self.options['cwd'], self.case_command(entry),
                                                                  self.options['output_dir'], base, self.options['golden_dir']),
                        'Runs the case and copies the files it wrote into the expected folder. Review them before committing.')
            except RuntimeError:
                return None
        if self.options['compare'] != 'golden':
            return None
        folder = self.options['golden_dir']
        return ('cd %s\n%s > %s/%s.txt' % (self.options['cwd'], self.command_of(entry), folder, entry['id']),
                'Saves the current output as the golden file. Review it before committing.')
