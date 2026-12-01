package sim

import (
	"bytes"
	"encoding/json"
	"fmt"
	"strings"
	"testing"
)

func TestResearchQueueReport_AdmissionBearingSteps(t *testing.T) {
	for _, enabled := range []bool{false, true} {
		t.Run(fmt.Sprint(enabled), func(t *testing.T) {
			value := ""
			if enabled {
				value = "1"
			}
			t.Setenv("BLIS_RESEARCH_QUEUE_REPORT", value)
			s, err := NewSimulator(SimConfig{
				KVCacheConfig: NewKVCacheConfig(1000, 16, 0, 0, 0, 0),
				BatchConfig:   NewBatchConfig(2, 2048, 0),
			}, MustNewKVCacheState(1000, 16), &fixedStepModel{stepTime: 1})
			if err != nil {
				t.Fatal(err)
			}
			for j := 0; j < 4; j++ {
				s.WaitQ.Enqueue(&Request{ID: fmt.Sprint(j), InputTokens: make([]TokenID, 16), OutputTokens: make([]TokenID, 10), State: StateQueued})
			}
			s.scheduleBatch(0)
			if len(s.RunningBatch.Requests) != 2 || s.WaitQ.Len() != 2 {
				t.Fatal("expected two admissions and two remaining waiters")
			}
			s.scheduleBatch(1) // Full batch: no admissions, must not contribute.
			var output bytes.Buffer
			s.WriteResearchQueueReport(&output, "replica-0")
			if !enabled {
				if output.Len() != 0 {
					t.Fatal("disabled report produced output")
				}
				return
			}
			var report struct {
				Instance string `json:"instance"`
				researchQueueStats
			}
			if err := json.Unmarshal([]byte(strings.TrimPrefix(output.String(), "BLIS_RESEARCH_QUEUE ")), &report); err != nil {
				t.Fatal(err)
			}
			if report.Instance != "replica-0" || report.AdmissionSteps != 1 || report.WaitGE1 != 1 || report.WaitGE2 != 1 || report.WaitGE4 != 1 || report.WaitGTAdmittedSteps != 1 || report.PeakWait != 4 || report.AdmittedRequests != 2 || report.JointHistogram["4,2"] != 1 || len(report.JointHistogram) != 1 {
				t.Fatalf("unexpected report: %s", output.String())
			}
		})
	}
}
