"""Explicit key-release / pedal-extended note evaluation, with deterministic tests.

The sustain model is MIDI CC64 >=64 (binary), not acoustic decay or half-pedal.
Each instrument has independent pedal events. A repeated strike caps extension
but never shortens the original key-down duration. Unreleased pedals are censored
at the supplied observation horizon. Input MIDI is never mutated.
"""
import math
from collections import defaultdict
from bisect import bisect_right
import numpy as np
import mir_eval


def views(midi, horizon):
    """Return absolute (start,end,pitch) tuples for physical and sounding views."""
    if not math.isfinite(horizon) or horizon <= 0:
        raise ValueError("invalid observation horizon")
    key, sounding = [], []
    for inst in midi.instruments:
        if inst.is_drum:
            continue
        controls = sorted((c.time, k, c.value >= 64)
                          for k,c in enumerate(inst.control_changes) if c.number == 64)
        times = [c[0] for c in controls]
        starts = defaultdict(list)
        for n in inst.notes:
            starts[n.pitch].append(n.start)
        for v in starts.values():
            v.sort()
        for n in inst.notes:
            if not (0 <= n.start < n.end and 0 <= n.pitch <= 127):
                raise ValueError("invalid MIDI note")
            key.append((n.start,n.end,n.pitch))
            end=n.end
            i=bisect_right(times,end)-1
            if i>=0 and controls[i][2]:
                release=next((c[0] for c in controls[i+1:] if not c[2]),horizon)
                strikes=starts[n.pitch]
                j=bisect_right(strikes,n.start)
                next_strike=strikes[j] if j<len(strikes) else horizon
                end=max(end,min(release,next_strike,horizon))
            sounding.append((n.start,end,n.pitch))
    return sorted(key), sorted(sounding)


def window(notes, start, end, margin=0.1):
    """Score onsets in [start+margin,end-margin); fully observed offsets only.
    Excluded crossing notes are counted separately; never claim their offsets.
    All returned times remain relative to the supplied audio origin.
    """
    if not (0<=start<end and 0<=margin<(end-start)/2):
        raise ValueError("invalid evaluation window")
    eligible=[n for n in notes if start+margin<=n[0]<end-margin]
    onsets=[(a-start,min(b,end)-start,p) for a,b,p in eligible]
    offsets=[(a-start,b-start,p) for a,b,p in eligible if b<end-margin]
    return onsets, offsets, len(eligible)-len(offsets)


def metrics(ref, pred, offset_ratio):
    """Undefined empty-vs-empty score is null rather than a spurious pass."""
    if not ref and not pred:
        return dict(precision=None,recall=None,f1=None,ref_notes=0,pred_notes=0)
    if not ref or not pred:
        return dict(precision=0.,recall=0.,f1=0.,ref_notes=len(ref),pred_notes=len(pred))
    def arrays(ns):
        a=np.asarray(ns,dtype=float)
        return a[:,:2],440*2**((a[:,2]-69)/12)
    r,rp=arrays(ref); e,ep=arrays(pred)
    p,rc,f,_=mir_eval.transcription.precision_recall_f1_overlap(
        r,rp,e,ep,onset_tolerance=.05,offset_ratio=offset_ratio)
    return dict(precision=float(p),recall=float(rc),f1=float(f),ref_notes=len(ref),pred_notes=len(pred))


def evaluate(ref_midi, pred_midi, ref_start, duration, margin=.1):
    """Predicted MIDI starts at zero, reference MIDI may start at an offset.
    Report distinct physical-key and binary-pedal effective duration metrics.
    Models lacking CC64 are not assumed to have estimated pedal correctly.
    """
    ref_end=ref_start+duration
    rk,rs=views(ref_midi,ref_end)
    pk,ps=views(pred_midi,duration)
    def compare(a,b):
        ro,rf,rc=window(a,ref_start,ref_end,margin)
        po,pf,pc=window(b,0,duration,margin)
        return {"onset":metrics(ro,po,None),"fully_observed_offset":metrics(rf,pf,.2),
                "excluded_offset_ref":rc,"excluded_offset_pred":pc}
    def count(m,start,end):
        return int(sum(bool(c.number==64 and start<=c.time<end) for i in m.instruments
                       if not i.is_drum for c in i.control_changes))
    return {"key_release":compare(rk,pk),"binary_pedal_sounding":compare(rs,ps),
            "cc64_ref_in_clip":count(ref_midi,ref_start,ref_end),
            "cc64_pred_in_clip":count(pred_midi,0,duration),
            "margin_seconds":margin,
            "limitations":"symmetric exclusion of right-edge offsets may alter denominator; not acoustic decay or independent pedal accuracy"}


if __name__=="__main__":
    import unittest
    import pretty_midi as pm
    def make(notes,controls=()):
        m=pm.PrettyMIDI()
        i=pm.Instrument(0)
        i.notes=[pm.Note(80,p,a,b) for a,b,p in notes]
        i.control_changes=[pm.ControlChange(64,v,t) for t,v in controls]
        m.instruments.append(i)
        return m
    class TestEvaluation(unittest.TestCase):
        def test_pedal_extends_and_retrigger_caps(self):
            m=make([(1,1.5,60),(2,2.5,60),(1,1.5,64)],[(.5,127),(3,0)])
            k,s=views(m,4)
            self.assertEqual(k,[(1,1.5,60),(1,1.5,64),(2,2.5,60)])
            self.assertEqual(s,[(1,2,60),(1,3,64),(2,3,60)])
        def test_release_before_or_at_key_release(self):
            m=make([(1,2,60)],[(.5,127),(2,0)])
            self.assertEqual(views(m,4)[1],[(1,2,60)])
        def test_unreleased_pedal_horizon(self):
            self.assertEqual(views(make([(1,2,60)],[(.5,127)]),4)[1],[(1,4,60)])
        def test_channel_independence(self):
            m=make([(1,2,60)],[(.5,127),(3,0)])
            m.instruments+=make([(1,2,64)]).instruments
            self.assertEqual(views(m,4)[1],[(1,2,64),(1,3,60)])
        def test_window_edges(self):
            a,b,c=window([(9.9,10.4,60),(10.05,11,61),(11,12,62),(13,15.2,63),(14.95,15.1,64)],10,15)
            self.assertEqual(a,[(1,2,62),(3,5,63)])
            self.assertEqual(b,[(1,2,62)])
            self.assertEqual(c,1)
        def test_aligned_perfect(self):
            r=make([(11,12,60)],[(10.5,127),(13,0)])
            p=make([(1,2,60)],[(.5,127),(3,0)])
            m=evaluate(r,p,10,5)
            self.assertEqual(m["key_release"]["fully_observed_offset"]["f1"],1.)
            self.assertEqual(m["binary_pedal_sounding"]["fully_observed_offset"]["f1"],1.)
        def test_missing_pedal_is_not_same_duration(self):
            r=make([(11,12,60)],[(10.5,127),(13,0)])
            p=make([(1,2,60)])
            m=evaluate(r,p,10,5)
            self.assertEqual(m["key_release"]["fully_observed_offset"]["f1"],1.)
            self.assertEqual(m["binary_pedal_sounding"]["fully_observed_offset"]["f1"],0.)
        def test_empty(self):
            self.assertIsNone(metrics([],[],None)["f1"])
            self.assertEqual(metrics([(0,1,60)],[],None)["f1"],0.)
        def test_numpy_midi_controls_are_json_serializable(self):
            import json
            m=make([(1,2,60)],[(.5,127),(3,0)])
            for control in m.instruments[0].control_changes:
                control.number=np.int64(control.number)
                control.time=np.float64(control.time)
            result=evaluate(m,m,0,4)
            self.assertIs(type(result["cc64_ref_in_clip"]),int)
            self.assertEqual(result["cc64_ref_in_clip"],2)
            self.assertEqual(json.loads(json.dumps(result,allow_nan=False)),result)
    unittest.main(verbosity=2)
