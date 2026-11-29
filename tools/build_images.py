import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from trainer.catalog import load_seed
from trainer.illustrations import render
bank=load_seed()
for q in bank['questions']:
    render(q,bank['topics'][q['topic']],bank['departments'][q['department']])
print('Rendered',len(bank['questions']),'question cards')
