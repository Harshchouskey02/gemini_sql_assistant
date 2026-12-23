import os
import pymysql
import streamlit as st
from dotenv import load_dotenv
from google import genai

# Page setup
st.set_page_config(
    page_title="Gemini SQL Query Assistant",
    page_icon="🔍",
    layout="wide",
)

# 1. Load settings from .env
load_dotenv()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "").strip()
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "1234")
DB_NAME = os.getenv("DB_NAME", "mystore")

MODEL_NAME = "gemini-3.5-flash-lite"


# 2. MySQL database helpers
def run_sql(query):
    """Connect to MySQL, run a SQL query, and return all rows."""
    conn = pymysql.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        cursorclass=pymysql.cursors.DictCursor,
    )
    with conn:
        with conn.cursor() as cursor:
            cursor.execute(query)
            return cursor.fetchall()


@st.cache_resource
def get_database_schema():
    """Fetch table definitions so Gemini knows the exact tables and columns."""
    tables = [list(row.values())[0] for row in run_sql("SHOW TABLES")]
    parts = [run_sql(f"SHOW CREATE TABLE `{t}`")[0]["Create Table"] for t in tables]
    return "\n\n".join(parts)


# 3. Google Gemini helper
def ask_gemini(system_instruction, prompt):
    """Send a prompt to Google Gemini and return the text response."""
    client = genai.Client(api_key=GOOGLE_API_KEY)
    response = client.interactions.create(
        model=MODEL_NAME,
        system_instruction=system_instruction,
        input=prompt,
    )
    return (response.output_text or "").strip()


def clean_sql(text):
    """Remove markdown code blocks or trailing semicolons from Gemini's SQL."""
    return text.replace("```sql", "").replace("```", "").strip().rstrip(";")


# 4. Main pipeline: English -> SQL -> MySQL -> English Answer
def answer_question(question, schema):
    with st.spinner("🤖 Generating SQL query with Gemini..."):
        sql_system = (
            "You are a MySQL expert. Return ONLY a single valid, read-only MySQL SELECT query. "
            "No markdown, no backticks, no explanation. Use only the provided schema."
        )
        sql_prompt = f"Schema:\n{schema}\n\nQuestion: {question}\n\nSQL Query:"
        sql_query = clean_sql(ask_gemini(sql_system, sql_prompt))

    with st.expander("🔍 Generated SQL Query", expanded=False):
        st.code(sql_query, language="sql")

    with st.spinner("⚡ Running query on MySQL..."):
        if not sql_query.upper().lstrip("(").startswith(("SELECT", "WITH", "SHOW", "DESCRIBE")):
            raise ValueError("Only read-only SELECT queries are allowed.")
        rows = run_sql(sql_query)

    with st.expander(f"📊 Raw Query Results ({len(rows)} row(s))", expanded=False):
        if rows:
            st.dataframe(rows, use_container_width=True)
        else:
            st.info("No matching records found.")

    with st.spinner("💬 Preparing plain-English answer..."):
        answer_system = (
            "You are a helpful data analyst. Give a clear, conversational answer using the "
            "query results. Include specific numbers and details. "
            "Do not add '$' or assume USD for prices; use the plain numbers from the database."
        )
        answer_prompt = (
            f"Question: {question}\n"
            f"SQL Query: {sql_query}\n"
            f"Total Rows: {len(rows)}\n"
            f"Results (up to 50 rows): {rows[:50]}\n\n"
            "Answer:"
        )
        answer = ask_gemini(answer_system, answer_prompt).replace("$", "\\$")

    st.subheader("💬 AI Response")
    st.markdown(answer)


# 5. Streamlit UI
def main():
    st.title("🔍 Gemini SQL Query Assistant")
    st.markdown("Ask questions about your MySQL database in plain English.")

    if not GOOGLE_API_KEY:
        st.error("GOOGLE_API_KEY not found in .env.")
        st.stop()

    with st.sidebar:
        st.header("Database Info")
        st.write(f"**Host:** {DB_HOST}:{DB_PORT}")
        st.write(f"**Database:** {DB_NAME}")
        st.write(f"**User:** {DB_USER}")

        if st.button("Test Connection"):
            try:
                tables = [list(r.values())[0] for r in run_sql("SHOW TABLES")]
                st.success("✅ Database connected!")
                st.write("**Available Tables:**")
                for t in tables:
                    st.write(f"- {t}")
            except Exception as exc:
                st.error(f"❌ Connection failed: {exc}")

    try:
        schema = get_database_schema()
    except Exception as exc:
        st.error(f"Could not load database schema: {exc}")
        st.stop()

    col1, col2 = st.columns([3, 1])
    with col1:
        question = st.text_input(
            "Enter your question:",
            placeholder="e.g., How many Nike t-shirts are in stock?",
        )
    with col2:
        ask_clicked = st.button("Ask", type="primary", use_container_width=True)

    st.markdown("### 🚀 Quick Actions")
    q1, q2, q3 = st.columns(3)
    with q1:
        if st.button("📦 Show All T-Shirts"):
            st.session_state["auto_question"] = "Show me all t-shirts with their brand, color, size, and price"
    with q2:
        if st.button("🏷️ Discounted Items"):
            st.session_state["auto_question"] = "Show me all t-shirts that have discounts applied"
    with q3:
        if st.button("📊 Total Stock Count"):
            st.session_state["auto_question"] = "What is the total stock quantity of all t-shirts combined?"

    active_question = None
    if "auto_question" in st.session_state:
        active_question = st.session_state.pop("auto_question")
        st.info(f"**Running Quick Query:** {active_question}")
    elif ask_clicked and question.strip():
        active_question = question.strip()
    elif ask_clicked:
        st.warning("Please enter a question.")

    if active_question:
        try:
            answer_question(active_question, schema)
        except Exception as exc:
            st.error(f"An error occurred: {exc}")

    with st.expander("💡 Example Questions", expanded=False):
        ex1, ex2 = st.columns(2)
        with ex1:
            st.markdown(
                """
                - How many Nike t-shirts are in stock?
                - Show me all red t-shirts
                - What is the average price of Adidas t-shirts?
                - What is the total inventory value?
                """
            )
        with ex2:
            st.markdown(
                """
                - Show me the top 5 most expensive t-shirts
                - Which t-shirts have a discount greater than 20%?
                - List t-shirts with stock less than 25
                - Show me Levi t-shirts in size XL
                """
            )


if __name__ == "__main__":
    main()
