package sim

import (
	"bytes"
	"encoding/json"
	"github.com/inference-sim/inference-sim/sim/internal/testutil"
	"math"
	"testing"
)

type gapTestOracle struct {
	flags               map[string]bool
	calls               map[string]int
	admitted, preempted []string
}

func (o *gapTestOracle) BranchGapBoosted(r *Request, _ int64) bool {
	o.calls[r.ID]++
	return o.flags[r.ID]
}
func (o *gapTestOracle) BranchGapAdmitted(r *Request, _ int64) { o.admitted = append(o.admitted, r.ID) }
func (o *gapTestOracle) BranchGapPreempted(r *Request, _ int64) {
	o.preempted = append(o.preempted, r.ID)
}

func TestBranchGapNativeOrderSurvivesReversalAndPreemption(t *testing.T) {
	for _, priority := range []bool{false, true} {
		t.Run(map[bool]string{false: "reservation", true: "priority"}[priority], func(t *testing.T) {
			o := &gapTestOracle{flags: map[string]bool{"b": true}, calls: map[string]int{}}
			var audit bytes.Buffer
			q := &WaitQueue{branchGap: &branchGapQueue{config: &BranchGapConfig{Oracle: o, Priority: priority, Decisions: &audit}, now: func() int64 { return 10 }, ranks: map[*Request]int64{}}}
			a, b, c := &Request{ID: "a"}, &Request{ID: "b"}, &Request{ID: "c"}
			q.Enqueue(a)
			q.Enqueue(b)
			q.Enqueue(c)
			q.branchGap.order(q.Items())
			want := a
			if priority {
				want = b
			}
			if q.Peek() != want {
				t.Fatal("boost did not select expected request")
			}
			for _, id := range []string{"a", "b", "c"} {
				if o.calls[id] != 1 {
					t.Fatal("oracle called more than once for contender")
				}
			}
			// Changing flags must restore original FIFO, not retain last step's sort.
			o.flags["b"] = false
			q.branchGap.order(q.Items())
			if q.Peek() != a {
				t.Fatal("ties did not restore native FIFO")
			}
			dequeueAdmitted(q, a, 0)
			q.PrependFront(a)
			q.branchGap.order(q.Items())
			if q.Peek() != a {
				t.Fatal("preempted request lost native front position")
			}
			dequeueAdmitted(q, a, 0)
			var records []BranchGapAdmission
			dec := json.NewDecoder(&audit)
			for dec.More() {
				var r BranchGapAdmission
				if err := dec.Decode(&r); err != nil {
					t.Fatal(err)
				}
				records = append(records, r)
			}
			if len(records) != 2 || records[1].RequestID != "a" || records[1].CandidateCount != 3 || len(o.admitted) != 2 {
				t.Fatalf("readmission not audited: %+v", records)
			}
		})
	}
}

func TestBranchGapActualAdmissionReversesFIFOOnlyWhenEnabled(t *testing.T) {
	run := func(priority bool) *Simulator {
		cfg := msConfig(math.MaxInt64)
		cfg.BatchConfig = NewBatchConfig(1, 64, 16)
		cfg.LatencyModel = newFakeLatencyWith(testutil.FakeLatency{BaseTicks: 1000})
		o := &gapTestOracle{flags: map[string]bool{"boosted": true}, calls: map[string]int{}}
		cfg.ResearchBranchGap = &BranchGapConfig{Oracle: o, Priority: priority}
		s := mustNewSimulator(t, cfg)
		s.InjectArrival(feedbackRequest("blocker", "p", 1, 6, 0))
		s.InjectArrival(feedbackRequest("fifo", "q", 1, 1, 100))
		s.InjectArrival(feedbackRequest("boosted", "r", 1, 1, 200))
		s.Run()
		if len(o.admitted) != 3 {
			t.Fatalf("missing admission notifications: %v", o.admitted)
		}
		return s
	}
	base, priority := run(false), run(true)
	if base.Metrics.RequestCompletionTimes["fifo"] >= base.Metrics.RequestCompletionTimes["boosted"] {
		t.Fatal("reservation-only changed FIFO")
	}
	if priority.Metrics.RequestCompletionTimes["boosted"] >= priority.Metrics.RequestCompletionTimes["fifo"] {
		t.Fatal("priority did not reverse completion order")
	}
}

func TestBranchGapPreemptionNotifiesOracleAndReadmits(t *testing.T) {
	cfg := msConfig(math.MaxInt64)
	cfg.KVCacheConfig = NewKVCacheConfig(3, 16, 0, 0, 0, 0)
	cfg.BatchConfig = NewBatchConfig(2, 32, 16, WithPrefixCachingDisabled(true))
	o := &gapTestOracle{flags: map[string]bool{}, calls: map[string]int{}}
	cfg.ResearchBranchGap = &BranchGapConfig{Oracle: o, Priority: true}
	s := mustNewSimulator(t, cfg)
	s.InjectArrival(feedbackRequest("a", "p", 16, 20, 0))
	s.InjectArrival(feedbackRequest("b", "q", 16, 20, 0))
	s.Run()
	if len(o.preempted) == 0 {
		t.Fatal("fixture did not preempt")
	}
	if len(o.admitted) != 2+len(o.preempted) {
		t.Fatalf("admitted %v preempted %v", o.admitted, o.preempted)
	}
	if s.Metrics.CompletedRequests != 2 {
		t.Fatal("did not drain")
	}
}
