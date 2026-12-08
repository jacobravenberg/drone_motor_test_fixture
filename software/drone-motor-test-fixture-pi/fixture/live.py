"""Real input reader presented through the main fixture interface; no PWM."""
import time
from .controller import Controller
from .sensor_monitor import SensorReader
from .config import convert

class DisabledOutput:
    pulse_us = 0

    def write(self, percent, enabled):
        if enabled:
            raise RuntimeError("Motor output is disabled in monitoring mode")


class LiveController(Controller):
    def __init__(self,config,run_dir):
        super().__init__(config,DisabledOutput(),None,"live",run_dir)
        self.reader=SensorReader(config)
    def start(self):self.reader.start()
    def arm(self,*args,**kwargs):
        raise ValueError("Motor output disabled. Complete calibration/commissioning and launch --mode hardware.")
    def tare(self):
        snap=self.reader.snapshot()
        row=snap['latest']
        if snap['state']!='LIVE' or not row or time.monotonic()-row['_sample_at']>self.config['limits']['sensor_timeout_seconds']:
            raise ValueError('Fresh load input is required to tare')
        self.tare_n=convert(row['raw_thrust_v'],self.config['channels']['thrust_n'])
    def snapshot(self,since=0,include_history=True):
        snap=self.reader.snapshot()
        fresh=snap['state']=='LIVE' and snap['latest'] and time.monotonic()-snap['latest']['_sample_at']<=self.config['limits']['sensor_timeout_seconds']
        def mapped(row):
            result=dict(row,output_pct=0)
            for key,raw in [('thrust_n','raw_thrust_v'),('current_a','raw_current_v'),('voltage_v','raw_voltage_v')]:
                cal=self.config['channels'][key]
                result[key]=convert(row[raw],cal) if cal.get('scale') is not None and cal.get('offset') is not None else row[raw]
            result['thrust_n']-=self.tare_n
            result['temperature_c']=row.get('corrected_temperature_c') if row.get('corrected_temperature_c') is not None else row.get('temperature_c')
            calibrated=all(self.config['channels'][k].get('scale') is not None and self.config['channels'][k].get('offset') is not None for k in ('current_a','voltage_v'))
            result['power_w']=result['current_a']*result['voltage_v'] if calibrated else None
            result['efficiency_g_per_w']=None
            return result
        message='Live MCC inputs; motor output disabled.' if fresh else 'Inputs unavailable: '+(snap['error'] or snap['state'])
        if fresh:message+=f" Tare {self.tare_n:.3f} N; raw load {snap['latest']['raw_thrust_v']:.5f} V."
        return dict(state='IDLE',message=message,target_pct=0,output_pct=0,pulse_us=0,owner=None,run_id=None,last_run_id=None,tare_n=self.tare_n,health_error=None,sample=mapped(snap['latest']) if fresh else {k:None for k in ('thrust_n','current_a','voltage_v','temperature_c','power_w','efficiency_g_per_w')},ramp=None,history=[mapped(r) for r in snap['rows']] if include_history else [],seq=0,recording=False,arming_remaining=0)
    def close(self):
        self.reader.close()
        self.closed=True
