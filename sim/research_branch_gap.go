package sim

import (
	"encoding/json"
	"io"
	"sort"
)

// BranchGapOracle tracks service only while a request occupies the running batch.
type BranchGapOracle interface {
	BranchGapBoosted(*Request, int64) bool
	BranchGapAdmitted(*Request, int64)
	BranchGapPreempted(*Request, int64)
}

type BranchGapConfig struct {
	Oracle        BranchGapOracle
	Priority      bool
	Decisions     io.Writer
	decisionError error
}

func (c *BranchGapConfig) DecisionError() error { return c.decisionError }

type BranchGapAdmission struct {
	RequestID      string `json:"request_id"`
	NowUs          int64  `json:"now_us"`
	Boosted        bool   `json:"boosted"`
	CandidateCount int    `json:"candidate_count"`
	FIFORequestID  string `json:"fifo_request_id"`
	FIFOBoosted    bool   `json:"fifo_boosted"`
}

type branchGapQueue struct {
	config     *BranchGapConfig
	now        func() int64
	head, tail int64
	ranks      map[*Request]int64
	boosted    map[*Request]bool
}

// Retain native append/prepend order independently of the last priority sort.
func (q *branchGapQueue) enter(req *Request, front bool) {
	if front {
		q.head--
		q.ranks[req] = q.head
	} else {
		q.tail++
		q.ranks[req] = q.tail
	}
}

func (q *branchGapQueue) order(reqs []*Request) {
	q.boosted = make(map[*Request]bool, len(reqs))
	for _, req := range reqs {
		q.boosted[req] = q.config.Oracle.BranchGapBoosted(req, q.now())
	}
	if !q.config.Priority {
		return
	}
	sort.Slice(reqs, func(i, j int) bool {
		a, b := reqs[i], reqs[j]
		if q.boosted[a] != q.boosted[b] {
			return q.boosted[a]
		}
		return q.ranks[a] < q.ranks[b]
	})
}

func (q *branchGapQueue) admitted(req *Request, waiting []*Request) {
	fifo := waiting[0]
	for _, r := range waiting[1:] {
		if q.ranks[r] < q.ranks[fifo] {
			fifo = r
		}
	}
	if q.config.Decisions != nil && q.config.decisionError == nil {
		q.config.decisionError = json.NewEncoder(q.config.Decisions).Encode(BranchGapAdmission{
			RequestID: req.ID, NowUs: q.now(), Boosted: q.boosted[req], CandidateCount: len(waiting), FIFORequestID: fifo.ID, FIFOBoosted: q.boosted[fifo],
		})
	}
	q.config.Oracle.BranchGapAdmitted(req, q.now())
}
