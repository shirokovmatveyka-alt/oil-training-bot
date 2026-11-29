"""Persistent runtime data is separate from deployed source files."""
import os
from pathlib import Path
from .catalog import ROOT

def data_dir():
    return Path(os.getenv('DATA_DIR') or ROOT/'data').resolve()

def asset_path(relative):
    name=Path(relative).name
    dynamic=data_dir()/'generated'/name
    return dynamic if dynamic.is_file() else ROOT/relative
