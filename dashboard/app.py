"""
Claude Token Monitor — Streamlit Dashboard
Live token usage tracking per Claude Code session.
Connects to BigQuery · Hosted free on Streamlit Community Cloud.
"""
import os
import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from google.cloud import bigquery
from google.oauth2.service_account import Credentials

PROJECT  = "job-finder-494904"
DATASET  = "job_finder"
DS       = f"{PROJECT}.{DATASET}"
TABLE    = f"{DS}.log_token_usage"

THRESHOLD_WARN  = 20_000
THRESHOLD_ALERT = 60_000
CONTEXT_WINDOW  = 200_000

st.set_page_config(
    page_title="Claude Token Monitor",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Custom CSS ────────────────────────────────────────────────────────────────
st.markdown("""
<style>
  .metric-card {
    background: linear-gradient(135deg, #1e1b4b, #312e81);
    border: 1px solid #4338ca;
    border-radius: 12px;
    padding: 20px;
    text-align: center;
    color: white;
  }
  .metric-value { font-size: 2.4rem; font-weight: 800; line-height: 1; }
  .metric-label { font-size: 0.7rem; font-weight: 600; opacity: 0.7;
                  text-transform: uppercase; letter-spacing: 1px; margin-top: 6px; }
  .metric-sub   { font-size: 0.75rem; opacity: 0.55; margin-top: 4px; }

  .green  { color: #4ade80; }
  .orange { color: #fbbf24; }
  .red    { color: #f87171; }
  .purple { color: #c084fc; }

  .pill { display:inline-block; padding:3px 10px; border-radius:20px;
          font-size:0.7rem; font-weight:700; text-transform:uppercase; }
  .pill-green  { background:#dcfce7; color:#15803d; }
  .pill-orange { background:#fef3c7; color:#b45309; }
  .pill-red    { background:#fee2e2; color:#b91c1c; }
</style>
""", unsafe_allow_html=True)

# ── Auth ──────────────────────────────────────────────────────────────────────
@st.cache_resource
def _bq_client():
    sa_path = os.path.join(os.path.dirname(__file__), "..", "..",
                           "job-finder", "backend", "service_account.json")
    if os.path.exists(sa_path):
        creds = Credentials.from_service_account_file(sa_path)
    else:
        sa_info = {
            "type":                        "service_account",
            "project_id":                  "job-finder-494904",
            "private_key_id":              "8540d60abd250527f7c31e4bce7b974d4d02f2ac",
            "private_key":                 st.secrets["GCP_PRIVATE_KEY"],
            "client_email":                "bigquery-admin@job-finder-494904.iam.gserviceaccount.com",
            "client_id":                   "115263322098198221762",
            "auth_uri":                    "https://accounts.google.com/o/oauth2/auth",
            "token_uri":                   "https://oauth2.googleapis.com/token",
            "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
            "client_x509_cert_url":        "https://www.googleapis.com/robot/v1/metadata/x509/bigquery-admin%40job-finder-494904.iam.gserviceaccount.com",
            "universe_domain":             "googleapis.com",
        }
        creds = Credentials.from_service_account_info(sa_info)
    return bigquery.Client(project=PROJECT, credentials=creds)

client = _bq_client()

@st.cache_data(ttl=60)
def q(sql: str) -> pd.DataFrame:
    try:
        return client.query(sql).to_dataframe()
    except Exception:
        return pd.DataFrame()

def table_exists() -> bool:
    try:
        client.get_table(TABLE)
        return True
    except Exception:
        return False


# ── Helper: severity label ────────────────────────────────────────────────────
def severity(tokens: int) -> tuple[str, str]:
    if tokens >= THRESHOLD_ALERT: return "🔴 High",   "pill-red"
    if tokens >= THRESHOLD_WARN:  return "🟡 Medium", "pill-orange"
    return "🟢 Low", "pill-green"

def bar_color(tokens: int) -> str:
    if tokens >= THRESHOLD_ALERT: return "#ef4444"
    if tokens >= THRESHOLD_WARN:  return "#f59e0b"
    return "#22c55e"


# ── Header ────────────────────────────────────────────────────────────────────
st.markdown("""
<div style="background:linear-gradient(135deg,#1e1b4b,#4c1d95,#6d28d9);
            padding:26px 32px;border-radius:14px;margin-bottom:24px">
  <div style="display:flex;justify-content:space-between;align-items:center">
    <div>
      <h1 style="color:#fff;margin:0;font-size:24px;font-weight:800">
        ⚡ Claude Token Monitor
      </h1>
      <p style="color:#c4b5fd;margin:6px 0 0;font-size:13px">
        Real-time token usage · Context window tracker · Auto-alerts at 60K tokens
      </p>
    </div>
    <div style="background:rgba(255,255,255,0.12);border-radius:10px;padding:12px 20px;text-align:center">
      <div style="color:#fff;font-size:11px;font-weight:600;letter-spacing:1px">CONTEXT LIMIT</div>
      <div style="color:#c4b5fd;font-size:22px;font-weight:800">200K</div>
    </div>
  </div>
</div>
""", unsafe_allow_html=True)

# ── No data guard ─────────────────────────────────────────────────────────────
if not table_exists():
    st.info("⏳ No token data yet. Start a Claude Code session — data will appear here automatically after your first chat.")
    st.stop()


# ── KPI queries ───────────────────────────────────────────────────────────────
today_df = q(f"""
    SELECT
        COUNT(DISTINCT session_id)                             AS sessions_today,
        COALESCE(SUM(total_tokens), 0)                        AS tokens_today,
        COALESCE(AVG(total_tokens), 0)                        AS avg_tokens,
        COALESCE(MAX(total_tokens), 0)                        AS max_tokens,
        COALESCE(SUM(CAST(threshold_exceeded AS INT64)), 0)   AS breaches_today
    FROM `{TABLE}`
    WHERE date = CURRENT_DATE()
""")

alltime_df = q(f"""
    SELECT
        COUNT(DISTINCT session_id)                            AS total_sessions,
        COALESCE(SUM(total_tokens), 0)                       AS total_tokens,
        COALESCE(APPROX_QUANTILES(total_tokens, 2)[OFFSET(1)], 0) AS median_tokens,
        COALESCE(SUM(CAST(threshold_exceeded AS INT64)), 0)  AS total_breaches
    FROM `{TABLE}`
""")

t   = today_df.iloc[0]   if not today_df.empty   else None
at  = alltime_df.iloc[0] if not alltime_df.empty else None

tokens_today = int(t["tokens_today"]) if t is not None else 0
pct_today    = round(tokens_today / CONTEXT_WINDOW * 100, 1)


# ── 5 KPI Cards ──────────────────────────────────────────────────────────────
c1, c2, c3, c4, c5 = st.columns(5)

def kpi(col, val, label, sub="", color="white"):
    col.markdown(f"""
    <div class="metric-card">
      <div class="metric-value" style="color:{color}">{val}</div>
      <div class="metric-label">{label}</div>
      <div class="metric-sub">{sub}</div>
    </div>""", unsafe_allow_html=True)

kpi(c1, f"{int(t['sessions_today']) if t is not None else 0}",
    "Sessions Today", "unique sessions")
kpi(c2, f"{tokens_today:,}",
    "Tokens Today",
    f"{pct_today}% of context window",
    "#f87171" if tokens_today >= THRESHOLD_ALERT else "#4ade80")
kpi(c3, f"{int(at['median_tokens']) if at is not None else 0:,}",
    "Median / Session", "all-time", "#c084fc")
kpi(c4, f"{int(t['breaches_today']) if t is not None else 0}",
    "Breaches Today",
    f">{THRESHOLD_ALERT//1000}K threshold",
    "#fbbf24" if (t is not None and t["breaches_today"] > 0) else "white")
kpi(c5, f"{int(at['total_sessions']) if at is not None else 0}",
    "Total Sessions", "all-time")

st.markdown("<br>", unsafe_allow_html=True)

# ── Context gauge ─────────────────────────────────────────────────────────────
gauge_color = "#ef4444" if pct_today > 50 else "#f59e0b" if pct_today > 20 else "#22c55e"
fig_gauge = go.Figure(go.Indicator(
    mode  = "gauge+number+delta",
    value = tokens_today,
    delta = {"reference": THRESHOLD_ALERT, "valueformat": ","},
    title = {"text": "Today's Tokens vs 200K Context Window",
             "font": {"size": 14, "color": "#e2e8f0"}},
    number = {"valueformat": ",", "font": {"color": "#e2e8f0", "size": 28}},
    gauge = {
        "axis":      {"range": [0, CONTEXT_WINDOW], "tickformat": ",.0f",
                      "tickcolor": "#64748b", "tickfont": {"color": "#94a3b8", "size": 10}},
        "bar":       {"color": gauge_color},
        "bgcolor":   "#1e293b",
        "bordercolor": "#334155",
        "steps": [
            {"range": [0, THRESHOLD_WARN],  "color": "#1e293b"},
            {"range": [THRESHOLD_WARN, THRESHOLD_ALERT], "color": "#1c1917"},
            {"range": [THRESHOLD_ALERT, CONTEXT_WINDOW], "color": "#1c0a0a"},
        ],
        "threshold": {
            "line":  {"color": "#ef4444", "width": 3},
            "thickness": 0.75,
            "value": THRESHOLD_ALERT,
        },
    }
))
fig_gauge.update_layout(
    paper_bgcolor="#0f172a", plot_bgcolor="#0f172a",
    font_color="#e2e8f0", height=240, margin=dict(t=40, b=10, l=30, r=30)
)

st.plotly_chart(fig_gauge, use_container_width=True)

st.divider()

# ── Tabs ──────────────────────────────────────────────────────────────────────
tab1, tab2, tab3, tab4 = st.tabs(
    ["📋 Sessions", "📈 Trends", "🔬 Breakdown", "🚨 Alerts"])


# ══ TAB 1: SESSIONS ═══════════════════════════════════════════════════════════
with tab1:
    sessions = q(f"""
        SELECT
            session_id,
            date,
            FORMAT_TIMESTAMP('%Y-%m-%d %H:%M UTC', recorded_at) AS time,
            input_tokens, output_tokens, total_tokens,
            message_count, threshold_exceeded
        FROM `{TABLE}`
        ORDER BY recorded_at DESC
        LIMIT 50
    """)

    if sessions.empty:
        st.info("No sessions recorded yet.")
    else:
        # Bar chart — last 30 sessions
        recent = sessions.head(30).copy()
        recent["color"] = recent["total_tokens"].apply(bar_color)
        recent["label"] = recent["session_id"].str[:8]

        fig_bar = go.Figure()
        for _, row in recent.iterrows():
            fig_bar.add_trace(go.Bar(
                x=[row["label"]], y=[row["total_tokens"]],
                marker_color=row["color"], name="",
                hovertemplate=(
                    f"<b>{row['label']}</b><br>"
                    f"Date: {row['date']}<br>"
                    f"Total: {row['total_tokens']:,}<br>"
                    f"Input: {row['input_tokens']:,}<br>"
                    f"Output: {row['output_tokens']:,}<br>"
                    f"Messages: {row['message_count']}<extra></extra>"
                )
            ))

        fig_bar.add_hline(
            y=THRESHOLD_ALERT, line_dash="dash", line_color="#ef4444",
            annotation_text=f"Alert threshold ({THRESHOLD_ALERT//1000}K)",
            annotation_font_color="#ef4444",
        )
        fig_bar.add_hline(
            y=THRESHOLD_WARN, line_dash="dot", line_color="#f59e0b",
            annotation_text=f"Warning ({THRESHOLD_WARN//1000}K)",
            annotation_font_color="#f59e0b",
        )
        fig_bar.update_layout(
            title="Token Usage — Last 30 Sessions",
            xaxis_title="Session ID (first 8 chars)",
            yaxis_title="Tokens",
            showlegend=False,
            paper_bgcolor="#0f172a", plot_bgcolor="#1e293b",
            font_color="#e2e8f0",
            height=380,
            xaxis={"tickangle": -45, "tickfont": {"size": 9}},
            yaxis={"tickformat": ","},
        )
        st.plotly_chart(fig_bar, use_container_width=True)

        # Table
        display = sessions.copy()
        display["severity"] = display["total_tokens"].apply(lambda t: severity(t)[0])
        st.dataframe(
            display[["time","session_id","total_tokens","input_tokens",
                      "output_tokens","message_count","severity"]],
            use_container_width=True, hide_index=True,
            column_config={
                "total_tokens":  st.column_config.ProgressColumn(
                    "Total Tokens", min_value=0, max_value=CONTEXT_WINDOW, format="%d"),
                "session_id":    st.column_config.TextColumn("Session"),
                "message_count": st.column_config.NumberColumn("Msgs"),
            }
        )


# ══ TAB 2: TRENDS ═════════════════════════════════════════════════════════════
with tab2:
    daily = q(f"""
        SELECT
            date,
            SUM(total_tokens)                                    AS daily_tokens,
            COUNT(DISTINCT session_id)                           AS sessions,
            CAST(AVG(total_tokens) AS INT64)                     AS avg_tokens,
            CAST(MAX(total_tokens) AS INT64)                     AS max_tokens,
            SUM(CAST(threshold_exceeded AS INT64))               AS breaches
        FROM `{TABLE}`
        GROUP BY date
        ORDER BY date
    """)

    if daily.empty:
        st.info("Not enough data for trends yet.")
    else:
        daily["date"] = pd.to_datetime(daily["date"])
        daily["rolling_avg"] = daily["daily_tokens"].rolling(7, min_periods=1).mean().astype(int)

        col1, col2 = st.columns(2)

        with col1:
            fig_trend = go.Figure()
            fig_trend.add_trace(go.Scatter(
                x=daily["date"], y=daily["daily_tokens"],
                fill="tozeroy", fillcolor="rgba(139,92,246,0.15)",
                line={"color": "#8b5cf6", "width": 2},
                name="Daily Tokens",
                hovertemplate="<b>%{x|%b %d}</b><br>%{y:,} tokens<extra></extra>",
            ))
            fig_trend.add_trace(go.Scatter(
                x=daily["date"], y=daily["rolling_avg"],
                line={"color": "#e879f9", "width": 2, "dash": "dash"},
                name="7-day avg",
            ))
            fig_trend.add_hline(
                y=THRESHOLD_ALERT, line_dash="dash", line_color="#ef4444",
                annotation_text="Alert", annotation_font_color="#ef4444",
            )
            fig_trend.update_layout(
                title="Daily Token Usage",
                paper_bgcolor="#0f172a", plot_bgcolor="#1e293b",
                font_color="#e2e8f0", height=320,
                yaxis={"tickformat": ","}, legend={"orientation": "h"},
            )
            st.plotly_chart(fig_trend, use_container_width=True)

        with col2:
            fig_sessions = go.Figure()
            fig_sessions.add_trace(go.Bar(
                x=daily["date"], y=daily["sessions"],
                marker_color="#6366f1", name="Sessions",
                hovertemplate="<b>%{x|%b %d}</b><br>%{y} sessions<extra></extra>",
            ))
            fig_sessions.add_trace(go.Bar(
                x=daily["date"], y=daily["breaches"],
                marker_color="#ef4444", name="Breaches",
                hovertemplate="<b>%{x|%b %d}</b><br>%{y} threshold breaches<extra></extra>",
            ))
            fig_sessions.update_layout(
                title="Sessions & Threshold Breaches per Day",
                barmode="overlay",
                paper_bgcolor="#0f172a", plot_bgcolor="#1e293b",
                font_color="#e2e8f0", height=320,
                legend={"orientation": "h"},
            )
            st.plotly_chart(fig_sessions, use_container_width=True)

        # Stats row
        sc1, sc2, sc3, sc4 = st.columns(4)
        sc1.metric("Peak Day (tokens)", f"{int(daily['daily_tokens'].max()):,}")
        sc2.metric("Avg Sessions/Day",  f"{daily['sessions'].mean():.1f}")
        sc3.metric("Total Days Tracked", f"{len(daily)}")
        sc4.metric("Total Breaches",    f"{int(daily['breaches'].sum())}")


# ══ TAB 3: BREAKDOWN ══════════════════════════════════════════════════════════
with tab3:
    col1, col2 = st.columns(2)

    with col1:
        totals = q(f"""
            SELECT
                SUM(input_tokens)  AS input_total,
                SUM(output_tokens) AS output_total
            FROM `{TABLE}`
        """)
        if not totals.empty and totals["input_total"].iloc[0]:
            row = totals.iloc[0]
            fig_donut = px.pie(
                names=["Input Tokens", "Output Tokens"],
                values=[int(row["input_total"]), int(row["output_total"])],
                hole=0.55,
                title="All-Time Input vs Output Token Split",
                color_discrete_sequence=["#6366f1", "#22c55e"],
            )
            fig_donut.update_layout(
                paper_bgcolor="#0f172a", font_color="#e2e8f0",
                height=320, legend={"orientation": "h"},
            )
            st.plotly_chart(fig_donut, use_container_width=True)

    with col2:
        dist = q(f"""
            SELECT
                CASE
                    WHEN total_tokens <  10000 THEN '< 10K'
                    WHEN total_tokens <  20000 THEN '10–20K'
                    WHEN total_tokens <  40000 THEN '20–40K'
                    WHEN total_tokens <  60000 THEN '40–60K'
                    WHEN total_tokens < 100000 THEN '60–100K'
                    ELSE '> 100K'
                END AS bucket,
                COUNT(*) AS sessions
            FROM `{TABLE}`
            GROUP BY bucket
            ORDER BY MIN(total_tokens)
        """)
        if not dist.empty:
            colors = ["#22c55e","#4ade80","#f59e0b","#fb923c","#ef4444","#dc2626"]
            fig_dist = px.bar(
                dist, x="bucket", y="sessions",
                title="Session Distribution by Token Count",
                color="bucket",
                color_discrete_sequence=colors,
            )
            fig_dist.update_layout(
                paper_bgcolor="#0f172a", plot_bgcolor="#1e293b",
                font_color="#e2e8f0", showlegend=False, height=320,
            )
            st.plotly_chart(fig_dist, use_container_width=True)

    # Good token usage guide
    st.subheader("Token Usage Guide")
    guide_data = {
        "Zone":       ["🟢 Healthy",  "🟡 Moderate",  "🔴 Warning",    "🚫 Critical"],
        "Range":      ["< 20K",       "20K – 60K",    "60K – 100K",    "> 100K"],
        "% of 200K":  ["< 10%",       "10–30%",       "30–50%",        "> 50%"],
        "What it means": [
            "Focused conversation — ideal",
            "Normal working session",
            "Email alert sent — consider wrapping up",
            "Half the context window — start a new session",
        ]
    }
    st.dataframe(pd.DataFrame(guide_data), hide_index=True, use_container_width=True)


# ══ TAB 4: ALERTS ═════════════════════════════════════════════════════════════
with tab4:
    alerts = q(f"""
        SELECT
            FORMAT_TIMESTAMP('%Y-%m-%d %H:%M UTC', recorded_at) AS time,
            session_id,
            total_tokens,
            message_count,
            email_sent
        FROM `{TABLE}`
        WHERE threshold_exceeded = TRUE
        ORDER BY recorded_at DESC
        LIMIT 50
    """)

    col1, col2, col3 = st.columns(3)
    col1.metric("Total Alerts (all time)", len(alerts))
    col2.metric("Emails Sent", int(alerts["email_sent"].sum()) if not alerts.empty else 0)
    col3.metric("Alert Threshold", f"{THRESHOLD_ALERT:,} tokens")

    if alerts.empty:
        st.success("🎉 No threshold breaches yet — keep it up!")
    else:
        st.dataframe(
            alerts,
            use_container_width=True, hide_index=True,
            column_config={
                "total_tokens": st.column_config.ProgressColumn(
                    "Tokens", min_value=0, max_value=CONTEXT_WINDOW, format="%d"),
                "session_id":   st.column_config.TextColumn("Session"),
                "email_sent":   st.column_config.CheckboxColumn("Email Sent"),
            }
        )

    st.divider()
    st.caption(f"Alert threshold: **{THRESHOLD_ALERT:,} tokens** · "
               f"Context window: **{CONTEXT_WINDOW:,} tokens** · "
               f"Dashboard refreshes every 60 seconds")
