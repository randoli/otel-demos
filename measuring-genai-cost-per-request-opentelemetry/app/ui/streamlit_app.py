import os

import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000/ask")

st.set_page_config(page_title="Math Agent", page_icon="🧮")
st.title("🧮 Math Agent")
st.caption("Ask a simple math question. The agent picks the tools and gives you the answer.")

question = st.text_input("Your question", placeholder="What is 12 times 7, minus 4?")

if st.button("Ask", type="primary"):
    if not question.strip():
        st.warning("Please type a question first.")
    else:
        with st.spinner("Agent is working..."):
            try:
                response = requests.post(API_URL, json={"question": question}, timeout=120)
                response.raise_for_status()
                data = response.json()
                st.subheader("Final answer")
                st.success(data["answer"])
                st.caption(f"Run: `{data['run_id']}`")
                st.subheader("Iterations")
                for step in data["iterations"]:
                    with st.expander(f"Iteration {step['iteration']}", expanded=True):
                        st.markdown("**Model result**")
                        st.write(step["model_result"] or "_(no text, tool call only)_")
                        for call in step["tool_calls"]:
                            st.markdown(f"**Tool:** `{call['name']}`")
                            st.json(call["args"])
                            st.markdown(f"**Tool result:** `{call['result']}`")
            except requests.ConnectionError:
                st.error(f"Cannot reach the API at {API_URL}. Is the FastAPI server running?")
            except requests.HTTPError as exc:
                st.error(f"API error: {exc.response.status_code} {exc.response.text}")
