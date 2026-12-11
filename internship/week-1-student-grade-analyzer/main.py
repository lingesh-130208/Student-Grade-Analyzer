"""Student Grade Analyzer - Codomax Digital Solutions, Module 01 Week 1."""

SUBJECTS = ["Mathematics", "English", "Science", "Computer Science", "Social Studies"]
PASS_MARK = 35
MAX_MARK = 100


def get_valid_mark(subject):
    """Read one mark and keep asking until it is an integer from 0 to 100."""
    while True:
        try:
            mark = int(input(f"Enter marks for {subject} (0-100): "))
            if 0 <= mark <= MAX_MARK:
                return mark
            print("Please enter a mark between 0 and 100.")
        except ValueError:
            print("Invalid input. Please enter a whole number.")


def calculate_total(marks):
    """Return the sum of all subject marks."""
    return sum(marks.values())


def calculate_average(marks):
    """Return the average mark, or zero when no marks are available."""
    if not marks:
        return 0.0
    return calculate_total(marks) / len(marks)


def calculate_grade(average):
    """Convert an average mark into a letter grade."""
    if average >= 90:
        return "A+"
    if average >= 80:
        return "A"
    if average >= 70:
        return "B"
    if average >= 60:
        return "C"
    if average >= 50:
        return "D"
    return "F"


def get_result(marks):
    """A student passes only if every subject reaches the pass mark."""
    if marks and all(mark >= PASS_MARK for mark in marks.values()):
        return "PASS"
    return "FAIL"


def collect_student():
    """Collect one student's name and subject marks into a dictionary."""
    name = input("Enter student name: ").strip()
    while not name:
        print("Name cannot be empty.")
        name = input("Enter student name: ").strip()

    marks = {}
    print("\nEnter marks for each subject:")
    for subject in SUBJECTS:
        marks[subject] = get_valid_mark(subject)

    return {"name": name, "marks": marks}


def display_student_report(student):
    """Display a readable report for one student."""
    marks = student["marks"]
    total = calculate_total(marks)
    average = calculate_average(marks)
    grade = calculate_grade(average)
    result = get_result(marks)

    print("\n" + "=" * 44)
    print(f"STUDENT PERFORMANCE REPORT: {student['name']}")
    print("=" * 44)
    for subject, mark in marks.items():
        status = "Pass" if mark >= PASS_MARK else "Fail"
        print(f"{subject:<22} {mark:>3}/100  {status}")
    print("-" * 44)
    print(f"Total marks : {total}/{len(marks) * MAX_MARK}")
    print(f"Average     : {average:.2f}%")
    print(f"Grade       : {grade}")
    print(f"Result      : {result}")
    print("=" * 44)


def display_class_summary(students):
    """Display class statistics and identify the highest average."""
    if not students:
        print("No student records are available yet.")
        return

    averages = [calculate_average(student["marks"]) for student in students]
    topper_index = averages.index(max(averages))
    passed = sum(1 for student in students if get_result(student["marks"]) == "PASS")

    print("\n" + "=" * 44)
    print("CLASS PERFORMANCE SUMMARY")
    print("=" * 44)
    print(f"Students recorded : {len(students)}")
    print(f"Class average     : {sum(averages) / len(averages):.2f}%")
    print(f"Students passed   : {passed}")
    print(f"Students failed   : {len(students) - passed}")
    print(f"Top performer     : {students[topper_index]['name']} ({averages[topper_index]:.2f}%)")
    print("=" * 44)


def main():
    """Run the menu-driven Student Grade Analyzer application."""
    students = []  # A list stores all student dictionaries.

    print("\nWELCOME TO STUDENT GRADE ANALYZER")
    while True:
        print("\n1. Add student marks")
        print("2. View all student reports")
        print("3. View class summary")
        print("4. Exit")

        choice = input("Choose an option (1-4): ").strip()
        if choice == "1":
            student = collect_student()
            students.append(student)
            print(f"\nRecord added successfully for {student['name']}.")
        elif choice == "2":
            if not students:
                print("No student records found. Add a student first.")
            else:
                for student in students:
                    display_student_report(student)
        elif choice == "3":
            display_class_summary(students)
        elif choice == "4":
            print("Thank you for using Student Grade Analyzer. Goodbye!")
            break
        else:
            print("Invalid choice. Please select 1, 2, 3, or 4.")


if __name__ == "__main__":
    main()
