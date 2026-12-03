from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory

from hub import repos as hub_repos
from hub.adapters import ADAPTERS
from hub.adapters.base import BOOL, CHOICE, INT, LINES
from ciweb.repos.models import Branch, RepoProfile


def option_name(kind, name):
    return 'opt_%s_%s' % (kind, name)


class RepoProfileForm(forms.ModelForm):
    """The repo profile. The settings of the test suite types come from `Adapter.fields`: a new type adds its own
    fields here without any change to this form."""

    class Meta:
        model  = RepoProfile
        fields = ['key', 'name', 'description', 'enabled', 'adapter', 'repo_dir', 'checkout_name', 'python', 'requirements_files', 'env_text',
                  'schedule', 'cron_hour', 'cron_minute', 'worker_count', 'worker_names',
                  'max_runs', 'max_shards', 'max_parallel', 'step_timeout', 'step_max_time']
        widgets = {'requirements_files': forms.Textarea(attrs = {'rows': 2, 'spellcheck': 'false', 'placeholder': 'requirements.txt'}),
                   'env_text': forms.Textarea(attrs = {'rows': 4, 'spellcheck': 'false', 'placeholder': 'DATADIR=/data/indianlaw'}),
                   'key': forms.TextInput(attrs = {'autocomplete': 'off'})}
        # Two switches decide whether a branch is tested by itself (this one for the repository, Every night for the branch), so
        # they must not both be called "Test automatically". The words here are what the page shows.
        labels = {'schedule': 'Run nightly tests for this repository', 'cron_hour': 'Default hour', 'cron_minute': 'Default minute'}
        help_texts = {
            'schedule': 'The main switch. Off: no branch is tested by itself (people can still run tests whenever they like). '
                        'On: the branches that have Every night switched on are tested by themselves, only when they have new commits.',
            'cron_hour': 'Cron syntax: 21, or 6,18, or */6.',
            'cron_minute': 'Cron syntax: 0, or 0,30.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['key'].disabled = bool(self.instance.pk)
        saved = (self.instance.options or {}) if self.instance.pk else {}
        for kind, cls in ADAPTERS.items():
            current = cls.with_defaults(saved if self.instance.adapter == kind else {})
            for f in cls.fields:
                name = option_name(kind, f.name)
                if f.kind == BOOL:
                    field = forms.BooleanField(required = False, label = f.label, help_text = f.help, initial = current[f.name])
                elif f.kind == CHOICE:
                    field = forms.ChoiceField(required = False, label = f.label, help_text = f.help, choices = f.choices, initial = current[f.name])
                elif f.kind == INT:
                    field = forms.CharField(required = False, label = f.label, help_text = f.help, initial = current[f.name])
                else:
                    widget = forms.Textarea(attrs = {'rows': 6, 'spellcheck': 'false'}) if f.kind == LINES else forms.TextInput()
                    if f.placeholder:
                        widget.attrs['placeholder'] = f.placeholder
                    field = forms.CharField(required = False, label = f.label, help_text = f.help, initial = current[f.name], widget = widget)
                if f.when:                                       # read by static/repos/when.js: shown only while that other setting has one of these values
                    field.when = '%s=%s' % (option_name(kind, f.when[0]), '|'.join(f.when[1]))
                self.fields[name] = field
        self.option_sections = []

    def sections(self):
        """The settings of each test suite type, for the template (it shows only the chosen type's)."""
        return [{'kind': kind, 'label': cls.label, 'summary': cls.summary, 'best_for': cls.best_for,
                 'fields': [self[option_name(kind, f.name)] for f in cls.fields]} for kind, cls in ADAPTERS.items()]

    def clean_worker_count(self):
        count = self.cleaned_data['worker_count']
        if not 1 <= count <= 40:
            raise forms.ValidationError('Use between 1 and 40 workers.')
        return count

    def clean_requirements_files(self):
        names = hub_repos.parse_requirements(self.cleaned_data['requirements_files'])
        for name in names:
            error = hub_repos.requirements_problem(name)
            if error:
                raise forms.ValidationError(error)
        return '\n'.join(names)

    def clean_env_text(self):
        text = self.cleaned_data['env_text']
        try:
            hub_repos.parse_env_lines(text)
        except ValueError as exc:
            raise forms.ValidationError(str(exc))
        return text

    def clean(self):
        data = super().clean()
        kind = data.get('adapter')
        if kind in ADAPTERS:
            raw = {f.name: data.get(option_name(kind, f.name)) for f in ADAPTERS[kind].fields}
            options, problems = ADAPTERS[kind].clean_options(raw)
            for name, message in problems.items():
                self.add_error(option_name(kind, name), message)
            data['options'] = options
        return data

    def save(self, commit = True):
        profile = super().save(commit = False)
        profile.options = self.cleaned_data.get('options', {})
        if commit:
            profile.save()
        return profile

    def cross_check(self, branches):
        """Problems that need the branches and the other profiles; added to the form. Returns True when there are none."""
        if self.errors:
            return False
        draft = self.save(commit = False)
        taken = set()
        for other in RepoProfile.objects.exclude(pk = draft.pk):
            taken.update(other.worker_list())
        config = draft.to_config(branches = branches)
        ok = True
        for name, message in hub_repos.validate(config, taken_workers = taken):
            ok = False
            self.add_error(name if name in self.fields else None, message)
        return ok


class BranchForm(forms.ModelForm):
    class Meta:
        model  = Branch
        fields = ['name', 'scheduled', 'cron_hour', 'cron_minute']
        widgets = {'name': forms.TextInput(attrs = {'placeholder': 'branch name, such as main', 'autocomplete': 'off'}),
                   'cron_hour': forms.TextInput(attrs = {'placeholder': 'default', 'autocomplete': 'off', 'size': 6}),
                   'cron_minute': forms.TextInput(attrs = {'placeholder': 'default', 'autocomplete': 'off', 'size': 6})}

    def has_changed(self):
        """A new row that nobody typed a name in is not a branch, whatever else is ticked in it. Without this, an empty row whose
        "Every night" box was unticked counted as an attempt to add a branch and the save failed with "This field is required"."""
        if self.is_bound and not self.instance.pk and not (self.data.get(self.add_prefix('name')) or '').strip():
            return False
        return super().has_changed()

    def _clean_cron(self, name, low, high):
        value = (self.cleaned_data.get(name) or '').strip()
        error = value and hub_repos.validate_cron(value, low, high)
        if error:
            raise forms.ValidationError(error)
        return value

    def clean_cron_hour(self):
        return self._clean_cron('cron_hour', 0, 23)

    def clean_cron_minute(self):
        return self._clean_cron('cron_minute', 0, 59)


class BaseBranchFormSet(BaseInlineFormSet):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # A repository that has branches shows them and nothing else: "Add another branch" adds a row when one is wanted, and an
        # always-present empty row on every visit is only in the way. A new repository, or one without branches, starts with one
        # empty row to type in. (Only matters for an unbound formset: a sent form brings its own number of rows.)
        if self.initial_form_count():
            self.extra = 0

    def kept(self):
        """The branches that will exist after saving: [Branch] built from the valid, not deleted forms."""
        found = []
        for form in self.forms:
            if not form.is_valid() or not form.cleaned_data or form.cleaned_data.get('DELETE'):
                continue
            if form.cleaned_data.get('name'):
                found.append(Branch(name = form.cleaned_data['name'], scheduled = form.cleaned_data.get('scheduled', False),
                                    cron_hour = form.cleaned_data.get('cron_hour', ''), cron_minute = form.cleaned_data.get('cron_minute', '')))
        return found


BranchFormSet = inlineformset_factory(RepoProfile, Branch, form = BranchForm, formset = BaseBranchFormSet,
                                      extra = 1, can_delete = True)


STEPS = {'code': '1 Code', 'tests': '2 Tests', 'branches': '3 Branches', 'workers': '4 Workers'}
CODE_FIELDS = {'key', 'name', 'description', 'enabled', 'repo_dir', 'checkout_name', 'python', 'requirements_files', 'env_text'}
BRANCH_FIELDS = {'schedule', 'cron_hour', 'cron_minute'}
WORKER_FIELDS = {'worker_count', 'worker_names', 'max_runs', 'max_shards', 'max_parallel', 'step_timeout', 'step_max_time'}


def step_of(field):
    """Which of the four steps of the form a setting is in."""
    if field in CODE_FIELDS:
        return 'code'
    if field == 'adapter' or field.startswith('opt_'):
        return 'tests'
    if field in BRANCH_FIELDS or field.startswith('branch-'):
        return 'branches'
    if field in WORKER_FIELDS:
        return 'workers'
    return 'code'


def error_summary(form, formset):
    """Everything that stopped a save, in page order, for the box at the top of the form: [{label, message, anchor, step,
    step_name}]. The errors sit beside their fields, which can be far from the Save button and out of sight; this lists them in
    one place with a link to each."""
    items = []

    def add(label, messages, anchor, step):
        items.append({'label': label, 'message': ' '.join(messages), 'anchor': anchor, 'step': step, 'step_name': STEPS[step]})

    for name, messages in form.errors.items():
        if name == '__all__':
            add('The settings together', messages, 'repo-form', 'code')
        else:
            add(form.fields[name].label or name, messages, form[name].id_for_label, step_of(name))
    for position, errors in enumerate(formset.errors):
        for name, messages in errors.items():
            bound = formset.forms[position][name] if name in formset.forms[position].fields else None
            add('Branch %d, %s' % (position + 1, (bound.label if bound else name).lower()), messages,
                bound.id_for_label if bound else 'branch-rows', 'branches')
    for messages in formset.non_form_errors():
        add('Branches', [messages], 'branch-rows', 'branches')
    order = list(STEPS)
    return sorted(items, key = lambda item: order.index(item['step']))                    # the order of the page, each step's own order kept
