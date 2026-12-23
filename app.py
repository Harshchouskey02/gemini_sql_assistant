import os
import random
import sqlite3
import streamlit as st
from dotenv import load_dotenv
from google import genai

# Page setup
st.set_page_config(
    page_title="Gemini SQL Query Assistant",
    page_icon="🔍",
    layout="wide",
)

# 1. Load API key from .env (local) or Streamlit Secrets (cloud)
load_dotenv()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "").strip()
if not GOOGLE_API_KEY and "GOOGLE_API_KEY" in st.secrets:
    GOOGLE_API_KEY = str(st.secrets["GOOGLE_API_KEY"]).strip()

DB_PATH = os.path.join(os.path.dirname(__file__), "mystore.db")
MODEL_NAME = "gemini-3.5-flash-lite"


# 2. SQLite database setup & helpers (built into Python, no server needed)
def init_db():
    """Create and seed mystore.db automatically if it does not exist yet."""
    conn = sqlite3.connect(DB_PATH)
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS t_shirts (
                t_shirt_id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand TEXT NOT NULL CHECK (brand IN ('Van Huesen', 'Levi', 'Nike', 'Adidas')),
                color TEXT NOT NULL CHECK (color IN ('Red', 'Blue', 'Black', 'White')),
                size TEXT NOT NULL CHECK (size IN ('XS', 'S', 'M', 'L', 'XL')),
                price INTEGER NOT NULL CHECK (price BETWEEN 10 AND 50),
                stock_quantity INTEGER NOT NULL,
                UNIQUE (brand, color, size)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS discounts (
                discount_id INTEGER PRIMARY KEY AUTOINCREMENT,
                t_shirt_id INTEGER NOT NULL,
                pct_discount REAL NOT NULL CHECK (pct_discount BETWEEN 0 AND 100),
                FOREIGN KEY (t_shirt_id) REFERENCES t_shirts(t_shirt_id)
            )
            """
        )

        count = conn.execute("SELECT COUNT(*) FROM t_shirts").fetchone()[0]
        if count == 0:
            rng = random.Random(42)
            brands = ["Van Huesen", "Levi", "Nike", "Adidas"]
            colors = ["Red", "Blue", "Black", "White"]
            sizes = ["XS", "S", "M", "L", "XL"]

            combos = [(b, c, s) for b in brands for c in colors for s in sizes]
            rng.shuffle(combos)
            for brand, color, size in combos[:65]:
                conn.execute(
                    "INSERT INTO t_shirts (brand, color, size, price, stock_quantity) VALUES (?, ?, ?, ?, ?)",
                    (brand, color, size, rng.randint(10, 50), rng.randint(10, 100)),
                )

            sample_discounts = [
                (1, 10.0), (2, 15.0), (3, 20.0), (4, 5.0), (5, 25.0),
                (6, 10.0), (7, 15.0), (8, 30.0), (9, 20.0), (10, 45.0),
            ]
            conn.executemany(
                "INSERT INTO discounts (t_shirt_id, pct_discount) VALUES (?, ?)",
                sample_discounts,
            )
    conn.close()


def run_sql(query):
    """Run a SQL query on SQLite and return all rows as dictionaries."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(query).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


@st.cache_resource
def get_database_schema():
    """Fetch SQLite CREATE TABLE statements so Gemini knows the exact schema."""
    rows = run_sql(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    return "\n\n".join(row["sql"] for row in rows if row.get("sql"))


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


# 4. Main pipeline: English -> SQL -> SQLite -> English Answer
def answer_question(question, schema):
    with st.spinner("🤖 Generating SQL query with Gemini..."):
        sql_system = (
            "You are a SQLite expert. Return ONLY a single valid, read-only SQLite SELECT query. "
            "No markdown, no backticks, no explanation. Use only the provided schema."
        )
        sql_prompt = f"Schema:\n{schema}\n\nQuestion: {question}\n\nSQL Query:"
        sql_query = clean_sql(ask_gemini(sql_system, sql_prompt))

    with st.expander("🔍 Generated SQL Query", expanded=False):
        st.code(sql_query, language="sql")

    with st.spinner("⚡ Running query on SQLite..."):
        if not sql_query.upper().lstrip("(").startswith(("SELECT", "WITH", "PRAGMA", "EXPLAIN")):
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
    st.markdown("Ask questions about your store database in plain English.")

    if not GOOGLE_API_KEY:
        st.error("GOOGLE_API_KEY not found in .env or Streamlit Secrets.")
        st.stop()

    init_db()

    with st.sidebar:
        st.header("Database Info")
        st.write("**Engine:** SQLite (Embedded)")
        st.write("**Database:** `mystore.db`")

        if st.button("Test Connection"):
            try:
                tables = [
                    r["name"]
                    for r in run_sql(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    )
                ]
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
