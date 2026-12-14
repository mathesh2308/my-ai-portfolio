import json
import math
import os
from io import BytesIO

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Inventory Reorder Assistant", page_icon="📦", layout="wide")

REQUIRED_COLUMNS = [
    "sku",
    "product_name",
    "supplier",
    "stock_on_hand",
    "avg_daily_sales",
    "lead_time_days",
    "unit_cost",
]

st.title("📦 Inventory Reorder Assistant")
st.caption("Upload inventory data, find urgent stock risks, and draft supplier purchase requests.")

with st.sidebar:
    st.header("Settings")
    groq_api_key = st.text_input(
        "Groq API key",
        value=os.getenv("GROQ_API_KEY", ""),
        type="password",
        help="You can also set GROQ_API_KEY in environment variables or Streamlit secrets.",
    )
    if not groq_api_key:
        try:
            groq_api_key = st.secrets["GROQ_API_KEY"]
        except Exception:
            pass

    st.divider()
    st.subheader("Reorder rule")
    safety_days = st.number_input("Extra safety days", min_value=0, max_value=90, value=7, step=1)

uploaded_file = st.file_uploader("Upload inventory CSV", type=["csv"])

source = uploaded_file
if source is None:
    if os.path.exists("inventory.csv"):
        st.info("No file uploaded yet. Showing the bundled inventory.csv as a preview.")
        source = "inventory.csv"

if source is None:
    st.stop()

try:
    df = pd.read_csv(source)
except Exception as exc:
    st.error(f"Could not read the CSV file: {exc}")
    st.stop()

if df.empty:
    st.error("The uploaded file is empty.")
    st.stop()

normalized = {c.strip().lower(): c for c in df.columns}
missing = [col for col in REQUIRED_COLUMNS if col not in normalized]
if missing:
    st.error(
        "The CSV is missing required columns: " + ", ".join(missing)
        + "\n\nRequired columns are: " + ", ".join(REQUIRED_COLUMNS)
    )
    st.stop()

# Standardize column names after validation.
df = df.rename(columns={actual: wanted for wanted, actual in normalized.items() if wanted in REQUIRED_COLUMNS})

numeric_columns = ["stock_on_hand", "avg_daily_sales", "lead_time_days", "unit_cost"]
for col in numeric_columns:
    df[col] = pd.to_numeric(df[col], errors="coerce")

invalid = df[numeric_columns].isna().any(axis=1)
if invalid.any():
    st.error("Invalid numeric values were found in these rows:")
    st.dataframe(df.loc[invalid, REQUIRED_COLUMNS], use_container_width=True)
    st.stop()

text_columns = ["sku", "product_name", "supplier"]
if df[text_columns].isna().any(axis=1).any():
    st.error("SKU, product_name, and supplier cannot be empty.")
    st.stop()

st.subheader("Inventory preview")
st.dataframe(df, use_container_width=True)

# Avoid division by zero and calculate target stock for lead time plus safety stock.
df["days_stock_left"] = df["stock_on_hand"] / df["avg_daily_sales"].replace(0, float("nan"))
df["days_stock_left"] = df["days_stock_left"].replace([float("inf")], float("nan"))
target_stock = df["avg_daily_sales"] * (df["lead_time_days"] + safety_days)
df["reorder_quantity"] = (target_stock - df["stock_on_hand"]).clip(lower=0).apply(math.ceil)
df["flagged"] = df["days_stock_left"] < df["lead_time_days"]

def urgency(row):
    if not row["flagged"]:
        return "No reorder"
    days = row["days_stock_left"]
    lead = row["lead_time_days"]
    if pd.isna(days) or days <= 0:
        return "Critical"
    if days <= lead * 0.5:
        return "Critical"
    if days <= lead:
        return "High"
    return "No reorder"

df["urgency"] = df.apply(urgency, axis=1)
reorder = df[df["flagged"]].copy()
reorder = reorder.sort_values(["days_stock_left", "lead_time_days"], ascending=[True, False])

st.subheader("Reorder list")
if reorder.empty:
    st.success("No items are below their lead-time threshold.")
else:
    display_columns = [
        "sku", "product_name", "supplier", "stock_on_hand", "avg_daily_sales",
        "lead_time_days", "days_stock_left", "reorder_quantity", "urgency", "unit_cost"
    ]
    display = reorder[display_columns].copy()
    display["days_stock_left"] = display["days_stock_left"].round(1)

    def style_urgency(data):
        colors = {
            "Critical": "background-color: #ffcccc; color: #8b0000; font-weight: bold",
            "High": "background-color: #ffe5b4; color: #8a4b08; font-weight: bold",
            "No reorder": "background-color: #dff0d8; color: #256029",
        }
        return [colors.get(value, "") for value in data]

    st.dataframe(
        display.style.apply(style_urgency, subset=["urgency"]),
        use_container_width=True,
    )

    csv_bytes = reorder[display_columns].to_csv(index=False).encode("utf-8")
    st.download_button(
        "Download reorder list (CSV)",
        data=csv_bytes,
        file_name="reorder_list.csv",
        mime="text/csv",
    )

st.divider()
st.subheader("AI purchase support")

# Prepare supplier groups for both the AI prompt and email display.
supplier_groups = {}
for supplier, group in reorder.groupby("supplier", sort=True):
    supplier_groups[str(supplier)] = group[
        ["sku", "product_name", "stock_on_hand", "avg_daily_sales",
         "lead_time_days", "days_stock_left", "reorder_quantity", "urgency"]
    ].round({"days_stock_left": 1}).to_dict("records")

def local_fallback_emails(groups):
    emails = []
    for supplier, items in groups.items():
        subject = f"Urgent purchase request – {len(items)} inventory items"
        lines = [
            f"Hello {supplier} team,",
            "",
            "Please provide availability and confirm an expedited quote for the following items:",
        ]
        for item in items:
            lines.append(
                f"- {item['sku']} – {item['product_name']}: reorder {item['reorder_quantity']} units "
                f"(currently {item['stock_on_hand']} in stock; {item['days_stock_left']} days left)"
            )
        lines += ["", "Kindly confirm lead time and delivery date.", "", "Best regards"]
        emails.append({"supplier": supplier, "subject": subject, "body": "\n".join(lines)})
    return emails

emails = []
summary = ""

if reorder.empty:
    st.info("No flagged items to send in purchase requests.")
elif not groq_api_key:
    st.warning("Add a Groq API key in the sidebar to generate AI summaries and tailored supplier emails.")
    emails = local_fallback_emails(supplier_groups)
else:
    try:
        from groq import Groq

        client = Groq(api_key=groq_api_key)
        prompt_payload = json.dumps(supplier_groups, ensure_ascii=False)
        prompt = (
            "You are an inventory purchasing assistant. Based only on this JSON of flagged items "
            "grouped by supplier, write: (1) a short priority summary naming the most urgent items "
            "and explaining urgency, and (2) one purchase request email per supplier. "
            "Return valid JSON with exactly this shape: "
            '{"summary":"...","emails":[{"supplier":"...","subject":"...","body":"..."}]}. '
            "The body should be concise, professional, and include reorder quantities and urgency. "
            f"Supplier data: {prompt_payload}"
        )
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": "Respond only with valid JSON. Do not add markdown or commentary."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        result = json.loads(response.choices[0].message.content)
        summary = str(result.get("summary", "")).strip()
        emails = result.get("emails", [])
    except Exception as exc:
        st.error(f"Groq generation failed: {exc}")
        st.caption("Displaying locally generated fallback emails instead.")
        emails = local_fallback_emails(supplier_groups)

if summary:
    st.markdown("### Priority summary")
    st.write(summary)

if emails:
    st.markdown("### Draft purchase requests")
    for email in emails:
        supplier = email.get("supplier", "Unknown supplier")
        subject = email.get("subject", "Purchase request")
        body = email.get("body", "")
        with st.expander(f"{supplier} — {subject}", expanded=False):
            st.text_input("Subject", value=subject, key=f"subject-{supplier}")
            st.text_area("Email body", value=body, height=220, key=f"body-{supplier}")
