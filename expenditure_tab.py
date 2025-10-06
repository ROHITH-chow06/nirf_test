import streamlit as st
import pdfplumber
import pandas as pd
import io
import re
import numpy as np

def format_indian_currency(number):
    """Formats a number into Indian currency style (₹ ##,##,##,###)."""
    if pd.isna(number) or number == 0:
        return '₹ 0'
    try:
        s = str(int(number))
        if len(s) <= 3:
            return '₹ ' + s
        else:
            last3 = s[-3:]
            rest = s[:-3]
            parts = []
            while len(rest) > 2:
                parts.append(rest[-2:])
                rest = rest[:-2]
            if rest:
                parts.append(rest)
            formatted = ','.join(reversed(parts)) + ',' + last3
            return '₹ ' + formatted
    except (ValueError, TypeError):
        return '₹ 0'

def extract_expenditure_data(pdf_file):
    """
    Extracts capital and operational expenditure data from specific tables in a NIRF PDF,
    then calculates and appends the average expenditure over the years.
    This version uses a more robust logic based on page context and content verification.
    """
    try:
        with pdfplumber.open(pdf_file) as pdf:
            # Get College Info from the first page
            first_page_text = pdf.pages[0].extract_text()
            if not first_page_text: 
                first_page_text = ""
            name_match = re.search(r'Institute Name:\s*(.*?)\s*\[', first_page_text)
            id_match = re.search(r'\[(IR-[A-Z]-[A-Z]-\d+)\]', first_page_text)
            college_name = name_match.group(1).strip() if name_match else "Unknown"
            college_id = id_match.group(1).strip() if id_match else "Unknown"

            capital_exp = {}
            operational_exp = {}
            
            # Keywords to identify rows within the tables
            capital_row_keys = ["Library", "New Equipment", "Engineering Workshops", "creation of Capital Assets"]
            operational_row_keys = ["Salaries", "Maintenance of Academic Infrastructure", "Seminars/Conferences/Workshops"]

            # State to remember the current context
            current_context = None # Can be 'capital' or 'operational'

            # Iterate through all pages
            for page in pdf.pages:
                page_text = page.extract_text() or ""
                page_tables = page.extract_tables()

                # --- 1. Determine Context from Page Text ---
                # Check if this page starts a new section
                if "Capital expenditure" in page_text:
                    current_context = 'capital'
                elif "Operational expenditure" in page_text:
                    current_context = 'operational'
                # If neither is found, current_context retains its previous value

                # --- 2. Process Tables on the Page ---
                if not page_tables:
                    continue

                for table in page_tables:
                    if not table or len(table) < 2:
                        continue

                    # --- 3. Identify Table Type based on Context and Content ---
                    table_type = None
                    
                    # If we have a context from the page text, use it as the primary indicator
                    if current_context == 'capital':
                        table_type = 'capital'
                    elif current_context == 'operational':
                        table_type = 'operational'
                    # Fallback: If context is unclear, try to identify from table content
                    # (This handles cases where the context might be missed or ambiguous)
                    if table_type is None:
                         # Check first column content for keywords (old logic as backup)
                        first_col_text = " ".join([str(row[0]) for row in table if row and row[0]])
                        if "Capital Expenditure" in first_col_text:
                            table_type = 'capital'
                        elif "Operational Expenditure" in first_col_text:
                            table_type = 'operational'

                    # If we still can't determine the type, skip this table
                    if table_type is None:
                        continue

                    # --- 4. Verify Table Content ---
                    # Check if the table content matches the identified type
                    content_verified = False
                    target_keys = capital_row_keys if table_type == 'capital' else operational_row_keys
                    
                    # Sample a few rows (excluding potential header rows) to check for keywords
                    sample_rows = table[1: min(4, len(table))] # Check first few data rows
                    for row in sample_rows:
                        if row and row[0]:
                             row_title = str(row[0]).replace('\n', ' ')
                             if any(key.lower() in row_title.lower() for key in target_keys):
                                 content_verified = True
                                 break
                    
                    # If content doesn't match the context, skip this table
                    # This handles the case where a page has the "Operational" heading but also the "Capital" table
                    if not content_verified:
                         # Double-check: Is the *other* type's content present?
                         other_keys = operational_row_keys if table_type == 'capital' else capital_row_keys
                         for row in sample_rows:
                             if row and row[0]:
                                 row_title = str(row[0]).replace('\n', ' ')
                                 if any(key.lower() in row_title.lower() for key in other_keys):
                                     # Yes, the other type's content is present, so this table is likely the other type.
                                     # This means the context was wrong for this specific table.
                                     # Let's re-evaluate the table type based on the *actual* content found.
                                     table_type = 'operational' if table_type == 'capital' else 'capital'
                                     # Now verify against the corrected type
                                     content_verified = any(key.lower() in row_title.lower() for key in target_keys)
                                     break
                    # Final check after potential correction
                    if not content_verified:
                        continue # Skip if content still doesn't match


                    # --- 5. Extract Data from the Verified Table ---
                    # Find the header row (containing years)
                    header = []
                    for row in table:
                        if any(re.match(r'\d{4}-\d{2}', str(cell)) for cell in row if cell):
                            header = [str(cell).replace('\n', ' ') if cell else '' for cell in row]
                            break
                    
                    if not header:
                        continue # Skip if no year header found

                    years = [h for h in header if re.match(r'\d{4}-\d{2}', h)]
                    if not years:
                        continue # Skip if no valid years found

                    # Target dictionary based on verified table type
                    target_dict = capital_exp if table_type == 'capital' else operational_exp
                    keys_to_check = capital_row_keys if table_type == 'capital' else operational_row_keys

                    # Process rows for data extraction
                    for row in table:
                        if not row or not row[0]:
                            continue
                        
                        row_title = str(row[0]).replace('\n', ' ')
                        
                        # Check if the row title matches any of our keywords for this table type
                        if any(key.lower() in row_title.lower() for key in keys_to_check):
                            for year in years:
                                try:
                                    year_col_idx = header.index(year)
                                    if year_col_idx >= len(row) or not row[year_col_idx]: 
                                        continue

                                    val_str = str(row[year_col_idx]).split('(')[0].strip()
                                    # Handle potential formatting issues in the number string
                                    value = int(re.sub(r'[^\d]', '', val_str)) # Keep only digits
                                    target_dict[year] = target_dict.get(year, 0) + value
                                except (ValueError, IndexError) as e:
                                    # Log or handle specific cell parsing errors if needed
                                    # st.write(f"Warning: Could not parse value for '{row_title}' in '{year}': {e}")
                                    continue
            
            # --- Combine and structure the data ---
            all_years = sorted(list(set(capital_exp.keys()) | set(operational_exp.keys())), reverse=True)
            
            if not all_years:
                # Return empty DataFrame if no data found
                return pd.DataFrame(columns=["S.No", "College Name", "College ID", "Academic Year", "Capital Expenditure", "Operational Expenditure", "Total Expenditure"])

            rows = []
            for idx, year in enumerate(all_years, 1):
                cap = capital_exp.get(year, 0)
                op = operational_exp.get(year, 0)
                rows.append({
                    "S.No": idx,
                    "College Name": college_name,
                    "College ID": college_id,
                    "Academic Year": year,
                    "Capital Expenditure": format_indian_currency(cap),
                    "Operational Expenditure": format_indian_currency(op),
                    "Total Expenditure": format_indian_currency(cap + op)
                })

            # --- Calculate and add the Average row ---
            # Use .values() to get lists for mean calculation
            avg_cap = np.mean(list(capital_exp.values())) if capital_exp else 0
            avg_op = np.mean(list(operational_exp.values())) if operational_exp else 0
            avg_total = avg_cap + avg_op

            rows.append({
                "S.No": "",
                "College Name": "",
                "College ID": "",
                "Academic Year": "**Average**",
                "Capital Expenditure": format_indian_currency(avg_cap),
                "Operational Expenditure": format_indian_currency(avg_op),
                "Total Expenditure": format_indian_currency(avg_total)
            })

            return pd.DataFrame(rows)

    except Exception as e:
        st.error(f"An error occurred in expenditure extraction: {e}")
        # Return empty DataFrame on error
        return pd.DataFrame(columns=["S.No", "College Name", "College ID", "Academic Year", "Capital Expenditure", "Operational Expenditure", "Total Expenditure"])


def expenditure_tab():
    st.subheader("🏛️ Financial Resources and their Utilisation (FRU): 30 marks")
    uploaded_pdfs = st.file_uploader("Upload one or more NIRF PDFs", type="pdf", accept_multiple_files=True, key="expenditure_uploader")

    if uploaded_pdfs:
        all_dfs = []
        with st.spinner("Extracting expenditure data from all files..."):
            for pdf in uploaded_pdfs:
                df = extract_expenditure_data(pdf)
                if not df.empty and not df.isnull().all().all(): # Check if DataFrame is not empty and not all NaN
                    all_dfs.append(df)

        if all_dfs:
            combined_df = pd.concat(all_dfs, ignore_index=True)
            st.success(f"✅ Extracted data from {len(all_dfs)} PDF(s)!") # Show successfully processed count

            def highlight_row(s):
                return ['background-color: #FFF4E5; font-weight: bold' if "**Average**" in str(v) else '' for v in s]

            styled_df = combined_df.style.apply(highlight_row, subset=["Academic Year"])
            st.dataframe(styled_df, use_container_width=True)

            # Excel Export - Prepare numeric data
            if not combined_df.empty:
                 # Filter out the average row for numeric calculations
                numeric_df = combined_df[combined_df["Academic Year"] != "**Average**"].copy()
                
                # Define columns to convert
                currency_cols = ["Capital Expenditure", "Operational Expenditure", "Total Expenditure"]
                
                # Convert currency strings to floats for Excel export
                for col in currency_cols:
                    if col in numeric_df.columns:
                        # Remove '₹' and commas, convert to float
                        numeric_df[col] = numeric_df[col].str.replace('₹', '', regex=False).str.replace(',', '', regex=False)
                        numeric_df[col] = pd.to_numeric(numeric_df[col], errors='coerce').fillna(0)
                
                # Also ensure 'S.No' is numeric if present
                if "S.No" in numeric_df.columns:
                     numeric_df["S.No"] = pd.to_numeric(numeric_df["S.No"], errors='coerce')

                # Create Excel file in memory
                towrite = io.BytesIO()
                try:
                    with pd.ExcelWriter(towrite, engine='xlsxwriter') as writer:
                        numeric_df.to_excel(writer, index=False, sheet_name="Expenditure Data")
                    towrite.seek(0)

                    st.download_button(
                        label="📥 Download as Excel",
                        data=towrite,
                        file_name="nirf_expenditure_combined.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    )
                except Exception as e:
                    st.error(f"Error creating Excel file: {e}")
            else:
                st.warning("No valid data found to export.")
        else:
            st.warning("Could not extract expenditure data from the uploaded PDFs.")
    else:
         # Clear previous results if no files are uploaded
         st.info("Please upload NIRF PDF files to begin extraction.")
