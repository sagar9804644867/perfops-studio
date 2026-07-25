import json

import streamlit as st

from modules.memory.store import CATEGORIES, Lesson, PerfMemory, seed_if_empty
from ui.components import empty_state


@st.cache_resource
def _memory() -> PerfMemory:
    memory = PerfMemory()
    seed_if_empty(memory)
    return memory


def render():
    st.header("🧠 PerfMemory")
    st.caption("Every problem you solve, stored and searchable. No Postgres, no "
               "vector database, no embedding API — one SQLite file and TF-IDF "
               "similarity search that runs offline.")

    memory = _memory()
    stats = memory.stats()
    cols = st.columns(3)
    cols[0].metric("Lessons stored", stats["total"])
    cols[1].metric("Times reused", stats["times_reused"])
    cols[2].metric("Categories", len(stats["by_category"]))

    tab_search, tab_add, tab_browse = st.tabs(["Search", "Add a lesson", "Browse"])

    with tab_search:
        query = st.text_input(
            "Describe the symptom",
            placeholder="jmeter finished but results file is empty")
        col1, col2 = st.columns([1, 3])
        category = col1.selectbox("Category", ["any"] + CATEGORIES)
        top_k = col2.slider("Results", 1, 15, 5)

        if query.strip():
            hits = memory.search(query, top_k=top_k,
                                 category=None if category == "any" else category)
            if not hits:
                st.info("Nothing similar stored yet. Add it once you solve it — "
                        "that is how this becomes useful.")
            for lesson, score in hits:
                with st.container(border=True):
                    st.markdown(f"**{lesson.symptom}**")
                    st.caption(f"relevance {score:.3f} · {lesson.category} · "
                               f"{lesson.severity}"
                               + (f" · {lesson.tool}" if lesson.tool else ""))
                    if lesson.root_cause:
                        st.markdown(f"**Cause:** {lesson.root_cause}")
                    if lesson.fix:
                        st.markdown(f"**Fix:** {lesson.fix}")
                    if st.button("This helped", key=f"reuse_{lesson.id}"):
                        memory.bump_reuse(lesson.id)
                        st.toast("Noted — it will rank higher next time.")

    with tab_add:
        symptom = st.text_area("Symptom — what did you observe?", height=80)
        cause = st.text_area("Root cause — what was actually wrong?", height=80)
        fix = st.text_area("Fix — what resolved it?", height=80)
        col1, col2, col3 = st.columns(3)
        category = col1.selectbox("Category", CATEGORIES, key="add_cat")
        severity = col2.selectbox("Severity", ["critical", "high", "medium", "low"],
                                  index=2)
        tool = col3.text_input("Tool", placeholder="JMeter, Datadog, Kubernetes")
        col4, col5 = st.columns(2)
        project = col4.text_input("Project (optional)")
        tags = col5.text_input("Tags", placeholder="timeout pool connection")

        if st.button("Store lesson", type="primary", disabled=not symptom.strip()):
            lesson_id = memory.add(Lesson(
                symptom=symptom.strip(), root_cause=cause.strip(), fix=fix.strip(),
                category=category, severity=severity, tool=tool, project=project,
                tags=tags))
            st.success(f"Stored as lesson #{lesson_id}.")

    with tab_browse:
        lessons = memory.all()
        if not lessons:
            empty_state("Nothing stored yet", "Add your first lesson.", "🧠")
        else:
            st.dataframe(
                [{"ID": l.id, "Symptom": l.symptom[:90], "Category": l.category,
                  "Severity": l.severity, "Tool": l.tool, "Reused": l.reuse_count}
                 for l in lessons], use_container_width=True, hide_index=True)
            col1, col2 = st.columns(2)
            col1.download_button("Export all (JSON)", memory.export_json(),
                                 "perfmemory-export.json", "application/json",
                                 use_container_width=True)
            imported = col2.file_uploader("Import a JSON export", type=["json"])
            if imported and st.button("Import"):
                count = memory.import_json(imported.getvalue().decode())
                st.success(f"Imported {count} lesson(s).")
                st.rerun()
            st.caption("Export and share the file with your team — it is the whole "
                       "knowledge base in one portable document.")
