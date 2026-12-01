# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Offline fixtures and injected hardware seams: these tests never open real devices."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import capture
from common import digital_rows, motor_map, pulses, timeline
from flash_due import flash, tcl_string
from rate import profile
from sal2steps import convert
from segments import runs

ROOT=Path(__file__).resolve().parent


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
    def write(self,name,text):
        p=self.root/name;p.write_text(text);return p
    def cli(self,script,*args):
        return subprocess.run([sys.executable,str(ROOT/script),*map(str,args)],capture_output=True,text=True)
    def csv(self):
        return self.write('digital.csv','Time [s],Channel 8,Channel 10,Channel 7,Channel 9\n0,0,0,0,0\n.1,0,1,0,1\n.2,0,0,0,0\n.3,0,1,0,1\n.4,0,0,0,0\n.5,0,1,0,1\n')
    def test_headers_and_diagonal_runs(self):
        events=list(pulses(self.csv(),motor_map('X=10:8,Y=9:7')))
        self.assertEqual(len(events),6)
        grouped=runs(events)
        self.assertEqual([len(r[2]) for r in grouped],[3,3])
        self.assertEqual(len(runs(events,.15)),6)
    def test_csv_invalid(self):
        for text in ['Time [s],Channel 1\n0,2\n','Time [s],Channel 1\nnan,0\n','Time [s],Channel 1\n0,0\n0,1\n','Time [s],Channel 1\n0,0,1\n','Time [s],Channel 1,Channel 1\n0,0,0\n']:
            with self.subTest(text=text),self.assertRaises(ValueError): list(digital_rows(self.write('bad.csv',text),{1}))
        with self.assertRaises(ValueError):list(digital_rows(self.csv(),{99}))
    def test_maps_invalid(self):
        for value in ['X=1:1','X=1:2,X=3:4','X=1:2,Y=2:3','X=-1:2','bad']:
            with self.assertRaises(ValueError):motor_map(value)
    def test_conversion_and_no_overwrite(self):
        source=self.csv();original=source.read_bytes();out=self.root/'board.steps'
        result=convert(self.root,out,motor_map('X=10:8,Y=9:7'))
        self.assertEqual(result['net'],{'X':3,'Y':3});self.assertEqual(len(out.read_text().splitlines()),6)
        with self.assertRaises(FileExistsError):convert(self.root,out,motor_map('X=10:8'))
        with self.assertRaises(FileExistsError):convert(self.root,source,motor_map('X=10:8'))
        alias=self.root/'alias';alias.symlink_to(source)
        with self.assertRaises(FileExistsError):convert(self.root,alias,motor_map('X=10:8'))
        self.assertEqual(source.read_bytes(),original)
    def test_existing_manifest_preserved(self):
        self.csv();out=self.root/'out';meta=self.write('out.json','keep')
        with self.assertRaises(FileExistsError):convert(self.root,out,motor_map('X=10:8'))
        self.assertFalse(out.exists());self.assertEqual(meta.read_text(),'keep')
    def test_conversion_failure_removes_partial_outputs(self):
        self.csv();out=self.root/'out'
        with self.assertRaises(ValueError):convert(self.root,out,motor_map('X=10:8'),1)
        self.assertFalse(out.exists());self.assertFalse(Path(str(out)+'.json').exists())
    def test_empty_timelines(self):
        empty=self.write('empty','')
        self.assertEqual(timeline(empty,400000),({},0))
        self.assertEqual(self.cli('compare_steps.py',empty,empty,'--hz-a','400000','--hz-b','400000').returncode,0)
        self.assertEqual(self.cli('compare_steps.py',empty,empty).returncode,2)  # no recorded rate and none given
        moving=self.write('moving','0 0 0\n')
        self.assertEqual(self.cli('compare_steps.py',empty,moving,'--hz-a','400000','--hz-b','400000').returncode,1)
    def test_malformed_timelines(self):
        for text in ['0 0 0\nLOST PULSE\n1 0 0\n','0 0 2\n','-1 0 0\n','1 0 0\n0 1 0\n','0 0 0\n0 0 1\n','\n']:
            bad=self.write('bad',text)
            with self.subTest(text=text):self.assertEqual(self.cli('compare_steps.py',bad,bad).returncode,2)
    def test_invalid_rates(self):
        file=self.write('steps','0 0 0\n1 0 0\n')
        for rate in ['0','-1','nan','inf']:
            self.assertEqual(self.cli('compare_steps.py',file,file,'--hz-a',rate).returncode,2)
    def test_short_and_empty_csv_tools(self):
        self.csv()
        for script,args in [('count.py',[10,8]),('segments.py',[1280,'X=10:8,Y=9:7']),('rate.py',[10])]:
            result=self.cli(script,self.root,*args);self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('insufficient pulses',result.stdout)
        self.assertEqual(self.cli('rate.py',self.root,10).returncode,2)
        (self.root/'feed_profile.json').unlink()
        self.write('digital.csv','Time [s],Channel 10,Channel 8\n0,0,0\n')
        self.assertEqual(self.cli('rate.py',self.root,10).returncode,0)
        self.assertEqual(self.cli('segments.py',self.root,1280,'X=10:8').returncode,0)
    def test_rate_window_near_start(self):
        rows=['Time [s],Channel 1']
        for i in range(80):rows.append(f'{i*.01},{i%2}')
        self.write('digital.csv','\n'.join(rows)+'\n')
        result=self.cli('rate.py',self.root,1)
        self.assertEqual(result.returncode,0,result.stderr);self.assertNotIn('pulse -',result.stdout)
    def test_flash_failure_never_checks_usb(self):
        image=self.write('image.bin','data');calls=[]
        def fail(*args,**kwargs):raise subprocess.CalledProcessError(1,args[0])
        with self.assertRaises(subprocess.CalledProcessError):flash(image,runner=fail,ports=lambda p:calls.append(p))
        self.assertEqual(calls,[])
    def test_flash_timeout_and_usb_failure(self):
        image=self.write('image.bin','data')
        def timeout(*args,**kwargs):raise subprocess.TimeoutExpired(args[0],170)
        with self.assertRaises(subprocess.TimeoutExpired):flash(image,runner=timeout)
        with self.assertRaises(TimeoutError):flash(image,runner=lambda *a,**k:None,ports=lambda p:[],sleep=lambda s:None)
    def test_flash_quotes_and_success(self):
        image=self.write('image $x [foo] "bar".bin','data');seen=[]
        result=flash(image,probe='123',runner=lambda cmd,**kw:seen.append((cmd,kw)),ports=lambda p:['fake'])
        self.assertEqual(result,'fake');self.assertTrue(seen[0][1]['check'])
        self.assertIn(tcl_string(image),' '.join(seen[0][0]))
        self.assertIn('\\$x',tcl_string(image))
    def test_shell_wrapper_help_only(self):
        result=subprocess.run(['bash',str(ROOT/'flash_due.sh'),'--help'],capture_output=True)
        self.assertEqual(result.returncode,0)


class Capture(unittest.TestCase):
    setUp=Files.setUp
    def args(self):
        return argparse.Namespace(out_dir=self.root/'capture',seconds=6.,setup='G21',program='G1 X1|G1 X2',serial='fake',saleae_port=10430,device=None,rate=12500000,threshold=3.3,channels=16)
    def fake(self,fail_start=False,fail_write=False):
        events=[];now=[0.]
        class Port:
            def __init__(self,path):events.append('serial-open')
            def __enter__(self):return self
            def __exit__(self,*exc):events.append('serial-close')
            def write(self,data,timeout):
                events.append(data)
                if fail_write:raise OSError('sender failed')
            def read(self,timeout):now[0]+=timeout;return b'reply\n'
        class Backend:
            @contextmanager
            def capture(self,a):
                events.append('capture-start')
                if fail_start:raise RuntimeError('capture failed')
                try:yield self,'fake-device'
                finally:events.append('capture-close')
            def wait(self):events.append('wait')
            def export_raw_data_csv(self,**kw):events.append('export')
            def save_capture(self,**kw):events.append('save')
        return events,dict(backend=Backend(),serial_factory=Port,clock=lambda:now[0],wall=lambda:100+now[0])
    def test_capture_start_precedes_all_commands(self):
        events,kw=self.fake();result=capture.run(self.args(),**kw)
        self.assertEqual(events[:2],['capture-start','serial-open']);self.assertEqual(result['status'],'complete')
        self.assertIn(b'G1 X1\nG1 X2\n',events)
        self.assertTrue(all('t' in r and 'elapsed' in r for r in result['log']))
    def test_failed_start_sends_nothing(self):
        events,kw=self.fake(fail_start=True)
        with self.assertRaises(RuntimeError):capture.run(self.args(),**kw)
        self.assertEqual(events,['capture-start'])
        self.assertEqual(json.loads((self.root/'capture/run.json').read_text())['status'],'failed')
    def test_sender_failure_propagates_and_closes(self):
        events,kw=self.fake(fail_write=True)
        with self.assertRaises(OSError):capture.run(self.args(),**kw)
        self.assertIn('serial-close',events);self.assertIn('capture-close',events);self.assertNotIn('export',events)
    def test_invalid_capture_arguments_do_not_start(self):
        for field,value in [('seconds',float('nan')),('seconds',.1),('rate',0),('channels',17),('threshold',float('inf')),('saleae_port',0)]:
            a=self.args();setattr(a,field,value);events,kw=self.fake()
            with self.assertRaises(ValueError):capture.run(a,**kw)
            self.assertEqual(events,[]);self.assertFalse(Path(a.out_dir).exists())
    def test_no_capture_overwrite(self):
        a=self.args();Path(a.out_dir).mkdir();events,kw=self.fake()
        with self.assertRaises(FileExistsError):capture.run(a,**kw)
        self.assertEqual(events,[])
    def test_capture_start_delay_exhausts_budget_without_sending(self):
        events=[];now=[0.]
        class Backend:
            @contextmanager
            def capture(self,a):
                now[0]=10.
                yield None,'fake'
        class Port:
            def __init__(self,path):pass
            def __enter__(self):return self
            def __exit__(self,*exc):pass
            def write(self,*args,**kw):events.append('write')
        with self.assertRaises(TimeoutError):
            capture.run(self.args(),backend=Backend(),serial_factory=Port,clock=lambda:now[0])
        self.assertEqual(events,[])

    def test_partial_serial_writes(self):
        port=capture.Serial('fake');port.fd=17
        with patch('capture.select.select',return_value=([],[17],[])),patch('capture.os.write',side_effect=[2,2]) as write:
            port.write(b'abcd',timeout=1)
        self.assertEqual([c.args[1] for c in write.call_args_list],[b'abcd',b'cd'])


if __name__=='__main__':unittest.main()
