package sim

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
)

// Admission-bearing steps only; waiting depth is sampled before FormBatch.
// NewlyScheduled includes resumed requests, so these are admissions, not unique requests.
type researchQueueStats struct {
	AdmissionSteps      int64            `json:"admission_steps"`
	WaitGE1             int64            `json:"wait_ge_1"`
	WaitGE2             int64            `json:"wait_ge_2"`
	WaitGE4             int64            `json:"wait_ge_4"`
	WaitGTAdmittedSteps int64            `json:"wait_gt_admitted_steps"`
	PeakWait            int              `json:"peak_wait"`
	AdmittedRequests    int64            `json:"admitted_requests"`
	JointHistogram      map[string]int64 `json:"joint_histogram"`
}

func newResearchQueueStats() *researchQueueStats {
	if os.Getenv("BLIS_RESEARCH_QUEUE_REPORT") != "1" {
		return nil
	}
	return &researchQueueStats{JointHistogram: make(map[string]int64)}
}

func (r *researchQueueStats) record(waitDepth, admitted int) {
	if admitted == 0 {
		return
	}
	r.AdmissionSteps++
	r.AdmittedRequests += int64(admitted)
	r.PeakWait = max(r.PeakWait, waitDepth)
	if waitDepth >= 1 {
		r.WaitGE1++
	}
	if waitDepth >= 2 {
		r.WaitGE2++
	}
	if waitDepth >= 4 {
		r.WaitGE4++
	}
	if waitDepth > admitted {
		r.WaitGTAdmittedSteps++
	}
	r.JointHistogram[fmt.Sprintf("%d,%d", waitDepth, admitted)]++
}

// WriteResearchQueueReport emits one research-only JSON line when opted in at construction.
// Histogram keys are "waiting_before_FormBatch,newly_scheduled".
func (sim *Simulator) WriteResearchQueueReport(w io.Writer, instance string) {
	if sim.researchQueue == nil {
		return
	}
	report := struct {
		Instance string `json:"instance"`
		*researchQueueStats
	}{instance, sim.researchQueue}
	data, _ := json.Marshal(report)
	_, _ = fmt.Fprintf(w, "BLIS_RESEARCH_QUEUE %s\n", data)
}
