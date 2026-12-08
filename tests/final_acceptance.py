import argparse, os, re, sqlite3, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; SERVER=ROOT/'server'; FRONT=ROOT/'frontend'
sys.path.insert(0,str(SERVER))
from config import DB_PATH as DB

def check(cond,msg):
    if not cond: raise AssertionError(msg)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--health-only',action='store_true'); args=ap.parse_args()
    c=sqlite3.connect(DB)
    check(c.execute('PRAGMA integrity_check').fetchone()[0]=='ok','SQLite integrity check failed')
    counts={t:c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ['patients','beds','wards','users','medicines','orders','medication_orders','discharge_summaries','adt_events']}
    check(counts['patients']>=500,f"patients={counts['patients']}")
    check(counts['medicines']>=150,f"medicines={counts['medicines']}")
    check(counts['beds']>=100,f"beds={counts['beds']}")
    active=c.execute("SELECT COUNT(*) FROM patients WHERE discharged_at IS NULL AND is_real=0 AND bed_number NOT IN ('OPD','')").fetchone()[0]
    check(active>=100,f'active synthetic inpatients={active}')
    states=dict(c.execute('SELECT status,COUNT(*) FROM beds GROUP BY status'))
    check(states.get('occupied',0)==c.execute("SELECT COUNT(*) FROM beds WHERE status='occupied' AND current_patient_id IS NOT NULL").fetchone()[0],'occupied bed reconciliation failed')
    check(c.execute("SELECT COUNT(*) FROM beds WHERE status='occupied' AND current_patient_id IS NULL").fetchone()[0]==0,'occupied bed without patient')
    check(c.execute("SELECT COUNT(*) FROM beds b JOIN beds b2 ON b.current_patient_id=b2.current_patient_id WHERE b.current_patient_id IS NOT NULL AND b.id<>b2.id").fetchone()[0]==0,'duplicate active bed assignment')
    vitals_cols={r[1] for r in c.execute('PRAGMA table_info(vitals)')}
    for col in ['diastolic_bp','pain','gcs','blood_glucose','urine_output_ml','oxygen_flow_lpm','oxygen_device']: check(col in vitals_cols,f'missing vital column {col}')
    # Public-hospital billing prohibition in user-facing application.
    texts=[]
    for p in FRONT.rglob('*'):
        if p.is_file() and p.suffix.lower() in {'.html','.js','.css'}: texts.append(p.read_text(errors='ignore'))
    joined='\n'.join(texts).lower()
    for forbidden in ['pay now','patient balance','invoice','cashier','payment checkout','financial responsibility for charges incurred']:
        check(forbidden not in joined,f'patient billing UI remains: {forbidden}')
    ds=(FRONT/'discharge-summary.html').read_text(errors='ignore')
    check('@page{size:A4' in ds,'A4 print declaration missing')
    check('.printbar{display:none}' in ds,'print controls are not hidden')
    check('sidebar' not in ds.lower(),'discharge print document contains application sidebar markup')
    check('DISCHARGE SUMMARY' in ds,'discharge title missing')
    sim=(SERVER/'simulator.py').read_text(errors='ignore')
    check('FROM patients WHERE discharged_at IS NULL' in sim,'simulator does not discover all active inpatients')
    check('db.insert_vitals' in sim or 'process_reading' in sim,'simulator has no application write path')
    if not args.health_only:
        print('FINAL ACCEPTANCE PASS')
    print('counts=',counts)
    print('active_synthetic_inpatients=',active)
    print('bed_states=',states)
    print('sqlite_integrity=ok')

if __name__=='__main__':
    try: main()
    except Exception as e:
        print('FINAL ACCEPTANCE FAIL:',e); sys.exit(1)
