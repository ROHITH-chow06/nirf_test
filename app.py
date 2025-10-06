import streamlit as st
import pandas as pd
import io
import re

# --- Import your page/tab functions ---
from homepage import homepage
from college_specific_tab import college_specific_tab
from full_report_tab import full_report_tab
from program_average_tab import program_average_tab
from expenditure_tab import expenditure_tab, extract_expenditure_data
from student_ratio_tab import student_ratio_tab, extract_student_ratio_data
from student_location_tab import student_location_tab, extract_student_location_data
from student_support_tab import student_support_tab, extract_student_support_data
from project_funding_tab import project_funding_tab, extract_project_funding_data
from university_exam_tab import university_exam_tab, extract_university_exam_data
from median_salary_tab import median_salary_tab, extract_median_salary_data
from phd_data_tab import phd_data_tab, extract_phd_graduated_data
# --- UPDATED IMPORT ---
from placement_data_tab import placement_data_tab, extract_placement_and_admitted_data
from phd_intake_tab import phd_intake_tab, extract_phd_intake_data

st.set_page_config(
    page_title="NIRF PDF Extractor",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ----------------- Helper Functions -----------------

def extract_college_info(text):
    college_name_match = re.search(r"Institute Name:\s*(.*?)\s*\[", text)
    college_code_match = re.search(r"\[(IR-[^\]]+)\]", text)
    college_name = college_name_match.group(1).strip() if college_name_match else "Not Found"
    college_code = college_code_match.group(1).strip() if college_code_match else "Not Found"
    return college_name, college_code


def extract_program_data(pdf_file):
    """
    Extracts sanctioned intake, actual student strength,
    and adds Ph.D. pursuing data (Full Time, Part Time, Total).
    """
    import pdfplumber
    sanctioned_intake = {}
    total_students = {}
    phd_full_time = 0
    phd_part_time = 0

    try:
        with pdfplumber.open(pdf_file) as pdf:
            first_page_text = pdf.pages[0].extract_text() or ""
            college_name, college_code = extract_college_info(first_page_text)

            for page in pdf.pages:
                tables = page.find_tables() or []
                if not tables:
                    continue

                for table_obj in tables:
                    table = table_obj.extract()
                    if not table or not table[0]:
                        continue

                    top_of_crop_area = max(0, table_obj.bbox[1] - 20)
                    text_above_table = (
                        page.crop((0, top_of_crop_area, page.width, table_obj.bbox[1]))
                        .extract_text()
                        or ""
                    )
                    header = [str(cell).replace('\n', ' ') if cell else '' for cell in table[0]]

                    # --- Sanctioned Intake Table ---
                    if "Sanctioned (Approved) Intake" in text_above_table:
                        year_indices = {
                            year: i for i, year in enumerate(header)
                            if re.match(r"\d{4}-\d{2}", str(year).strip())
                        }
                        if year_indices:
                            for row in table[1:]:
                                program_name = str(row[0]).replace('\n', ' ').strip()
                                if program_name.startswith(("UG [", "PG [", "UG (", "PG (")):
                                    total_intake = sum(
                                        int(str(row[idx]).replace(',', ''))
                                        for idx in year_indices.values()
                                        if idx < len(row)
                                        and str(row[idx]).strip().replace(',', '').isdigit()
                                    )
                                    sanctioned_intake[program_name] = total_intake

                    # --- Total Actual Student Strength Table ---
                    if "Total Actual Student Strength" in text_above_table:
                        if "Total Students" in header:
                            total_students_col_idx = header.index("Total Students")
                            for row in table[1:]:
                                program_name = str(row[0]).replace('\n', ' ').strip()
                                if program_name.startswith(("UG [", "PG [", "UG (", "PG (")):
                                    if total_students_col_idx < len(row):
                                        total_val = str(row[total_students_col_idx]).strip().replace(',', '')
                                        if total_val.isdigit():
                                            total_students[program_name] = int(total_val)

                    # --- Ph.D. Pursuing Students Table ---
                    tbl_text = page.crop(table_obj.bbox).extract_text() or ""
                    if "ph.d (student pursuing doctoral program" in tbl_text.lower():
                        for ln in tbl_text.splitlines():
                            if "Full Time" in ln:
                                nums = re.findall(r"\d+", ln)
                                if nums:
                                    phd_full_time = int(nums[0])
                            if "Part Time" in ln:
                                nums = re.findall(r"\d+", ln)
                                if nums:
                                    phd_part_time = int(nums[0])

        # --- Combine Data ---
        lines = []
        all_programs = sorted(list(set(sanctioned_intake.keys()) | set(total_students.keys())))

        for prog in all_programs:
            intake = sanctioned_intake.get(prog, 0)
            students = total_students.get(prog, 0)
            lines.append({
                "CollegeName": college_name,
                "CollegeCode": college_code,
                "ProgramName": prog,
                "SanctionedIntake": intake,
                "Enrolled students": students,
                "FullTimePhD": "-",
                "PartTimePhD": "-",
                "TotalStudents": students
            })

        # Add Ph.D Program row
        if phd_full_time or phd_part_time:
            lines.append({
                "CollegeName": college_name,
                "CollegeCode": college_code,
                "ProgramName": "Ph.D Program",
                "SanctionedIntake": "-",
                "Enrolled students": "-",
                "FullTimePhD": phd_full_time,
                "PartTimePhD": phd_part_time,
                "TotalStudents": phd_full_time + phd_part_time
            })

        return pd.DataFrame(lines)

    except Exception as e:
        st.error(f"An error occurred during Student Strength extraction: {e}")
        return pd.DataFrame()


def program_wise_data_tab():
    st.title("📊 Student Strength including Doctoral Students (SS): 20 marks")
    uploaded_files = st.file_uploader(
        "Upload NIRF PDFs",
        type=["pdf"],
        accept_multiple_files=True,
        key="program_data_uploader"
    )
    if uploaded_files:
        all_dfs = []
        with st.spinner("Extracting program data..."):
            for pdf in uploaded_files:
                pdf.seek(0)
                df = extract_program_data(pdf)
                if not df.empty:
                    all_dfs.append(df)
        if all_dfs:
            combined_df = pd.concat(all_dfs, ignore_index=True)

            # --- Add TOTAL (UG + PG) row per college ---
            def add_totals(df):
                group_cols = [c for c in ['CollegeName', 'CollegeCode'] if c in df.columns]
                if not group_cols:
                    group_cols = ['CollegeName']

                grouped_frames = []
                for _, grp in df.groupby(group_cols, dropna=False):
                    grp = grp.reset_index(drop=True)
                    ug_pg_mask = grp['ProgramName'].astype(str).str.contains(r'UG|PG', case=False, na=False)
                    phd_mask = grp['ProgramName'].astype(str).str.lower().str.contains('phd')
                    others_mask = ~(ug_pg_mask | phd_mask)

                    ug_pg_df = grp.loc[ug_pg_mask].copy()
                    phd_df = grp.loc[phd_mask].copy()
                    others_df = grp.loc[others_mask].copy()

                    if not ug_pg_df.empty:
                        total_intake = pd.to_numeric(ug_pg_df['SanctionedIntake'], errors='coerce').sum(min_count=1)
                        total_enrolled = pd.to_numeric(ug_pg_df['Enrolled students'], errors='coerce').sum(min_count=1)
                        total_students = pd.to_numeric(ug_pg_df['TotalStudents'], errors='coerce').sum(min_count=1)

                        total_row = {col: '-' for col in grp.columns}
                        total_row['CollegeName'] = grp['CollegeName'].iloc[0]
                        total_row['CollegeCode'] = grp['CollegeCode'].iloc[0]
                        total_row['ProgramName'] = 'TOTAL (UG + PG)'
                        total_row['SanctionedIntake'] = int(total_intake) if pd.notna(total_intake) else '-'
                        total_row['Enrolled students'] = int(total_enrolled) if pd.notna(total_enrolled) else '-'
                        total_row['TotalStudents'] = int(total_students) if pd.notna(total_students) else '-'
                        total_row['FullTimePhD'] = '-'
                        total_row['PartTimePhD'] = '-'
                        total_df = pd.DataFrame([total_row])

                        ordered = pd.concat([ug_pg_df, total_df, others_df, phd_df], ignore_index=True, sort=False)
                    else:
                        ordered = grp

                    grouped_frames.append(ordered)

                return pd.concat(grouped_frames, ignore_index=True, sort=False)

            final_df = add_totals(combined_df)

            # --- Highlight TOTAL row ---
            def highlight_total(row):
                if str(row.get('ProgramName', '')).strip() == 'TOTAL (UG + PG)':
                    return ['background-color: lightgreen'] * len(row)
                return [''] * len(row)

            st.dataframe(final_df.style.apply(highlight_total, axis=1), use_container_width=True)
        else:
            st.warning("Could not extract program-wise data from the uploaded files.")


# ----------------- Main App Navigation -----------------

st.sidebar.title("📚 NIRF PDF Tools")
st.sidebar.markdown("Select a tool from the options below.")

# --- UPDATED LIST ---
MASTER_EXTRACTORS_LIST = [
    ("StudentStrength (SS)", extract_program_data),
    ("Placement & Higher (GPH)", extract_placement_and_admitted_data),
    (" (GUE) University Exam Data", extract_university_exam_data),
    (" (GMS) Median Salary Data", extract_median_salary_data),
    (" (GPHD) Ph.D. Graduated Data", extract_phd_graduated_data),
    (" (Ph.D. Intake)", extract_phd_intake_data),
    ("Student Gender Ratio", extract_student_ratio_data),
    ("Student Location", extract_student_location_data),
    ("Student Financial Support", extract_student_support_data),
    ("Project Funding (FPPP)", extract_project_funding_data),
    ("Financial Resources (FRU)", extract_expenditure_data)
]

tool_selection = st.sidebar.radio(
    "Go to",
    (
        "Home",
        "NIRF Full Report",
        "College Specific Data",
        "Program-wise Averages",
        "StudentStrength (SS)",
        "Financial Resources (FRU)",
        "Project Funding (FPPP)",
        "Placement & Higher Studies (GPH)",
        " (GUE) University Exam Data",
        " (GMS) Median Salary Data",
        " (GPHD) Ph.D. Graduated Data",
        "Ph.D. Student Intake",
        "Student Gender Ratio",
        "Student Location",
        "Student Financial Support"
    )
)

# ----------------- Route to Tabs -----------------
if tool_selection == "Home":
    homepage(MASTER_EXTRACTORS_LIST)
elif tool_selection == "NIRF Full Report":
    full_report_tab(MASTER_EXTRACTORS_LIST)
elif tool_selection == "College Specific Data":
    college_specific_tab(MASTER_EXTRACTORS_LIST)
elif tool_selection == "Program-wise Averages":
    program_average_tab(MASTER_EXTRACTORS_LIST)
elif tool_selection == "StudentStrength (SS)":
    program_wise_data_tab()
elif tool_selection == "Financial Resources (FRU)":
    expenditure_tab()
elif tool_selection == "Placement & Higher Studies (GPH)":
    placement_data_tab()
elif tool_selection == " (GUE) University Exam Data":
    university_exam_tab()
elif tool_selection == " (GMS) Median Salary Data":
    median_salary_tab()
elif tool_selection == " (GPHD) Ph.D. Graduated Data":
    phd_data_tab()
elif tool_selection == "Ph.D. Student Intake":
    phd_intake_tab()
elif tool_selection == "Student Gender Ratio":
    student_ratio_tab()
elif tool_selection == "Student Location":
    student_location_tab()
elif tool_selection == "Student Financial Support":
    student_support_tab()
elif tool_selection == "Project Funding (FPPP)":
    project_funding_tab()