"""Module tests, the type for a suite whose tests are listed by modules in the repository's own code (the Indian Kanoon
regression framework): every test writes an output file that is compared with a committed expected file.

The contract with the repository (its `regressions/regression.py`) is described in CLAUDE.md. The tests run inside the
runner process, in the Python environment of the repo profile, so this adapter imports the application code itself.
"""
import hashlib
import inspect
import os
import sys
import traceback

from hub import diffing, diffparse, dotenv_merge, selection
from hub.adapters import filematch
from hub.adapters.base import Adapter, Field, LINES, Outcome, PATH, TEXT, Session
from hub.store import FAILED, PASSED

CI_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class OutputComparisonSession(Session):
    def __init__(self, regression, storage, srcs, error = None):
        self.regression = regression
        self.storage    = storage
        self.srcs       = srcs
        self.error      = error
        self.objects    = {}
        self.failed     = {}

    def get_obj(self, module):
        if self.error:
            raise self.error
        if module in self.failed:
            raise self.failed[module]
        if module not in self.objects:
            try:
                self.objects[module] = self.regression.load_regress_objs(self.storage, self.srcs, [module])[module]
            except Exception as exc:
                self.failed[module] = exc
                raise
        return self.objects[module]


class OutputComparisonAdapter(Adapter):
    kind        = 'comparison'
    label       = 'Module tests'
    best_for    = 'Repositories whose tests are listed by modules in their own code, such as the Indian Kanoon regression framework.'
    summary     = ('The repository lists its tests by module, and each test writes an output that is compared with a stored expected file; any '
                   'difference is shown line by line. For repositories that use the Indian Kanoon regression framework (tests listed by '
                   'regressions/regression.py, expected files in regressions/expected/). If an expected file is not found under its exact '
                   'name, the one file with the same name and another file type is used (header.out finds header.txt).')
    result_kind = 'diff'
    fields = (
        Field('env_profile', 'Environment profile', TEXT, 'local',
              help = 'Optional. The application profile the tests run with (the -P option of regression.py), for example local. '
                     'Empty means local.'),
        Field('profile_file', 'Machine settings file', PATH, '',
              help = 'Optional, on each worker: a private file with only the settings that differ on that machine, for example '
                     'DATADIR=/home/you/indianlaw_data. It is merged into .env.<profile> of each checkout; every other setting is kept. '
                     'Fill in the settings below as well and the file is created from them, or, when it already exists, you are asked '
                     'before they are added to it.',
              placeholder = '$HOME/.buildbotci/private/indianlaw.env'),
        Field('profile_contents', 'Settings to save in that file', LINES, '',
              help = 'Optional, one NAME=value per line. A new file is created with them. In a file that exists, a setting with the '
                     'same name is changed and the others are added; no other line is touched. Leave it empty to use a file you made yourself.',
              placeholder = 'DATADIR=/home/you/indianlaw_data'),
        Field('loglevel', 'Log level', TEXT, 'info', help = 'Level of the application logging inside the tests.'),
    )

    @classmethod
    def has_prepare(cls, options):
        return bool((options or {}).get('profile_file'))

    @classmethod
    def check_options(cls, options, problems):
        found = {}
        contents = options.get('profile_contents') or ''
        if contents and not options.get('profile_file'):
            found['profile_file'] = 'Enter the path of the file the settings are saved in.'
        bad = dotenv_merge.invalid_lines(contents)
        if bad:
            found['profile_contents'] = 'Write each line as NAME=value (check line %s).' % ', '.join(str(n) for n in bad[:5])
        return found

    @classmethod
    def file_plan(cls, options):
        path, contents = (options or {}).get('profile_file'), (options or {}).get('profile_contents')
        if not path or not contents:
            return None
        path = os.path.expanduser(os.path.expandvars(path))
        plan = {'path': path, 'exists': os.path.isfile(path), 'changes': [], 'problem': None,
                'fingerprint': hashlib.sha256(contents.encode('utf8')).hexdigest()[:12]}
        if os.path.exists(path) and not plan['exists']:
            plan['problem'] = '%s exists but is not a file.' % path
        elif plan['exists']:
            try:
                with open(path, 'r', encoding = 'utf8') as handle:
                    plan['changes'] = dotenv_merge.merge(handle.read(), contents)[1]
            except OSError as exc:
                plan['problem'] = '%s cannot be read: %s.' % (path, exc.strerror or exc)
        return plan

    # ---- the checkout ---------------------------------------------------------------------------------------

    def activate(self):
        regressions = os.path.join(self.tree, 'regressions')
        wanted = [CI_DIR, regressions, os.path.join(self.tree, 'website'), self.tree, os.path.dirname(self.tree)]
        sys.path[:] = wanted + [p for p in sys.path if p not in wanted]
        os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'pylaw.settings')
        os.environ['OMP_NUM_THREADS'] = '1'
        os.chdir(regressions)

    def prepare_checkout(self):
        source = os.path.expanduser(os.path.expandvars(self.options['profile_file']))
        saved  = ''
        if self.options['profile_contents']:
            what, names = dotenv_merge.save(source, self.options['profile_contents'])
            if what != 'unchanged':
                saved = '%s %s (%s); ' % (source, what, ', '.join(names))
        if not os.path.isfile(source):
            raise SystemExit('Settings file not found: %s' % source)
        target = os.path.join(self.tree, '.env.%s' % self.options['env_profile'])
        existing = ''
        if os.path.exists(target):
            with open(target, 'r', encoding = 'utf8') as handle:
                existing = handle.read()
        with open(source, 'r', encoding = 'utf8') as handle:
            merged, applied = dotenv_merge.merge(existing, handle.read())
        with open(target, 'w', encoding = 'utf8') as handle:
            handle.write(merged)
        return saved + 'settings: %d from %s applied to .env.%s%s' % (
            len(applied), source, self.options['env_profile'], (': ' + ', '.join(applied)) if applied else ' (nothing needed changing)')

    def import_regression(self):
        import regression
        return regression

    # ---- expected files --------------------------------------------------------------------------------------

    def expected_file(self, output):
        """The expected file of a test that writes `output`: that exact name in `expected/`, or, when there is none, the one file there
        whose name without its file type is the base name of `output` (`header.out` finds `header.txt`). Never a guess between two: when
        several have the base name, the exact name is kept and the test reports the file as missing. Returns the path."""
        exact = os.path.join('expected', output)
        if os.path.exists(exact):
            return exact
        base  = os.path.splitext(output)[0]
        found = [n for n in filematch.files_of('expected', base) if os.path.splitext(n)[0] == base]
        return os.path.join('expected', found[0]) if len(found) == 1 else exact

    # ---- catalog ---------------------------------------------------------------------------------------------

    def catalog(self):
        regression = self.import_regression()
        if not hasattr(regression, 'MODULES'):
            raise RuntimeError('This branch has no regression.MODULES in regressions/regression.py, so its tests cannot be listed. '
                               'The regression.py change has not been merged into it yet.')
        tests, modules = [], {}
        for name, (cls, _) in regression.MODULES.items():
            modules[name] = {'class': cls.__name__, 'source': os.path.relpath(inspect.getsourcefile(cls), self.tree)}
            for tname in regression.get_class_tests(cls):
                func   = getattr(cls, tname)
                takes  = 'outhandle' in inspect.signature(func).parameters
                output = regression.output_filename(tname) if takes else None
                doc    = (inspect.getdoc(func) or '').split('\n')[0]
                tests.append({'id': '%s.%s' % (name, tname), 'module': name, 'name': tname, 'output': output, 'doc': doc,
                              'has_expected': bool(output) and os.path.exists(self.expected_file(output))})
        return {'modules': modules, 'tests': tests}

    # ---- running ---------------------------------------------------------------------------------------------

    def load_environment(self):
        regression = self.import_regression()
        from indianlaw.setup.data_srcs import DataSrcFactory
        from indianlaw.utils import commonfuncs as utilscommon
        from indianlaw.storage_manager import StorageManager

        utilscommon.setup_logging(self.options['loglevel'])
        storage = StorageManager(self.options['env_profile'])
        srcs    = DataSrcFactory(storage.get_datadir()).get_all_srcs([])
        return regression, storage, srcs

    def open(self):
        try:
            regression, storage, srcs = self.load_environment()
            return OutputComparisonSession(regression, storage, srcs)
        except Exception as exc:
            traceback.print_exc()
            return OutputComparisonSession(self.import_regression(), None, [], error = exc)

    def impact_map_path(self):
        return os.path.join(CI_DIR, 'hub', 'impact_map.json')

    def diff_rules(self):
        impact = selection.load_impact_map(self.impact_map_path())
        return diffparse.compile_markers(impact.get('context_markers', [])), diffparse.compile_formats(impact.get('record_formats', []))

    def run_test(self, session, entry, scratch):
        regression = session.regression
        obj = session.get_obj(entry['module'])
        if '__initialize__' in dir(obj):
            obj.__initialize__()
        method = getattr(obj, entry['name'])

        if not entry['output']:
            retval = method()
            if retval:
                return Outcome(PASSED)
            return Outcome(FAILED, 'Test returned %r (falsy) instead of a truthy value' % (retval,))

        actual   = os.path.join(scratch, 'actual')
        expected = self.expected_file(entry['output'])
        labels   = ('expected/%s' % os.path.basename(expected), 'actual/%s' % entry['output'])
        with open(actual, 'w', encoding = 'utf8', newline = '') as outhandle:
            method(outhandle)
        status, difftext = regression.compare_files(expected, actual, labels = labels)
        outcome = Outcome(status, actual = actual, expected = expected)
        if status == regression.FAILED:
            markers, formats = self.diff_rules()
            git_diff = diffing.histogram_diff(expected, actual, labels, scratch)
            if git_diff is None:
                print('note: git diff --histogram could not be used; diff.txt is the plain diff -u')
            outcome.diff, outcome.stats, outcome.hunks = diffing.analyze_failure(
                git_diff or difftext, expected, markers, diffparse.rule_for(entry['output'], formats))
            outcome.reason = diffing.describe_diff(outcome.stats, outcome.hunks)
        elif status == regression.NO_EXPECTED:
            outcome.reason = 'No expected file at regressions/expected/%s; the test produced %s bytes of output' % (
                entry['output'], diffing.file_size(actual))
        return outcome

    def reproduce(self, entry):
        env = self.options['env_profile']
        return 'cd regressions\npython regression.py -P %s -m %s -t %s' % (env, entry['module'], entry['name'])

    def baseline_note(self, entry):
        env = self.options['env_profile']
        return ('cd regressions\npython regression.py -P %s -m %s -t %s -p' % (env, entry['module'], entry['name']),
                'Writes regressions/expected/%s from the current output. Review it before committing.' % entry.get('output'))
