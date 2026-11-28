package cmd

import (
	"encoding/json"
	"path/filepath"
	"testing"
)

func TestCAASRejectsConflictingModes(t *testing.T) {
	oldEnabled, oldDecisions, oldInput, oldScheduler, oldPreemption, oldRouter, oldMode, oldPD := researchCAAS, researchCAASDecisions, semiClosedInput, scheduler, preemptionPolicy, researchRouter, researchSchedulerMode, prefillInstances
	t.Cleanup(func() {
		researchCAAS, researchCAASDecisions, semiClosedInput, scheduler, preemptionPolicy, researchRouter, researchSchedulerMode, prefillInstances = oldEnabled, oldDecisions, oldInput, oldScheduler, oldPreemption, oldRouter, oldMode, oldPD
	})
	researchCAAS = true
	semiClosedInput = "input"
	scheduler = "fcfs"
	preemptionPolicy = "fcfs"
	researchRouter = ""
	researchSchedulerMode = ""
	prefillInstances = 0
	if err := validateCAASFlags(); err != nil {
		t.Fatal(err)
	}
	for _, mutate := range []func(){func() { semiClosedInput = "" }, func() { scheduler = "sjf" }, func() { researchRouter = "jsq" }, func() { researchSchedulerMode = "atlas" }, func() { prefillInstances = 1 }} {
		mutate()
		if validateCAASFlags() == nil {
			t.Fatal("accepted conflict")
		}
		semiClosedInput = "input"
		scheduler = "fcfs"
		researchRouter = ""
		researchSchedulerMode = ""
		prefillInstances = 0
	}
	researchCAAS = false
	researchCAASDecisions = "out.jsonl"
	if validateCAASFlags() == nil {
		t.Fatal("accepted orphan decisions")
	}
}

func TestCAASSemiClosedCLIReportsObservedHistory(t *testing.T) {
	oldEnabled, oldDecisions, oldReport := researchCAAS, researchCAASDecisions, researchCAASReport
	t.Cleanup(func() { researchCAAS, researchCAASDecisions, researchCAASReport = oldEnabled, oldDecisions, oldReport })
	researchCAAS = true
	out := t.TempDir()
	researchCAASDecisions = filepath.Join(out, "decisions.jsonl")
	workload, _ := runSemiClosedCLI(t, out, false)
	var report struct {
		CAAS *struct {
			Admissions int64 `json:"admissions"`
		} `json:"research_caas"`
		Requests []struct {
			History *struct {
				CompletedTurns int64 `json:"completed_turns"`
			} `json:"caas_history"`
		} `json:"requests"`
	}
	if err := json.Unmarshal(workload, &report); err != nil {
		t.Fatal(err)
	}
	if report.CAAS == nil || report.CAAS.Admissions == 0 {
		t.Fatalf("missing admission report: %s", workload)
	}
	observed := false
	for _, r := range report.Requests {
		if r.History == nil {
			t.Fatal("missing frozen history")
		}
		observed = observed || r.History.CompletedTurns > 0
	}
	if !observed {
		t.Fatal("no completed ancestry")
	}
}
