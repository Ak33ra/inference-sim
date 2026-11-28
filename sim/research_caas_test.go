package sim

import (
	"bytes"
	"encoding/json"
	"github.com/inference-sim/inference-sim/sim/internal/testutil"
	"math"
	"testing"
)

func TestCAASReversesFIFOAtActualAdmission(t *testing.T) {
	run := func(enabled bool) (*Simulator, *CAASReport) {
		cfg := msConfig(math.MaxInt64)
		cfg.BatchConfig = NewBatchConfig(1, 64, 16, WithPrefixCachingDisabled(true))
		cfg.LatencyModel = newFakeLatencyWith(testutil.FakeLatency{BaseTicks: 1000})
		report := NewCAASReport()
		if enabled {
			cfg.ResearchCAAS = report
		}
		s := mustNewSimulator(t, cfg)
		s.InjectArrival(feedbackRequest("blocker", "p", 1, 6, 0))
		s.InjectArrival(feedbackRequest("fifo", "q", 1, 1, 100))
		deep := feedbackRequest("deep", "r", 1, 1, 200)
		deep.CAASHistory = &CAASHistory{CompletedTurns: 2, TotalE2EUs: 3_000_000}
		s.InjectArrival(deep)
		s.Run()
		return s, report
	}
	base, _ := run(false)
	caas, r := run(true)
	if base.Metrics.RequestCompletionTimes["fifo"] >= base.Metrics.RequestCompletionTimes["deep"] {
		t.Fatal("control was not FIFO")
	}
	if caas.Metrics.RequestCompletionTimes["deep"] >= caas.Metrics.RequestCompletionTimes["fifo"] {
		t.Fatal("CAAS did not reverse actual completion order")
	}
	if r.Admissions != 3 || r.CompetitiveAdmissions != 1 || r.DeeperOverFIFO != 1 || r.ChangedAdmissions[0].RequestID != "deep" || r.ChangedAdmissions[0].FIFORequestID != "fifo" {
		t.Fatalf("bad admission audit: %+v", r)
	}
	if caas.Metrics.CompletedRequests != base.Metrics.CompletedRequests || caas.Metrics.TotalOutputTokens != base.Metrics.TotalOutputTokens {
		t.Fatal("changed work")
	}
}

func TestCAASQueueBandsTiesReentryAndMultipleAdmissions(t *testing.T) {
	now := int64(29_999_999)
	report := NewCAASReport()
	var stream bytes.Buffer
	report.SetDecisionWriter(&stream)
	q := &WaitQueue{caas: &caasQueue{report: report, now: func() int64 { return now }, keys: map[*Request]CAASKey{}}}
	older := &Request{ID: "older"}
	q.Enqueue(older)
	now = 30_000_000
	slow := &Request{ID: "slow", CAASHistory: &CAASHistory{CompletedTurns: 3, TotalE2EUs: 6_000_001}}
	fast := &Request{ID: "fast", CAASHistory: &CAASHistory{CompletedTurns: 3, TotalE2EUs: 6_000_000}}
	deep := &Request{ID: "deep", CAASHistory: &CAASHistory{CompletedTurns: 4, TotalE2EUs: 20_000_000}}
	tie := &Request{ID: "tie", CAASHistory: fast.CAASHistory}
	for _, r := range []*Request{slow, fast, tie, deep} {
		q.Enqueue(r)
	}
	for _, want := range []*Request{older, deep, fast, tie, slow} {
		if q.Peek() != want {
			t.Fatalf("want %s got %s", want.ID, q.Peek().ID)
		}
		dequeueAdmitted(q, want, 0)
	}
	if len(q.caas.keys) != 0 || report.Admissions != 5 || report.DeeperOverFIFO != 1 {
		t.Fatalf("bad accounting: %+v", report)
	}
	var witness CAASAdmission
	if err := json.NewDecoder(&stream).Decode(&witness); err != nil || witness.RequestID != "deep" {
		t.Fatalf("stream: %s %v", stream.Bytes(), err)
	}
	now = 60_000_000
	q.PrependFront(fast)
	k := q.caas.keys[fast]
	if k.EntryUs != now || k.ArrivalBand != 2 || k.EntrySequence != 6 {
		t.Fatalf("preemption did not refresh entry: %+v", k)
	}
}

func TestCAASNativeBatchAdmitsMultipleRankedCandidates(t *testing.T) {
	cfg := msConfig(math.MaxInt64)
	cfg.BatchConfig = NewBatchConfig(3, 64, 16, WithPrefixCachingDisabled(true))
	cfg.ResearchCAAS = NewCAASReport()
	s := mustNewSimulator(t, cfg)
	for i, id := range []string{"fifo", "middle", "deep"} {
		r := feedbackRequest(id, "p", 1, 2, 0)
		r.CAASHistory = &CAASHistory{CompletedTurns: int64(i), TotalE2EUs: int64(i) * 1_000_000}
		s.EnqueueRequest(r)
	}
	s.scheduleBatch(0)
	if len(s.RunningBatch.Requests) != 3 {
		t.Fatal("did not fill batch")
	}
	for i, id := range []string{"deep", "middle", "fifo"} {
		if s.RunningBatch.Requests[i].ID != id {
			t.Fatalf("batch order: %+v", s.RunningBatch.Requests)
		}
	}
	if cfg.ResearchCAAS.Admissions != 3 || cfg.ResearchCAAS.DeeperOverFIFO != 2 {
		t.Fatalf("multi-candidate audit: %+v", cfg.ResearchCAAS)
	}
}
