#!/usr/bin/env python3
"""Restore a project backup into a NEW directory. Never overwrites an existing database."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.workflows.platform_backup import restore_project
p=argparse.ArgumentParser(description=__doc__);p.add_argument('backup',type=Path);p.add_argument('new_directory',type=Path)
a=p.parse_args();print(restore_project(a.backup,a.new_directory))
