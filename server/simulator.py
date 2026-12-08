
"""Deterministic synthetic inpatient observation simulator.

The server-facing API remains compatible with the original VitalX simulator.
The CLI mode can discover every currently admitted synthetic patient from the
SQLite database and supports --interval, --patients, --duration, --ward,
--seed and --scenario.
"""
import argparse, asyncio, random, time
from datetime import datetime, timezone
import os

SCENARIOS=("stable","fever","pneumonia","diabetic","hypertensive","postoperative","icu","deteriorating","critical_event","paediatric","neonatal")


class SimulatedPatient:
    def __init__(self, patient_id, name, bed_number, scenario="stable", seed=None, age=None):
        self.patient_id=patient_id; self.name=name; self.bed_number=bed_number
        self.scenario=scenario; self.start_time=time.time(); self.age=age
        self.rng=random.Random(seed if seed is not None else hash(patient_id) & 0xffffffff)
        self.baseline={"heart_rate":75,"spo2":98,"resp_rate":16,"temperature":36.8,"systolic_bp":118,"diastolic_bp":76,"pain":1,"gcs":15,"glucose":105,"urine_output":55,"oxygen_flow":0}

    def _elapsed_minutes(self): return (time.time()-self.start_time)/60.0
    def _noise(self,s): return self.rng.uniform(-s,s)

    def generate_reading(self):
        t=self._elapsed_minutes()
        b=self.baseline.copy()
        if self.scenario=="fever": b.update(temperature=38.5,heart_rate=95,resp_rate=20)
        elif self.scenario=="pneumonia": b.update(heart_rate=105,spo2=92,resp_rate=24,temperature=38.2,oxygen_flow=2)
        elif self.scenario=="diabetic": b.update(glucose=180)
        elif self.scenario=="hypertensive": b.update(systolic_bp=165,diastolic_bp=96)
        elif self.scenario=="postoperative": b.update(heart_rate=88,pain=4)
        elif self.scenario=="icu": b.update(heart_rate=92,spo2=95,resp_rate=20,oxygen_flow=3)
        elif self.scenario=="paediatric": b.update(heart_rate=105,resp_rate=22)
        elif self.scenario=="neonatal": b.update(heart_rate=145,resp_rate=42,temperature=36.6,spo2=96)
        if self.scenario=="deteriorating":
            p=min(1,t/8); b.update(heart_rate=75+55*p,spo2=98-14*p,resp_rate=16+12*p,temperature=36.8+1.8*p,systolic_bp=118-35*p)
        if self.scenario=="critical_event" and t>=2:
            b.update(heart_rate=128,spo2=84,resp_rate=27,temperature=38.6,systolic_bp=82,pain=8,gcs=12,oxygen_flow=10)
        return {
            "timestamp":datetime.now(timezone.utc).isoformat(),
            "heart_rate":round(b["heart_rate"]+self._noise(3),1),
            "spo2":round(min(100,b["spo2"]+self._noise(1)),1),
            "resp_rate":round(max(5,b["resp_rate"]+self._noise(1)),1),
            "temperature":round(b["temperature"]+self._noise(.12),2),
            "systolic_bp":round(max(50,b["systolic_bp"]+self._noise(5))),
            "diastolic_bp":round(max(30,b["diastolic_bp"]+self._noise(4))),
            "pain":round(max(0,b["pain"]+self._noise(.5)),1),
            "gcs":max(3,min(15,round(b["gcs"]))),
            "glucose":round(max(40,b["glucose"]+self._noise(15))),
            "urine_output":round(max(0,b["urine_output"]+self._noise(8)),1),
            "oxygen_flow":b["oxygen_flow"],
            "oxygen_device":"room_air" if b["oxygen_flow"]==0 else "nasal_cannula",
        }


def build_default_ward(ward_id="ward-1"):
    configs=[("Patient A","1","stable"),("Patient B","2","fever"),("Patient C","3","pneumonia"),
             ("Patient D","4","postoperative"),("Patient E","5","deteriorating"),("Patient F","6","critical_event")]
    return [SimulatedPatient(f"sim-{ward_id}-{i+1}",n,b,s) for i,(n,b,s) in enumerate(configs)]


async def run_simulator(ward_id,get_patients_fn,on_reading,interval_seconds=3):
    while True:
        for patient in get_patients_fn():
            await on_reading(patient.patient_id,patient.generate_reading(),source="simulated")
        await asyncio.sleep(interval_seconds)


def cli():
    ap=argparse.ArgumentParser()
    ap.add_argument("--interval",type=float,default=3)
    ap.add_argument("--patients",type=int,default=0,help="0 means all active synthetic in the DB")
    ap.add_argument("--duration",type=float,default=0,help="minutes; 0 means until interrupted")
    ap.add_argument("--ward")
    ap.add_argument("--seed",type=int)
    ap.add_argument("--scenario",choices=SCENARIOS)
    args=ap.parse_args()
    random.seed(args.seed)
    import sqlite3
    db_path=os.path.join(os.path.dirname(__file__),"ward_monitor.db")
    conn=sqlite3.connect(db_path); conn.row_factory=sqlite3.Row
    q="SELECT id,name,bed_number,age FROM patients WHERE discharged_at IS NULL AND is_real=0"
    params=[]
    if args.ward: q+=" AND ward_id=?"; params.append(args.ward)
    rows=conn.execute(q,params).fetchall(); conn.close()
    if args.patients: rows=rows[:args.patients]
    profiles=["stable","fever","pneumonia","diabetic","hypertensive","postoperative","icu","deteriorating","paediatric","neonatal"]
    sims=[]
    for i,r in enumerate(rows):
        scenario=args.scenario or profiles[i%len(profiles)]
        sims.append(SimulatedPatient(r["id"],r["name"],r["bed_number"],scenario,(args.seed or 0)+i,r["age"]))
    print(f"Simulating {len(sims)} active synthetic inpatients through the application scoring/database pipeline")
    started=time.time()
    try:
        # Prefer the same application scoring function used by live ingest. If
        # optional web-server dependencies are unavailable in a stripped-down
        # local environment, fall back to the application's database writer
        # (never a frontend-only telemetry buffer).
        try:
            from main import process_reading
            async def emit(pid, reading):
                await process_reading(pid, reading, source="simulated")
        except Exception as import_error:
            import database as db
            import news2
            import_error_type=type(import_error).__name__
            async def emit(pid, reading):
                score=news2.calculate_news2(news2.VitalsInput(respiration_rate=reading.get("resp_rate"),spo2=reading.get("spo2"),systolic_bp=reading.get("systolic_bp"),heart_rate=reading.get("heart_rate"),temperature=reading.get("temperature")))
                payload=dict(reading, heart_rate_source="simulated", spo2_source="simulated", resp_rate_source="simulated", temperature_source="simulated", systolic_bp_source="simulated", news2_score=score.total_score, news2_risk=score.risk_level)
                db.insert_vitals(pid,payload)
                print(f"[simulator] web pipeline unavailable ({import_error_type}); wrote through application DB path", flush=True)
        while args.duration<=0 or (time.time()-started)<args.duration*60:
            for s in sims:
                reading=s.generate_reading()
                asyncio.run(emit(s.patient_id, reading))
            time.sleep(args.interval)
    except KeyboardInterrupt: pass

if __name__=="__main__":
    cli()
