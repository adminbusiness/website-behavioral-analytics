"""Execute notebook modes without changing the user's notebook or saved outputs."""
import argparse
import os
from pathlib import Path
import nbformat
from nbclient import NotebookClient

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--mode', choices=['review','interactive','full'], required=True)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
notebook = nbformat.read(root/'notebooks/analysis.ipynb',as_version=4)
os.environ['GA4_NOTEBOOK_MODE'] = args.mode
NotebookClient(notebook,kernel_name='python3',timeout=1800,
               resources={'metadata':{'path':str(root)}}).execute()
print(args.mode,'passed',sum(c.cell_type=='code' for c in notebook.cells),'code cells')
