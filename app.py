from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash
)
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import pandas as pd
import os
import sqlite3
from io import BytesIO

app = Flask(__name__)
app.secret_key = os.environ.get(
    "SECRET_KEY",
    "change-this-development-secret-key-before-deployment"
)

FILE_NAME = "student_data_v2.csv"
DATABASE = "users.db"

REQUIRED_COLUMNS = [
    "Student ID", "Concept", "Learning Method", "Study Time",
    "Confidence", "Immediate Score", "Delayed Score"
]
ALLOWED_CONCEPTS = ["DBMS", "Python", "C Language", "C++", "Java", "AIML"]
ALLOWED_METHODS = [
    "Notes", "Video Learning", "Practice/Quiz", "AI-Assisted Learning"
]
ALL_COLUMNS = REQUIRED_COLUMNS + ["Retention", "Score Difference"]


# -------------------- DATABASE / AUTHENTICATION --------------------

def get_db_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database():
    with get_db_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT NOT NULL UNIQUE,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL
            )
        """)
        connection.commit()


initialize_database()


def login_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if "student_id" not in session:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return route_function(*args, **kwargs)
    return wrapper


def read_student_data():
    """Read the existing CSV safely and return a consistent dataframe."""
    if not os.path.exists(FILE_NAME) or os.path.getsize(FILE_NAME) == 0:
        return pd.DataFrame(columns=ALL_COLUMNS)

    try:
        data = pd.read_csv(FILE_NAME)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=ALL_COLUMNS)

    for column in ALL_COLUMNS:
        if column not in data.columns:
            data[column] = 0 if column in [
                "Study Time", "Confidence", "Immediate Score",
                "Delayed Score", "Retention", "Score Difference"
            ] else ""

    return data[ALL_COLUMNS]


def calculate_derived_columns(data):
    data = data.copy()
    data["Retention"] = data.apply(
        lambda row: round(
            (float(row["Delayed Score"]) / float(row["Immediate Score"])) * 100, 2
        ) if float(row["Immediate Score"]) > 0 else 0,
        axis=1
    )
    data["Score Difference"] = (
        data["Delayed Score"].astype(float)
        - data["Immediate Score"].astype(float)
    ).round(2)
    return data


# REGISTER
@app.route("/register", methods=["GET", "POST"])
def register():
    if "student_id" in session:
        return redirect(url_for("home"))

    if request.method == "POST":
        student_id = request.form.get("student_id", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not student_id or not username or not password:
            flash("Please fill in all the fields.", "error")
            return render_template("register.html")

        if len(password) < 6:
            flash("Password must contain at least 6 characters.", "error")
            return render_template("register.html")

        password_hash = generate_password_hash(password)

        try:
            with get_db_connection() as connection:
                connection.execute(
                    """
                    INSERT INTO users (student_id, username, password_hash)
                    VALUES (?, ?, ?)
                    """,
                    (student_id, username, password_hash)
                )
                connection.commit()

            flash("Registration successful. Please log in.", "success")
            return redirect(url_for("login"))

        except sqlite3.IntegrityError:
            flash("Student ID or username is already registered.", "error")

    return render_template("register.html")


# LOGIN
@app.route("/login", methods=["GET", "POST"])
def login():
    if "student_id" in session:
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        with get_db_connection() as connection:
            user = connection.execute(
                "SELECT * FROM users WHERE username = ?",
                (username,)
            ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["student_id"] = user["student_id"]
            session["username"] = user["username"]
            return redirect(url_for("home"))

        flash("Invalid username or password.", "error")

    return render_template("login.html")


# LOGOUT
@app.route("/logout")
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# -------------------- HOME / DATA ENTRY --------------------

@app.route("/")
def index():
    if "student_id" in session:
        return redirect(url_for("home"))
    return redirect(url_for("login"))


@app.route("/home")
@login_required
def home():
    return render_template("form.html")


# SAVE LEARNING DATA
@app.route("/analyze", methods=["POST"])
@login_required
def analyze():
    student_id = session["student_id"]

    try:
        concept = request.form["concept"].strip()
        learning_method = request.form["learning_method"]
        study_time = float(request.form["study_time"])
        confidence = int(request.form["confidence"])
        immediate_score = float(request.form["immediate_score"])
        delayed_score = float(request.form["delayed_score"])

        if not concept:
            raise ValueError("Concept is required.")
        if study_time < 0:
            raise ValueError("Study time cannot be negative.")
        if not 0 <= confidence <= 100:
            raise ValueError("Confidence must be between 0 and 100.")
        if not 0 <= immediate_score <= 100 or not 0 <= delayed_score <= 100:
            raise ValueError("Scores must be between 0 and 100.")
    except (KeyError, ValueError):
        flash("Please enter valid learning data.", "error")
        return redirect(url_for("home"))

    retention = (delayed_score / immediate_score) * 100 if immediate_score > 0 else 0
    score_difference = delayed_score - immediate_score

    new_data = pd.DataFrame([{
        "Student ID": student_id,
        "Concept": concept,
        "Learning Method": learning_method,
        "Study Time": study_time,
        "Confidence": confidence,
        "Immediate Score": immediate_score,
        "Delayed Score": delayed_score,
        "Retention": round(retention, 2),
        "Score Difference": round(score_difference, 2)
    }])

    old_data = read_student_data()
    updated_data = pd.concat([old_data, new_data], ignore_index=True)
    updated_data.to_csv(FILE_NAME, index=False)

    return render_template(
        "result.html",
        student_id=student_id,
        concept=concept,
        learning_method=learning_method,
        study_time=study_time,
        confidence=confidence,
        immediate_score=immediate_score,
        delayed_score=delayed_score,
        retention=round(retention, 2),
        score_difference=round(score_difference, 2)
    )


# -------------------- BULK CSV UPLOAD --------------------

@app.route("/bulk_upload", methods=["GET", "POST"])
@login_required
def bulk_upload():
    if request.method == "GET":
        return render_template("bulk_upload.html")

    uploaded_file = request.files.get("csv_file")
    if uploaded_file is None or uploaded_file.filename == "":
        flash("Please choose a CSV file.", "error")
        return redirect(url_for("bulk_upload"))

    if not uploaded_file.filename.lower().endswith(".csv"):
        flash("Please upload a .csv file.", "error")
        return redirect(url_for("bulk_upload"))

    try:
        incoming = pd.read_csv(BytesIO(uploaded_file.read()))
    except Exception:
        flash("The CSV file could not be read. Please check the file.", "error")
        return redirect(url_for("bulk_upload"))

    missing_columns = [column for column in REQUIRED_COLUMNS if column not in incoming.columns]
    if missing_columns:
        flash(
            "CSV is missing these columns: " + ", ".join(missing_columns),
            "error"
        )
        return redirect(url_for("bulk_upload"))

    incoming = incoming[REQUIRED_COLUMNS].copy()

    # Clean text fields.
    for column in ["Student ID", "Concept", "Learning Method"]:
        incoming[column] = incoming[column].astype(str).str.strip()

    if incoming.empty:
        flash("The uploaded CSV has no records.", "error")
        return redirect(url_for("bulk_upload"))

    if incoming[REQUIRED_COLUMNS].isnull().any().any():
        flash("The CSV contains blank required fields. Please correct them.", "error")
        return redirect(url_for("bulk_upload"))

    # Accept only the six concepts and four methods used by this project.
    incoming["Concept"] = incoming["Concept"].replace({
        "C language": "C Language",
        "c language": "C Language",
        "AIML": "AIML"
    })
    invalid_concepts = sorted(set(incoming["Concept"]) - set(ALLOWED_CONCEPTS))
    invalid_methods = sorted(set(incoming["Learning Method"]) - set(ALLOWED_METHODS))
    if invalid_concepts or invalid_methods:
        messages = []
        if invalid_concepts:
            messages.append("Invalid concepts: " + ", ".join(invalid_concepts))
        if invalid_methods:
            messages.append("Invalid learning methods: " + ", ".join(invalid_methods))
        flash(". ".join(messages), "error")
        return redirect(url_for("bulk_upload"))

    # Convert numeric fields and validate ranges.
    numeric_columns = [
        "Study Time", "Confidence", "Immediate Score", "Delayed Score"
    ]
    try:
        for column in numeric_columns:
            incoming[column] = pd.to_numeric(incoming[column], errors="raise")
    except (ValueError, TypeError):
        flash("Study Time, Confidence and scores must contain numbers.", "error")
        return redirect(url_for("bulk_upload"))

    if (incoming["Study Time"] < 0).any():
        flash("Study Time cannot be negative.", "error")
        return redirect(url_for("bulk_upload"))
    if not incoming["Confidence"].between(0, 100).all():
        flash("Confidence must be between 0 and 100.", "error")
        return redirect(url_for("bulk_upload"))
    if not incoming["Immediate Score"].between(0, 100).all():
        flash("Immediate scores must be between 0 and 100.", "error")
        return redirect(url_for("bulk_upload"))
    if not incoming["Delayed Score"].between(0, 100).all():
        flash("Delayed scores must be between 0 and 100.", "error")
        return redirect(url_for("bulk_upload"))

    incoming = calculate_derived_columns(incoming)
    existing = read_student_data()

    # Avoid importing an identical row again if the same CSV is uploaded twice.
    before_count = len(existing)
    combined = pd.concat([existing, incoming], ignore_index=True)
    combined = combined.drop_duplicates(
        subset=REQUIRED_COLUMNS, keep="first"
    ).reset_index(drop=True)
    added_count = len(combined) - before_count
    skipped_count = len(incoming) - added_count

    combined.to_csv(FILE_NAME, index=False)

    flash(
        f"Upload complete: {added_count} new records added; "
        f"{skipped_count} duplicate records skipped.",
        "success"
    )
    return redirect(url_for("comparison"))


# -------------------- COMPARISON PAGE --------------------

@app.route("/comparison")
@login_required
def comparison():
    data = read_student_data()
    if not data.empty and "Student ID" in data.columns:
        data = data.sort_values(
            by="Student ID",
            key=lambda column: column.astype(str).str.strip().str.lower(),
            kind="stable"
        )
        data.to_csv(FILE_NAME, index=False)
        data = data.reset_index(drop=True)
        records = data.to_dict(orient="records")
    else:
        records = []

    return render_template("comparison.html", records=records)


# EDIT STUDENT RECORD
@app.route("/edit_record/<int:record_index>", methods=["GET", "POST"])
@login_required
def edit_record(record_index):
    if not os.path.exists(FILE_NAME):
        return redirect(url_for("comparison"))

    data = read_student_data().reset_index(drop=True)

    if record_index < 0 or record_index >= len(data):
        return redirect(url_for("comparison"))

    if str(data.loc[record_index, "Student ID"]).strip() != session["student_id"]:
        flash("You can edit only your own records.", "error")
        return redirect(url_for("comparison"))

    if request.method == "POST":
        try:
            student_id = session["student_id"]
            concept = request.form["concept"].strip()
            learning_method = request.form["learning_method"]
            study_time = float(request.form["study_time"])
            confidence = int(request.form["confidence"])
            immediate_score = float(request.form["immediate_score"])
            delayed_score = float(request.form["delayed_score"])

            if not concept:
                raise ValueError("Concept is required.")
            if not 0 <= confidence <= 100:
                raise ValueError("Confidence must be between 0 and 100.")
            if not 0 <= immediate_score <= 100 or not 0 <= delayed_score <= 100:
                raise ValueError("Scores must be between 0 and 100.")
            if study_time < 0:
                raise ValueError("Study time cannot be negative.")

            retention = (delayed_score / immediate_score) * 100 if immediate_score > 0 else 0
            score_difference = delayed_score - immediate_score

            data.loc[record_index] = {
                "Student ID": student_id,
                "Concept": concept,
                "Learning Method": learning_method,
                "Study Time": study_time,
                "Confidence": confidence,
                "Immediate Score": immediate_score,
                "Delayed Score": delayed_score,
                "Retention": round(retention, 2),
                "Score Difference": round(score_difference, 2)
            }

            data.to_csv(FILE_NAME, index=False)
            return redirect(url_for("comparison"))

        except ValueError as error:
            record = data.iloc[record_index].to_dict()
            return render_template(
                "edit_record.html",
                record=record,
                record_index=record_index,
                error=str(error)
            )

    record = data.iloc[record_index].to_dict()
    return render_template(
        "edit_record.html",
        record=record,
        record_index=record_index
    )


# DELETE STUDENT RECORD
@app.route("/delete_record", methods=["POST"])
@login_required
def delete_record():
    if not os.path.exists(FILE_NAME):
        return redirect(url_for("comparison"))

    try:
        record_index = int(request.form.get("record_index", -1))
        data = read_student_data().reset_index(drop=True)

        if record_index < 0 or record_index >= len(data):
            return redirect(url_for("comparison"))

        if str(data.loc[record_index, "Student ID"]).strip() != session["student_id"]:
            flash("You can delete only your own records.", "error")
            return redirect(url_for("comparison"))

        data = data.drop(index=record_index)
        data.to_csv(FILE_NAME, index=False)

    except (ValueError, pd.errors.EmptyDataError):
        pass

    return redirect(url_for("comparison"))


# -------------------- ANALYSIS PAGE --------------------

@app.route("/analysis")
@login_required
def analysis():
    data = read_student_data()
    if not data.empty:
        concepts = sorted(data["Concept"].dropna().unique().tolist())
        selected_concept = request.args.get("concept", "")

        if selected_concept in concepts:
            concept_data = data[data["Concept"] == selected_concept]
        else:
            selected_concept = ""
            concept_data = data

        if not concept_data.empty:
            method_analysis = (
                concept_data.groupby("Learning Method")
                .agg(
                    Average_Immediate_Score=("Immediate Score", "mean"),
                    Average_Delayed_Score=("Delayed Score", "mean"),
                    Average_Retention=("Retention", "mean")
                )
                .round(2)
                .reset_index()
            )
            results = method_analysis.to_dict(orient="records")
        else:
            results = []
    else:
        concepts = []
        selected_concept = ""
        results = []

    return render_template(
        "analysis.html",
        concepts=concepts,
        selected_concept=selected_concept,
        results=results
    )


# -------------------- DASHBOARD --------------------

@app.route("/dashboard")
@login_required
def dashboard():
    selected_student_id = request.args.get("student_id", "").strip()
    selected_concept = request.args.get("concept", "").strip()
    not_found = False

    all_data = read_student_data()
    data = all_data.copy()

    if not data.empty:
        if selected_student_id:
            data = data[
                data["Student ID"].astype(str).str.strip().str.lower()
                == selected_student_id.lower()
            ]

        if selected_concept:
            data = data[
                data["Concept"].astype(str).str.strip().str.lower()
                == selected_concept.lower()
            ]

        if data.empty and (selected_student_id or selected_concept):
            not_found = True

    # STUDENT DETAILS
    if not all_data.empty:
        student_details = (
            all_data.groupby("Student ID")
            .agg(
                Concepts=("Concept", lambda x: ", ".join(
                    sorted(set(x.dropna().astype(str)))
                )),
                Records=("Concept", "count"),
                Average_Score=("Immediate Score", "mean")
            )
            .round(2)
            .reset_index()
            .to_dict(orient="records")
        )
    else:
        student_details = []

    # DEFAULT DASHBOARD VALUES
    method_labels = []
    immediate_averages = []
    delayed_averages = []
    retention_averages = []
    student_labels = []
    student_immediate = []
    student_delayed = []
    study_time = []
    study_scores = []
    confidence_labels = []
    confidence_scores = []
    total_students = 0
    average_score = 0
    average_retention = 0
    recommendation_method = "Not available"
    recommendation_text = "Add student learning data to receive recommendations."
    performance_level = "Not available"

    # CALCULATE GRAPHS AND RECOMMENDATION
    if not data.empty:
        method_data = data.groupby("Learning Method").agg(
            immediate=("Immediate Score", "mean"),
            delayed=("Delayed Score", "mean"),
            retention=("Retention", "mean")
        ).round(2).reset_index()

        confidence_data = data.groupby("Confidence")[
            "Immediate Score"
        ].mean().round(2).reset_index()

        method_labels = method_data["Learning Method"].tolist()
        immediate_averages = method_data["immediate"].tolist()
        delayed_averages = method_data["delayed"].tolist()
        retention_averages = method_data["retention"].tolist()
        student_labels = data["Concept"].astype(str).tolist()
        student_immediate = data["Immediate Score"].tolist()
        student_delayed = data["Delayed Score"].tolist()
        study_time = data["Study Time"].tolist()
        study_scores = data["Immediate Score"].tolist()
        confidence_labels = confidence_data["Confidence"].astype(str).tolist()
        confidence_scores = confidence_data["Immediate Score"].tolist()

        total_students = len(data)
        average_score = round(data["Immediate Score"].mean(), 2)
        average_retention = round(data["Retention"].mean(), 2)

        if average_score >= 85:
            performance_level = "Excellent"
        elif average_score >= 70:
            performance_level = "Good"
        elif average_score >= 50:
            performance_level = "Average"
        else:
            performance_level = "Needs Improvement"

        best_method = method_data.sort_values(
            by="retention", ascending=False
        ).iloc[0]
        recommendation_method = best_method["Learning Method"]
        recommendation_text = (
            f"{recommendation_method} has the highest average knowledge "
            f"retention in the selected records. Continue using this method "
            f"and practise regularly to improve learning performance."
        )

    return render_template(
        "dashboard.html",
        method_labels=method_labels,
        immediate_averages=immediate_averages,
        delayed_averages=delayed_averages,
        retention_averages=retention_averages,
        student_labels=student_labels,
        student_immediate=student_immediate,
        student_delayed=student_delayed,
        study_time=study_time,
        study_scores=study_scores,
        confidence_labels=confidence_labels,
        confidence_scores=confidence_scores,
        total_students=total_students,
        average_score=average_score,
        average_retention=average_retention,
        selected_student_id=selected_student_id,
        selected_concept=selected_concept,
        not_found=not_found,
        student_details=student_details,
        recommendation_method=recommendation_method,
        recommendation_text=recommendation_text,
        performance_level=performance_level
    )


if __name__ == "__main__":
    app.run(debug=True)
