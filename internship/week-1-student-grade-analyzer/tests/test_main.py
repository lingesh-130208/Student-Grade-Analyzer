import unittest

from main import (
    calculate_average,
    calculate_grade,
    calculate_total,
    get_result,
)


class GradeAnalyzerTests(unittest.TestCase):
    def setUp(self):
        self.marks = {
            "Mathematics": 95,
            "English": 85,
            "Science": 75,
            "Computer Science": 90,
            "Social Studies": 80,
        }

    def test_total_marks(self):
        self.assertEqual(calculate_total(self.marks), 425)

    def test_average_marks(self):
        self.assertEqual(calculate_average(self.marks), 85.0)

    def test_empty_marks_average_is_zero(self):
        self.assertEqual(calculate_average({}), 0.0)

    def test_grade_boundaries(self):
        cases = [(95, "A+"), (85, "A"), (75, "B"), (65, "C"), (55, "D"), (40, "F")]
        for average, expected in cases:
            with self.subTest(average=average):
                self.assertEqual(calculate_grade(average), expected)

    def test_pass_when_all_subjects_meet_pass_mark(self):
        self.assertEqual(get_result(self.marks), "PASS")

    def test_fail_when_one_subject_is_below_pass_mark(self):
        marks = dict(self.marks, English=30)
        self.assertEqual(get_result(marks), "FAIL")

    def test_empty_marks_fail_safely(self):
        self.assertEqual(get_result({}), "FAIL")


if __name__ == "__main__":
    unittest.main()
