import os
import tempfile
import unittest

from hub.adapters import filematch


class ClaimsTest(unittest.TestCase):
    """Which files belong to a case: its base name, then nothing or a character that is not a letter or a digit."""

    def test_a_file_belongs_to_the_case_whatever_its_file_type(self):
        for name in ('act1.html', 'act1.bluebell', 'act1.pdf', 'act1', 'act1.tar.gz'):
            self.assertTrue(filematch.claims('act1', name), name)

    def test_variants_of_the_case_belong_to_it(self):
        for name in ('act1_scanned.html', 'act1-scanned.html', 'act1_scanned_op-tesseract.html', 'act1 (copy).html', 'act1:p3.bluebell'):
            self.assertTrue(filematch.claims('act1', name), name)

    def test_another_case_whose_name_starts_the_same_does_not(self):
        for name in ('act10.html', 'act1b.html', 'act.html', 'xact1.html', 'ac.html'):
            self.assertFalse(filematch.claims('act1', name), name)

    def test_only_the_last_file_type_is_ignored(self):
        self.assertTrue(filematch.claims('a.b', 'a.b.html'))
        self.assertTrue(filematch.claims('a', 'a.b.html'))                 # "a" then "." : a variant of a
        self.assertFalse(filematch.claims('a.b', 'a.html'))


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = self.tmp.name
        for name, content in (('act1.html', 'a'), ('act1.bluebell', 'b'), ('act1_scanned.html', 's'), ('act10.html', 'x'), ('other.html', 'o')):
            with open(os.path.join(self.folder, name), 'w') as handle:
                handle.write(content)
        os.mkdir(os.path.join(self.folder, 'act1.d'))                      # a folder is not a file of the case

    def test_the_files_of_a_case_are_found_in_order(self):
        self.assertEqual(filematch.files_of(self.folder, 'act1'), ['act1.bluebell', 'act1.html', 'act1_scanned.html'])

    def test_a_folder_that_is_not_there_has_no_files(self):
        self.assertEqual(filematch.files_of(os.path.join(self.folder, 'nope'), 'act1'), [])

    def test_the_files_are_read_as_bytes(self):
        self.assertEqual(filematch.read_all(self.folder, ['act1.html', 'act1.bluebell']), {'act1.html': b'a', 'act1.bluebell': b'b'})

    def test_clearing_removes_the_files_of_the_case_and_nothing_else(self):
        filematch.clear(self.folder, 'act1')
        self.assertEqual(sorted(n for n in os.listdir(self.folder) if os.path.isfile(os.path.join(self.folder, n))), ['act10.html', 'other.html'])
        self.assertTrue(os.path.isdir(os.path.join(self.folder, 'act1.d')))
        filematch.clear(os.path.join(self.folder, 'nope'), 'act1')           # and a missing folder is fine


class CasesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tree = self.tmp.name

    def write(self, name, text, mode = 'w'):
        path = os.path.join(self.tree, name)
        os.makedirs(os.path.dirname(path), exist_ok = True)
        with open(path, mode, **({} if 'b' in mode else {'encoding': 'utf-8'})) as handle:
            handle.write(text)
        return path

    def test_the_first_column_names_the_cases_and_the_header_is_skipped(self):
        path = self.write('cases.csv', 'filename,kind\nact1.pdf,acts\nsebi1.pdf,sebi\n')
        self.assertEqual(filematch.read_csv_cases(path), [('act1.pdf', 'act1'), ('sebi1.pdf', 'sebi1')])

    def test_blank_rows_comments_and_the_marks_of_a_spreadsheet_are_skipped(self):
        path = self.write('cases.csv', b'\xef\xbb\xbffilename,kind\n\n# not a case,x\n,empty\n  act1.pdf  ,acts\n'.decode('utf-8'))
        self.assertEqual(filematch.read_csv_cases(path), [('act1.pdf', 'act1')])

    def test_a_name_that_several_rows_use_is_one_case(self):
        path = self.write('cases.csv', 'filename,scanned\nact1.pdf,false\nact1.pdf,true\nother.pdf,false\n')
        self.assertEqual([base for _, base in filematch.read_csv_cases(path)], ['act1', 'other'])

    def test_a_folder_in_the_name_is_dropped(self):
        path = self.write('cases.csv', 'filename\nsub/dir/act1.pdf\n')
        self.assertEqual(filematch.read_csv_cases(path), [('act1.pdf', 'act1')])

    def test_a_pattern_lists_the_files_it_matches(self):
        for name in ('in/b.pdf', 'in/a.pdf', 'in/c.txt'):
            self.write(name, 'x')
        os.makedirs(os.path.join(self.tree, 'in', 'd.pdf'))                 # a folder is not a case
        self.assertEqual(filematch.glob_cases('in/*.pdf', self.tree), [('a.pdf', 'a'), ('b.pdf', 'b')])

    def test_a_line_is_a_csv_when_it_ends_in_csv_and_a_pattern_otherwise(self):
        self.write('cases.CSV', 'filename\nact1.pdf\n')
        self.write('in/x.pdf', 'x')
        self.assertEqual(filematch.read_cases('cases.CSV', self.tree), [('act1.pdf', 'act1')])
        self.assertEqual(filematch.read_cases('in/*.pdf', self.tree), [('x.pdf', 'x')])

    def test_a_missing_or_empty_list_says_which_one(self):
        self.write('empty.csv', 'filename\n')
        with self.assertRaisesRegex(RuntimeError, 'nope.csv is not in this checkout'):
            filematch.read_cases('nope.csv', self.tree)
        with self.assertRaisesRegex(RuntimeError, 'empty.csv has no case in it'):
            filematch.read_cases('empty.csv', self.tree)
        with self.assertRaisesRegex(RuntimeError, 'in/\\*.pdf has no case in it'):
            filematch.read_cases('in/*.pdf', self.tree)

    def test_a_name_is_made_safe_and_different_from_the_others(self):
        self.assertEqual(filematch.safe_name('my file (1)'), 'my_file_1')
        self.assertEqual(filematch.safe_name('act1', taken = {'act1'}), 'act1-2')
        self.assertEqual(filematch.safe_name('act1', taken = {'act1', 'act1-2'}), 'act1-3')
        self.assertEqual(filematch.safe_name('test.cases', dots = False), 'test_cases')     # a module name has no dot
        self.assertEqual(filematch.safe_name('???'), 'case')


class FillTest(unittest.TestCase):
    def test_each_placeholder_is_replaced(self):
        self.assertEqual(filematch.fill('run {list} {file} {name}', 'act1.pdf', 'act1', 'test/cases.csv'), 'run cases.csv act1.pdf act1')

    def test_a_pattern_is_given_as_it_was_written(self):
        self.assertEqual(filematch.fill('run {list}', 'a.pdf', 'a', 'in/*.pdf'), "run 'in/*.pdf'")

    def test_a_name_from_a_file_cannot_add_a_command(self):
        command = filematch.fill('convert {file} {name}', 'x; touch HACKED.pdf', 'x; touch HACKED', 'cases.csv')
        self.assertEqual(command, "convert 'x; touch HACKED.pdf' 'x; touch HACKED'")

    def test_braces_that_are_not_placeholders_are_left_alone(self):
        self.assertEqual(filematch.fill("awk '{print $1}' {name}", 'a.pdf', 'a', 'c.csv'), "awk '{print $1}' a")


class CompareTest(unittest.TestCase):
    def test_text_ignores_blank_space_at_the_start_and_the_end_only(self):
        self.assertTrue(filematch.same(b'<p>x</p>\n', b'\n<p>x</p>  '))
        self.assertFalse(filematch.same(b'<p>x</p>', b'<p> x</p>'))
        self.assertFalse(filematch.same(b'a\nb', b'a\n\nb'))

    def test_bytes_ignores_nothing(self):
        self.assertFalse(filematch.same(b'x\n', b'x', filematch.BYTES))
        self.assertTrue(filematch.same(b'x', b'x', filematch.BYTES))

    def test_a_file_that_is_not_text_is_compared_byte_for_byte(self):
        self.assertTrue(filematch.same(b'\xff\xfe\x00', b'\xff\xfe\x00'))
        self.assertFalse(filematch.same(b'\xff\xfe\x00', b'\xff\xfe\x00 '))

    def test_files_are_matched_by_name_into_four_kinds(self):
        result = filematch.compare({'a.html': b'1', 'b.html': b'2', 'c.html': b'3'}, {'a.html': b'1', 'b.html': b'X', 'd.html': b'4'})
        self.assertEqual(result, {'equal': ['a.html'], 'differ': ['b.html'], 'missing': ['c.html'], 'extra': ['d.html']})

    def test_the_description_names_each_file(self):
        text = filematch.describe({'equal': ['a', 'b'], 'differ': ['c'], 'missing': ['d', 'e'], 'extra': ['f']})
        self.assertEqual(text, 'c differs from the expected file; d, e were expected but not written; f was written but has no expected file; 2 files match')

    def test_the_description_is_in_the_plural_when_it_should_be(self):
        self.assertIn('c, d differ from the expected files', filematch.describe({'equal': [], 'differ': ['c', 'd'], 'missing': [], 'extra': []}))
        self.assertIn('1 file matches', filematch.describe({'equal': ['a'], 'differ': ['c'], 'missing': [], 'extra': []}))


class ExplainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_one_file_that_differs_is_compared_as_it_is(self):
        expected, actual = {'a.html': b'one\ntwo\nthree\n'}, {'a.html': b'one\nTWO\nthree\n'}
        result = filematch.compare(expected, actual)
        exp_path, act_path, diff, stats, hunks = filematch.explain(result, expected, actual, self.tmp.name, 'a')
        with open(exp_path, 'rb') as one, open(act_path, 'rb') as two:
            self.assertEqual((one.read(), two.read()), (expected['a.html'], actual['a.html']))
        self.assertIn('--- expected/a.html', diff)
        self.assertIn('+TWO', diff)
        self.assertEqual((stats['hunks'], stats['added'], stats['removed']), (1, 1, 1))

    def test_several_files_are_shown_one_after_the_other_and_equal_ones_are_left_out(self):
        expected = {'a.html': b'1\n', 'b.html': b'2\n', 'c.html': b'3\n'}
        actual   = {'a.html': b'1\n', 'b.html': b'X\n', 'd.html': b'4\n'}
        exp_path, act_path, diff, stats, hunks = filematch.explain(filematch.compare(expected, actual), expected, actual, self.tmp.name, 'case')
        with open(exp_path) as one:
            text = one.read()
        self.assertIn('=== b.html ===\n2\n', text)
        self.assertIn('=== c.html ===\n3\n', text)
        self.assertIn('=== d.html ===\n(no such file)\n', text)
        self.assertNotIn('a.html', text)
        self.assertIn('--- expected/case', diff)
        self.assertIn('+X', diff)

    def test_what_a_command_wrote_without_an_expected_file_is_laid_out_for_reading(self):
        path = os.path.join(self.tmp.name, 'actual')
        filematch.bundle({'a.html': b'<p>a</p>'}, path)
        with open(path, 'rb') as handle:
            self.assertEqual(handle.read(), b'<p>a</p>')
        filematch.bundle({'a.html': b'A\n', 'b.bluebell': b'B\n'}, path)
        with open(path) as handle:
            self.assertEqual(handle.read(), '=== a.html ===\nA\n\n=== b.bluebell ===\nB\n\n')


if __name__ == '__main__':
    unittest.main()
