"""
Feedback - where to report a wrong number or suggest something.
Uses GitHub Issues (only the AlscarB account name shows there).
"""
import streamlit as st

from common import setup_page, sidebar_status, FEEDBACK_URL

setup_page("Feedback", "💬")
st.title("Feedback")
st.markdown(
    "Found a number that doesn't match the game, a page that breaks, or have an idea? "
    "Open an issue on GitHub. It needs a free GitHub account.")
st.link_button("Open an issue on GitHub", FEEDBACK_URL, type="primary")
st.markdown(
    "**Handy things to include:**\n"
    "- which page, skill and action\n"
    "- what the planner says, and what the game says (a screenshot helps)\n"
    "- your game version (top of the game window, e.g. v0.11.9-alpha.6)\n\n"
    "Please don't post your save string publicly: it's your whole game.")
sidebar_status()
