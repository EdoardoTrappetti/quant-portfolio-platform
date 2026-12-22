"""Streamlit Community Cloud entry point; no laptop tunnel or autostart needed."""
import os
for _key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "LOKY_MAX_CPU_COUNT"):
    os.environ.setdefault(_key, "1")
import logging
import streamlit as st
from src.operations.cloud_runtime import initialize, ensure_market_environment, refresh_gate


@st.cache_resource(show_spinner='Preparazione del sito…')
def prepare_cloud():
    root = initialize()
    try:
        key = st.secrets.get('FRED_API_KEY')
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        key = None
    if key:
        os.environ['FRED_API_KEY'] = str(key)
    ensure_market_environment(root)
    refresh_gate(root)
    return root


try:
    prepare_cloud()
except Exception:
    logging.exception('Cloud initialization failed')
    st.error('Il sito non è ancora pronto: il gestore deve controllare configurazione e dati nei log di avvio.')
    st.stop()
from src.dashboard.investment_app import main
main()
