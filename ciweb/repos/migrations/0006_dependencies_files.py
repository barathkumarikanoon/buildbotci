from django.db import migrations, models

HELP = ('Optional. The paths of pip requirements files inside the repository, one on each line, for example requirements.txt and deploy/requirements.txt. '
        'At the start of every run (and on every worker before its tests) pip install -r is run on them, from the checkout being tested, with the Python of this repository. '
        'Empty: nothing is installed.')


class Migration(migrations.Migration):
    """The dependencies file became a list of files: the column is renamed and widened to text (a single name stays as it was)."""
    dependencies = [('repos', '0005_dependencies_file')]
    operations = [
        migrations.RenameField('repoprofile', 'requirements_file', 'requirements_files'),
        migrations.AlterField('repoprofile', 'requirements_files',
                              models.TextField(blank = True, verbose_name = 'Dependencies files', help_text = HELP)),
    ]
