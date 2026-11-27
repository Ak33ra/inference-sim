package sim

import (
	"fmt"
	"sort"
)

// InstanceScheduler reorders the wait queue before batch formation.
// Called each step to determine which requests should be considered first.
// Implementations sort the slice in-place using sort.SliceStable for determinism.
type InstanceScheduler interface {
	OrderQueue(requests []*Request, clock int64)
}

// FCFSScheduler preserves First-Come-First-Served order (no-op).
// This is the default scheduler matching existing BLIS behavior.
type FCFSScheduler struct{}

func (f *FCFSScheduler) OrderQueue(_ []*Request, _ int64) {
	// No-op: FIFO order preserved from enqueue order
}

// PriorityFCFSScheduler sorts requests by priority (ascending — lower value = more urgent,
// scheduled first). Matches vLLM PriorityRequestQueue min-heap semantics.
// Tiebreaker: earlier arrival time first; then lexicographic ID for determinism.
type PriorityFCFSScheduler struct{}

func (p *PriorityFCFSScheduler) OrderQueue(reqs []*Request, _ int64) {
	// Float != comparison is safe: Priority is set by float64(int) cast in the pre-processor —
	// exact integer values, no arithmetic accumulation. Revisit if fractional offsets are added.
	sort.SliceStable(reqs, func(i, j int) bool {
		if reqs[i].Priority != reqs[j].Priority {
			return reqs[i].Priority < reqs[j].Priority // lower = more urgent (vLLM convention)
		}
		if reqs[i].ArrivalTime != reqs[j].ArrivalTime {
			return reqs[i].ArrivalTime < reqs[j].ArrivalTime
		}
		return reqs[i].ID < reqs[j].ID
	})
}

// SJFScheduler sorts by input token count, or by calibrated service time when
// provided by a research replay. Ties use arrival time, then request ID.
// Warning: SJF can cause starvation for long requests under sustained load.
type SJFScheduler struct {
	serviceUs map[string]int64 // Optional fixed sizes from an isolated-service replay.
}

func (s *SJFScheduler) OrderQueue(reqs []*Request, _ int64) {
	size := (*Request).InputLen
	if s.serviceUs != nil {
		size = func(r *Request) int64 { return s.serviceUs[r.ID] }
	}
	sort.SliceStable(reqs, func(i, j int) bool {
		li, lj := size(reqs[i]), size(reqs[j])
		if li != lj {
			return li < lj
		}
		if reqs[i].ArrivalTime != reqs[j].ArrivalTime {
			return reqs[i].ArrivalTime < reqs[j].ArrivalTime
		}
		return reqs[i].ID < reqs[j].ID
	})
}

// ReversePriority sorts requests by priority descending (highest value first).
// Pathological template: opposite of PriorityFCFSScheduler under vLLM convention.
// vLLM convention: lower = more urgent, so descending = least-urgent scheduled first.
// Ties broken by arrival time ascending, then ID ascending for determinism.
type ReversePriority struct{}

func (r *ReversePriority) OrderQueue(reqs []*Request, _ int64) {
	sort.SliceStable(reqs, func(i, j int) bool {
		if reqs[i].Priority != reqs[j].Priority {
			return reqs[i].Priority > reqs[j].Priority // descending = least-urgent first (pathological)
		}
		if reqs[i].ArrivalTime != reqs[j].ArrivalTime {
			return reqs[i].ArrivalTime < reqs[j].ArrivalTime
		}
		return reqs[i].ID < reqs[j].ID
	})
}

// NewScheduler creates an InstanceScheduler by name.
// Valid names are defined in validSchedulers (bundle.go).
// Empty string defaults to FCFSScheduler (for CLI flag default compatibility).
// Panics on unrecognized names.
func NewScheduler(name string) InstanceScheduler {
	if !IsValidScheduler(name) {
		panic(fmt.Sprintf("unknown scheduler %q", name))
	}
	switch name {
	case "", "fcfs":
		return &FCFSScheduler{}
	case "priority-fcfs":
		return &PriorityFCFSScheduler{}
	case "sjf":
		return &SJFScheduler{}
	case "reverse-priority":
		return &ReversePriority{}
	default:
		panic(fmt.Sprintf("unhandled scheduler %q", name))
	}
}
