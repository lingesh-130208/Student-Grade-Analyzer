# Student Grade Analyzer — Python

A beginner-friendly, menu-driven Python application created for **Codomax Digital Solutions — Module 01, Week 1**.

## Features

- Enter marks for five subjects for multiple students.
- Validate marks so only whole numbers from 0 to 100 are accepted.
- Calculate each student's total and average.
- Assign grades using clear grade boundaries.
- Determine pass/fail status (a student must score at least 35 in every subject to pass).
- Display individual performance reports and a class summary with the class average and top performer.

## Concepts demonstrated

| Python concept | How it is used |
|---|---|
| Variables and data types | Names, marks, totals, averages and menu choices |
| Conditionals | Input validation, grade assignment and pass/fail decisions |
| Loops | Menu repetition, subject input and report generation |
| Functions | Separate functions for input, calculations and reports |
| Lists | Store multiple student records and class averages |
| Dictionaries | Store each student's name and subject-wise marks |

## Requirements

- Python 3.10 or newer
- No third-party packages are required

## Run the application

1. Clone or download this repository.
2. Open a terminal in this project folder.
3. Run:

```bash
python main.py
```

On Windows, `py main.py` also works if the Python launcher is installed.

## Run the tests

```bash
python -m unittest discover -s tests -v
```

## Grading policy used in this project

| Average | Grade |
|---:|:---:|
| 90–100 | A+ |
| 80–89.99 | A |
| 70–79.99 | B |
| 60–69.99 | C |
| 50–59.99 | D |
| Below 50 | F |

A student passes only when every subject mark is at least **35**. These are the project's demonstration rules; an institution may use a different grading policy.

## Example workflow

1. Select **1 — Add student marks**.
2. Enter a student's name and marks for all five subjects.
3. Repeat to add more students.
4. Select **2** to view individual reports or **3** to view the class summary.
5. Select **4** to exit.

## Project structure

```text
week-1-student-grade-analyzer/
├── main.py
├── README.md
└── tests/
    └── test_main.py
```

## Author

Lingesh S
