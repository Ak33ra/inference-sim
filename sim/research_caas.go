package sim

import (
	"encoding/json"
	"io"
	"sort"
)

// CAASHistory is frozen observable ancestry, never a request's future work.
type CAASHistory struct {
	CompletedTurns   int64  `json:"completed_turns"`
	TotalE2EUs       int64  `json:"total_e2e_us"`
	PredecessorID    string `json:"predecessor_id,omitempty"`
	PredecessorEvent string `json:"predecessor_event,omitempty"`
}

type CAASKey struct {
	EntryUs          int64  `json:"entry_us"`
	ArrivalBand      int64  `json:"arrival_band"`
	CompletedTurns   int64  `json:"completed_turns"`
	MeanDurationBand int64  `json:"mean_duration_band"`
	EntrySequence    uint64 `json:"entry_sequence"`
}

type CAASAdmission struct {
	RequestID     string  `json:"request_id"`
	FIFORequestID string  `json:"fifo_request_id"`
	NowUs         int64   `json:"now_us"`
	Key           CAASKey `json:"key"`
	FIFOKey       CAASKey `json:"fifo_key"`
}

// CAASReport counts every admission; witnesses cover only same-band selections
// with greater completed depth than FIFO. The default witness sample is bounded.
type CAASReport struct {
	decisionWriter        io.Writer
	decisionError         error
	Admissions            int64           `json:"admissions"`
	CompetitiveAdmissions int64           `json:"competitive_admissions"`
	DeeperOverFIFO        int64           `json:"deeper_over_fifo"`
	ChangedAdmissions     []CAASAdmission `json:"changed_admissions"`
	WitnessLimit          int             `json:"witness_limit"`
}

func (r *CAASReport) SetDecisionWriter(w io.Writer) { r.decisionWriter = w }
func (r *CAASReport) DecisionError() error          { return r.decisionError }

func NewCAASReport() *CAASReport {
	return &CAASReport{WitnessLimit: 256, ChangedAdmissions: []CAASAdmission{}}
}

type caasQueue struct {
	report   *CAASReport
	now      func() int64
	sequence uint64
	keys     map[*Request]CAASKey
}

// Each wait-queue entry, including preemption, gets a fresh time and FIFO sequence.
// This replaces native prepend-on-preemption only for the CAAS arm.
func (q *caasQueue) enter(req *Request) {
	q.sequence++
	h := req.CAASHistory
	k := CAASKey{EntryUs: q.now(), ArrivalBand: q.now() / 30_000_000, EntrySequence: q.sequence}
	if h != nil {
		k.CompletedTurns = h.CompletedTurns
		if h.CompletedTurns > 0 {
			// ceil(total / count / 1s), without floating point or a product overflow.
			seconds := h.TotalE2EUs / 1_000_000
			k.MeanDurationBand = seconds / h.CompletedTurns
			if seconds%h.CompletedTurns != 0 || h.TotalE2EUs%1_000_000 != 0 {
				k.MeanDurationBand++
			}
		}
	}
	q.keys[req] = k
}
func (q *caasQueue) order(reqs []*Request) {
	sort.SliceStable(reqs, func(i, j int) bool {
		a, b := q.keys[reqs[i]], q.keys[reqs[j]]
		if a.ArrivalBand != b.ArrivalBand {
			return a.ArrivalBand < b.ArrivalBand
		}
		if a.CompletedTurns != b.CompletedTurns {
			return a.CompletedTurns > b.CompletedTurns
		}
		if a.MeanDurationBand != b.MeanDurationBand {
			return a.MeanDurationBand < b.MeanDurationBand
		}
		return a.EntrySequence < b.EntrySequence
	})
}
func (q *caasQueue) admitted(req *Request, waiting []*Request) {
	q.report.Admissions++
	if len(waiting) < 2 {
		return
	}
	q.report.CompetitiveAdmissions++
	fifo := waiting[0]
	for _, r := range waiting[1:] {
		if q.keys[r].EntrySequence < q.keys[fifo].EntrySequence {
			fifo = r
		}
	}
	k, f := q.keys[req], q.keys[fifo]
	if k.ArrivalBand == f.ArrivalBand && k.CompletedTurns > f.CompletedTurns {
		q.report.DeeperOverFIFO++
		record := CAASAdmission{req.ID, fifo.ID, q.now(), k, f}
		if q.report.decisionWriter != nil && q.report.decisionError == nil {
			q.report.decisionError = json.NewEncoder(q.report.decisionWriter).Encode(record)
		}
		if len(q.report.ChangedAdmissions) < q.report.WitnessLimit {
			q.report.ChangedAdmissions = append(q.report.ChangedAdmissions, record)
		}
	}
}
